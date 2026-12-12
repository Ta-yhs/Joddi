import { createHmac } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";

const BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

function base32ToBuffer(secret: string): Buffer {
  const cleaned = secret.replace(/=+$/g, "").replace(/\s+/g, "").toUpperCase();
  let bits = 0;
  let value = 0;
  const bytes: number[] = [];
  for (const ch of cleaned) {
    const idx = BASE32_ALPHABET.indexOf(ch);
    if (idx === -1) {
      throw new Error(`Invalid base32 character: ${ch}`);
    }
    value = (value << 5) | idx;
    bits += 5;
    if (bits >= 8) {
      bytes.push((value >>> (bits - 8)) & 0xff);
      bits -= 8;
    }
  }
  return Buffer.from(bytes);
}

function generateTotp(base32Secret: string, periodSeconds = 30): string {
  const key = base32ToBuffer(base32Secret);
  const counter = Math.floor(Date.now() / 1000 / periodSeconds);
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(counter), 0);
  const hmac = createHmac("sha1", key).update(msg).digest();
  const offset = hmac[hmac.length - 1] & 0x0f;
  const code =
    (((hmac[offset] & 0x7f) << 24) |
      ((hmac[offset + 1] & 0xff) << 16) |
      ((hmac[offset + 2] & 0xff) << 8) |
      (hmac[offset + 3] & 0xff)) %
    1_000_000;
  return String(code).padStart(6, "0");
}

async function assertNoHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(() => {
    return document.documentElement.scrollWidth - document.documentElement.clientWidth;
  });
  expect(overflow).toBeLessThanOrEqual(1);
}

async function isBackendReachable(page: Page): Promise<boolean> {
  try {
    const res = await page.request.get("/health", { timeout: 2500 });
    return res.ok();
  } catch {
    return false;
  }
}

async function ensureBackendOrSkip(page: Page) {
  if (!(await isBackendReachable(page))) {
    if (process.env.CI) {
      throw new Error("Backend API is not reachable in CI E2E environment.");
    }
    test.skip(true, "Backend API is not running in this environment.");
  }
}

test.describe.serial("Post-MVP Flows: FX, Beneficiaries, Scheduled Transfers, MFA & Admin HFI/FX", () => {
  test("customer FX cross-currency transfer, saved beneficiary, and monthly scheduled transfer", async ({
    page,
  }, testInfo) => {
    await ensureBackendOrSkip(page);

    const unique = `${Date.now()}-${testInfo.project.name.replace(/[^a-z0-9]/gi, "")}`;
    const email = `e2e.fx.${unique}@example.com`;
    const password = "E2eCustomer!2026";

    // 1. Register & auto-login
    await page.goto("/register");
    await page.locator("#reg-name").fill("FX E2E Customer");
    await page.locator("#reg-email").fill(email);
    await page.locator("#reg-password").fill(password);
    await page.getByRole("button", { name: /Create account/i }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByTestId("hero-balance")).toBeVisible();

    // 2. Open USD and THB accounts
    await page.goto("/accounts");
    await page.locator("#open-ccy").selectOption("USD");
    await page.getByTestId("open-account-btn").click();
    await expect(page.getByTestId("open-slots-count")).toHaveText("1 / 5");
    const usdAccNum = (await page.getByTestId("detail-account-number").textContent())!.trim();

    await page.locator("#open-ccy").selectOption("THB");
    await page.getByTestId("open-account-btn").click();
    await expect(page.getByTestId("open-slots-count")).toHaveText("2 / 5");
    await expect(page.getByTestId("detail-account-number")).not.toHaveText(usdAccNum);
    const thbAccNum = (await page.getByTestId("detail-account-number").textContent())!.trim();

    // 3. Deposit 500.00 USD into USD account
    await page.goto("/transfer?tab=DEPOSIT");
    const usdDepositVal = await page
      .locator("#txn-account option", { hasText: "USD" })
      .first()
      .getAttribute("value");
    expect(usdDepositVal).toBeTruthy();
    await page.getByTestId("txn-account-select").selectOption(usdDepositVal!);
    await page.getByTestId("txn-amount-input").fill("500.00");
    await page.getByTestId("txn-memo-input").fill("Initial USD funding for FX E2E");
    await page.getByTestId("review-txn-btn").click();
    await page.getByTestId("confirm-txn-btn").click();
    await expect(page.getByTestId("txn-receipt")).toBeVisible();

    // 4. FX cross-currency transfer (USD -> THB) + Save Beneficiary
    await page.getByTestId("transact-tab-TRANSFER").click();
    const usdTransferVal = await page
      .locator("#txn-account option", { hasText: "USD" })
      .first()
      .getAttribute("value");
    await page.getByTestId("txn-account-select").selectOption(usdTransferVal!);
    await page.getByTestId("txn-amount-input").fill("50.00");
    await page.getByTestId("txn-recipient-input").fill(thbAccNum);

    await expect(page.getByTestId("recipient-lookup-result")).toBeVisible();
    await expect(page.getByTestId("fx-quote-banner")).toBeVisible();

    await page.getByTestId("favorite-nickname-input").fill("My THB Wallet");
    await page.getByTestId("save-favorite-btn").click();
    await expect(page.getByTestId("saved-favorite-chip").first()).toContainText("My THB Wallet");

    await page.getByTestId("txn-memo-input").fill("E2E FX USD to THB");
    await page.getByTestId("review-txn-btn").click();
    await page.getByTestId("confirm-txn-btn").click();
    await expect(page.getByTestId("txn-receipt")).toBeVisible();
    await expect(page.getByTestId("receipt-txn-id")).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // 5. Create Monthly Scheduled Transfer using saved beneficiary chip
    await page.goto("/transfer?tab=TRANSFER");
    const usdSchedVal = await page
      .locator("#txn-account option", { hasText: "USD" })
      .first()
      .getAttribute("value");
    await page.getByTestId("txn-account-select").selectOption(usdSchedVal!);
    await page.getByTestId("saved-favorite-chip").first().locator("button").first().click();
    await expect(page.getByTestId("recipient-lookup-result")).toBeVisible();
    await page.getByTestId("schedule-mode-MONTHLY").click();
    await page.locator("#day-of-month").fill("15");
    await page.getByTestId("txn-amount-input").fill("10.00");
    await page.getByTestId("txn-memo-input").fill("E2E monthly rent schedule");
    await page.getByTestId("review-txn-btn").click();
    await page.getByTestId("confirm-txn-btn").click();

    await expect(page.getByText(/10\.00\s+USD/)).toBeVisible();
    await assertNoHorizontalOverflow(page);
  });

  test("customer TOTP MFA enrollment, backup codes, and disable with backup code", async ({
    page,
  }, testInfo) => {
    await ensureBackendOrSkip(page);

    const unique = `${Date.now()}-${testInfo.project.name.replace(/[^a-z0-9]/gi, "")}`;
    const email = `e2e.mfa.${unique}@example.com`;
    const password = "E2eMfaUser!2026";

    await page.goto("/register");
    await page.locator("#reg-name").fill("MFA E2E User");
    await page.locator("#reg-email").fill(email);
    await page.locator("#reg-password").fill(password);
    await page.getByRole("button", { name: /Create account/i }).click();
    await expect(page).toHaveURL(/\/$/);

    await page.goto("/profile");
    await expect(page.getByTestId("mfa-start-setup-btn")).toBeVisible();
    await page.getByTestId("mfa-start-setup-btn").click();

    const secret = (await page.getByTestId("mfa-setup-secret").textContent())!.trim();
    expect(secret.length).toBeGreaterThanOrEqual(16);

    const totpCode = generateTotp(secret);
    await page.locator("#mfa-verify-code").fill(totpCode);
    await page.getByTestId("mfa-verify-setup-btn").click();

    await expect(page.getByTestId("mfa-backup-codes")).toBeVisible();
    await expect(page.getByTestId("mfa-status-badge")).toContainText(/Enabled|เปิดใช้งาน/i);

    const backupCode = (
      await page.getByTestId("mfa-backup-codes").locator(".font-mono-code > div").first().textContent()
    )!.trim();
    expect(backupCode.length).toBeGreaterThanOrEqual(6);

    // Disable using a backup code (avoids TOTP 30s replay-step rejection)
    await page.locator("#mfa-disable-pw").fill(password);
    await page.locator("#mfa-disable-code").fill(backupCode);
    await page.getByTestId("mfa-disable-btn").click();

    await expect(page.getByTestId("mfa-start-setup-btn")).toBeVisible();
    await expect(page.getByTestId("mfa-status-badge")).toContainText(/Disabled|ปิดใช้งาน/i);
    await assertNoHorizontalOverflow(page);
  });

  test("admin console: holds, fees, interest accrual, FX rates, and reconciliation", async ({
    page,
  }, testInfo) => {
    await ensureBackendOrSkip(page);

    await page.goto("/login");
    await page.getByTestId("demo-admin-btn").click();
    await page.getByRole("button", { name: /Sign in/i }).click();
    await expect(page).toHaveURL(/\/admin$/);

    // 1. Holds, Fees & Interest tab
    await page.getByTestId("admin-tab-HFI").click();
    const accountSelect = page.locator("#hfi-account");
    await expect(accountSelect).toBeVisible();
    await expect(accountSelect.locator("option").first()).toBeAttached();

    // Pick a funded THB or USD option if available so decimal amounts are valid
    const fundedOption = accountSelect.locator("option", { hasText: /\((THB|USD)\)/ }).first();
    const hasFundedDecimal = (await fundedOption.count()) > 0;
    const targetOptionText = hasFundedDecimal
      ? (await fundedOption.textContent())!
      : (await accountSelect.locator("option").first().textContent())!;
    if (hasFundedDecimal) {
      const val = await fundedOption.getAttribute("value");
      if (val) await accountSelect.selectOption(val);
    }
    const isLak = targetOptionText.includes("(LAK)");
    const smallAmount = isLak ? "10000" : "10.00";

    // Place and release hold
    await page.locator("#hfi-hold-amt").fill(smallAmount);
    await page.locator("#hfi-hold-reason").fill("E2E merchant pre-auth");
    await page.getByTestId("hfi-place-hold-btn").click();
    await expect(page.getByTestId("hfi-feedback")).toBeVisible();
    await expect(page.getByTestId("hfi-release-btn").first()).toBeVisible();

    await page.getByTestId("hfi-release-btn").first().click();
    await expect(page.getByTestId("hfi-feedback")).toBeVisible();

    // Charge fee
    await page.locator("#hfi-fee-amt").fill(smallAmount);
    await page.locator("#hfi-fee-desc").fill("E2E monthly maintenance fee");
    await page.getByTestId("hfi-charge-fee-btn").click();
    await expect(page.getByTestId("hfi-feedback")).toBeVisible();

    // Run interest accrual for a unique historical period per project
    const isMobile = testInfo.project.name.includes("mobile");
    const periodStart = isMobile ? "2025-02-01" : "2025-01-01";
    const periodEnd = isMobile ? "2025-02-05" : "2025-01-05";
    await page.locator("#int-start").fill(periodStart);
    await page.locator("#int-end").fill(periodEnd);
    await page.getByTestId("hfi-run-interest-btn").click();
    await expect(page.getByTestId("hfi-feedback")).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // 2. FX Rates tab
    await page.getByTestId("admin-tab-FX").click();
    await page.locator("#fx-base").selectOption("USD");
    await page.locator("#fx-quote").selectOption("THB");
    await page.locator("#fx-rate").fill("34.50");
    await page.locator("#fx-spread").fill("0");
    await page.getByTestId("fx-save-rate-btn").click();
    await expect(page.getByTestId("fx-feedback")).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // 3. Verify ledger invariants remain PASSED after HFI & FX operations
    await page.getByTestId("admin-tab-RECON").click();
    await page.getByTestId("run-reconciliation-btn").click();
    await expect(page.getByTestId("recon-summary-cards")).toContainText("PASSED");
    await assertNoHorizontalOverflow(page);
  });
});
