import { expect, type Page } from "@playwright/test";

export const PASSWORDS = { E001: "e2e-hr-pass", E003: "e2e-manager-pass", E004: "e2e-employee-pass" } as const;

/** Log in through the real form (as a user would). */
export async function login(page: Page, empId: keyof typeof PASSWORDS) {
  await page.goto("/login");
  await page.getByLabel("Employee ID or e-mail").fill(empId);
  await page.getByLabel("Password").fill(PASSWORDS[empId]);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Log out" })).toBeVisible();
}

export async function logout(page: Page) {
  await page.getByRole("button", { name: "Log out" }).click({ force: true });
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
}

/** ISO date of the next given weekday (0=Sun..6=Sat) at least `minDays` days from today. */
export function futureWeekday(weekday: number, minDays = 28): string {
  const d = new Date();
  d.setDate(d.getDate() + minDays);
  while (d.getDay() !== weekday) d.setDate(d.getDate() + 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
