import { expect, test } from "@playwright/test";

test("renders Joddi Lite auth shell with persistent Simulated banner and zero overflow", async ({
  page,
}) => {
  await page.goto("/login");

  await expect(page.getByText("Simulated - no real money")).toBeVisible();
  await expect(page.getByText("Joddi Lite", { exact: true })).toBeVisible();
  await expect(page.getByTestId("demo-customer-btn")).toBeVisible();
  await expect(page.getByTestId("demo-admin-btn")).toBeVisible();

  // Verify 1-click demo credentials fill the login inputs
  await page.getByTestId("demo-customer-btn").click();
  await expect(page.locator("#login-email")).toHaveValue("somchai@joddi.demo");

  // Verify no horizontal overflow (critical for 360x740 mobile viewport)
  const overflow = await page.evaluate(() => {
    return document.documentElement.scrollWidth - document.documentElement.clientWidth;
  });
  expect(overflow).toBeLessThanOrEqual(1);

  // Navigate to register and verify Simulated banner persists
  await page.getByRole("link", { name: /Create account/i }).click();
  await expect(page).toHaveURL(/\/register$/);
  await expect(page.getByText("Simulated - no real money")).toBeVisible();
});
