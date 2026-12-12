import { expect, test, type Page } from "@playwright/test";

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

test.describe.serial("Full Banking, AI Copilot & Mini Admin E2E Flows", () => {
  let transferTxnId = "";

  test("customer lifecycle: register, open accounts, deposit, transfer, history, AI copilot", async ({
    page,
  }, testInfo) => {
    if (!(await isBackendReachable(page))) {
      if (process.env.CI) {
        throw new Error("Backend API is not reachable in CI E2E environment.");
      }
      test.skip(true, "Backend API is not running in this environment.");
    }

    const unique = `${Date.now()}-${testInfo.project.name.replace(/[^a-z0-9]/gi, "")}`;
    const email = `e2e.${unique}@example.com`;
    const password = "E2eCustomer!2026";

    // 1. Register & auto-login
    await page.goto("/register");
    await expect(page.getByText("Simulated - no real money")).toBeVisible();
    await page.locator("#reg-name").fill("E2E Tester");
    await page.locator("#reg-email").fill(email);
    await page.locator("#reg-password").fill(password);
    await page.getByRole("button", { name: /Create account/i }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText("Simulated - no real money")).toBeVisible();
    await expect(page.getByTestId("hero-balance")).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // 2. Open two THB accounts so we can transfer between them
    await page.goto("/accounts");
    await expect(page.getByText("Simulated - no real money")).toBeVisible();

    await page.getByTestId("open-account-btn").click();
    await expect(page.getByTestId("open-slots-count")).toHaveText("1 / 5");
    const firstAccNumber = (await page.getByTestId("detail-account-number").textContent())!.trim();

    await page.getByTestId("open-account-btn").click();
    await expect(page.getByTestId("open-slots-count")).toHaveText("2 / 5");
    const secondAccNumber = (await page.getByTestId("detail-account-number").textContent())!.trim();
    expect(secondAccNumber).not.toBe(firstAccNumber);
    await assertNoHorizontalOverflow(page);

    // 3. Simulated Deposit into first account
    await page.goto("/transfer?tab=DEPOSIT");
    await expect(page.getByText("Simulated - no real money")).toBeVisible();
    await page.getByTestId("txn-amount-input").fill("1000.00");
    await page.getByTestId("txn-memo-input").fill("E2E initial funding");
    await page.getByTestId("review-txn-btn").click();

    await expect(page.getByTestId("confirm-idempotency-key")).toBeVisible();
    await page.getByTestId("confirm-txn-btn").click();
    await expect(page.getByTestId("txn-receipt")).toBeVisible();
    await expect(page.getByTestId("receipt-txn-id")).toBeVisible();

    // 4. Transfer from first account to second account with Confirmation & idempotency key check
    await page.getByTestId("transact-tab-TRANSFER").click();
    await page.getByTestId("txn-amount-input").fill("250.50");
    await page.getByTestId("txn-recipient-input").fill(secondAccNumber);
    await expect(page.getByTestId("recipient-lookup-result")).toBeVisible();
    await page.getByTestId("txn-memo-input").fill("E2E verified transfer");
    await page.getByTestId("review-txn-btn").click();

    const lockedKey = (await page.getByTestId("confirm-idempotency-key").textContent())!.trim();
    expect(lockedKey.length).toBeGreaterThan(20);
    await page.getByTestId("confirm-txn-btn").click();
    await expect(page.getByTestId("txn-receipt")).toBeVisible();
    transferTxnId = (await page.getByTestId("receipt-txn-id").textContent())!.trim();
    expect(transferTxnId.length).toBeGreaterThan(20);
    await assertNoHorizontalOverflow(page);

    // 5. Transaction History & detail receipt
    await page.goto("/transactions");
    await expect(page.getByText("Simulated - no real money")).toBeVisible();
    const rows = page.getByTestId("txn-history-row");
    await expect(rows.first()).toBeVisible();
    expect(await rows.count()).toBeGreaterThanOrEqual(2);
    await rows.first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    await assertNoHorizontalOverflow(page);

    // 6. AI Copilot SSE streaming query -> verify tools_used & VERIFIED badge
    await page.goto("/assistant");
    await expect(page.getByText("Simulated - no real money")).toBeVisible();
    await page.getByTestId("ai-prompt-input").fill("What are my current account balances?");
    await page.getByTestId("ai-send-btn").click();

    await expect(page.getByTestId("ai-msg-assistant").first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("ai-validation-badge").first()).toContainText("VERIFIED");
    await expect(page.getByTestId("ai-tools-badge").first()).toContainText("get_account_balances");
    await assertNoHorizontalOverflow(page);
  });

  test("admin console: login, run reconciliation, and post compensating reversal", async ({
    page,
  }) => {
    if (!(await isBackendReachable(page))) {
      if (process.env.CI) {
        throw new Error("Backend API is not reachable in CI E2E environment.");
      }
      test.skip(true, "Backend API is not running in this environment.");
    }

    await page.goto("/login");
    await page.getByTestId("demo-admin-btn").click();
    await page.getByRole("button", { name: /Sign in/i }).click();

    await expect(page).toHaveURL(/\/admin$/);
    await expect(page.getByText("Simulated - no real money")).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // Run Reconciliation Now & verify invariants pass
    await page.getByTestId("admin-tab-RECON").click();
    await page.getByTestId("run-reconciliation-btn").click();
    await expect(page.getByTestId("recon-summary-cards")).toBeVisible();
    await expect(page.getByTestId("recon-summary-cards")).toContainText("PASSED");

    // Reverse the specific transfer created in the customer test
    await page.getByTestId("admin-tab-TXNS").click();
    if (transferTxnId) {
      await page.locator("#adm-txn-id").fill(transferTxnId);
    }
    const reverseBtns = page.getByTestId("admin-reverse-btn");
    await expect(reverseBtns.first()).toBeVisible();
    await reverseBtns.first().click();

    await page.getByTestId("reverse-reason-input").fill("E2E automated reversal verification");
    await page.getByTestId("confirm-reverse-btn").click();
    await expect(page.getByText(/Compensating reversal posted/i)).toBeVisible();
    await expect(page.getByTestId("admin-txn-row").first()).toContainText("Reversed");
    await assertNoHorizontalOverflow(page);
  });
});
