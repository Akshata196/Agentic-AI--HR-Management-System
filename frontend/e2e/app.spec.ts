import { expect, test } from "@playwright/test";
import { futureWeekday, login, logout } from "./helpers";

test("login: wrong password is rejected, right password opens the app", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Employee ID or e-mail").fill("E004");
  await page.getByLabel("Password").fill("definitely-wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Invalid", { exact: false }).first()).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);

  await login(page, "E004");
  await expect(page).toHaveURL(/\/$/);
  await logout(page);
  await page.goto("/leave"); // protected page sends a logged-out visitor back to the login form
  await expect(page).toHaveURL(/\/login$/);
});

test("onboarding: HR starts it and every step completes", async ({ page }) => {
  await login(page, "E001");
  await page.goto("/workflows?new=1");
  const dialog = page.getByRole("dialog");
  await dialog.locator('[name="name"]').fill("Eve Adams E2E");
  await dialog.locator('[name="email"]').fill("eve.adams.e2e@atliq.com");
  await dialog.locator('[name="title"]').fill("QA Engineer");
  await dialog.locator('[name="department"]').fill("Engineering");
  await dialog.locator('[name="manager_id"]').selectOption({ label: "David Wilson (Engineering Manager)" });
  await dialog.getByRole("button", { name: "Start", exact: true }).click();

  await expect(page.getByText("Onboarding completed.").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: /Run #\d+/ })).toBeVisible();
  await expect(page.getByText("completed", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("failed", { exact: true })).toHaveCount(0);

  await page.goto("/employees");
  await page.getByPlaceholder(/search/i).fill("Eve Adams E2E");
  await expect(page.getByText("Eve Adams E2E").first()).toBeVisible();
});

test("leave: employee applies, manager approves, employee sees it approved", async ({ page }) => {
  const start = futureWeekday(2); // a Tuesday about 4 weeks out
  const end = futureWeekday(3);

  await login(page, "E004");
  await page.goto("/leave");
  await page.getByLabel("Start date").fill(start);
  await page.getByLabel("End date").fill(end);
  await page.getByLabel("Reason (optional)").fill("E2E test trip");
  await page.getByRole("button", { name: "Submit request" }).click();
  await expect(page.getByRole("tab", { name: "My requests" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("pending", { exact: true }).first()).toBeVisible();
  await logout(page);

  await login(page, "E003");
  await page.goto("/leave");
  await page.getByRole("tab", { name: "Approvals" }).click();
  await expect(page.getByText("E2E test trip")).toBeVisible();
  await page.getByRole("button", { name: "Approve" }).first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Confirm approval" }).click();
  await expect(page.getByText("Request approved.").first()).toBeVisible();
  await logout(page);

  await login(page, "E004");
  await page.goto("/leave");
  await page.getByRole("tab", { name: "My requests" }).click();
  await expect(page.getByText("approved", { exact: true }).first()).toBeVisible();
});
