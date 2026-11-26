import { expect, test } from "@playwright/test";

test("renders Finora Lite shell with persistent Simulated banner", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByText("Simulated - no real money")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Finora Lite" })).toBeVisible();
});
