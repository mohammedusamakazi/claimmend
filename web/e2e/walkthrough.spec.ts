import { expect, type Page, test } from "@playwright/test";

// Runs against the demo stack after `python -m simulator.seed`: three weeks of synthetic clinic
// work, with the last days left unworked. CI uploads web/screenshots/ with the videos.
const PASSWORD = process.env.CLAIMMEND_OWNER_PASSWORD ?? "demo-owner-password";

async function shot(page: Page, name: string): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `screenshots/${name}.png` });
}

async function signIn(page: Page, username: string): Promise<void> {
  await page.goto("/");
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Claims" })).toBeVisible();
}

test("billing staff work the morning queue", async ({ page }) => {
  await signIn(page, "billing");
  await expect(page.locator("table tbody tr").first()).toBeVisible();
  await shot(page, "1-queue");

  await page.getByRole("link", { name: "Approvals" }).click();
  await expect(page.getByRole("heading", { name: /Waiting for a decision/ })).toBeVisible();
  const before = await page.getByRole("button", { name: "Approve" }).count();
  expect(before).toBeGreaterThan(0);
  await shot(page, "2-approvals");
  const decided = page.waitForResponse((r) => r.url().includes("/api/proposals/") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Approve" }).first().click();
  expect((await decided).ok()).toBe(true);

  await page.getByRole("link", { name: "Claims" }).click();
  await page.locator("table tbody tr a").first().click();
  await expect(page.getByRole("button", { name: "Check again" })).toBeVisible();
  await shot(page, "3-case");
});

test("the owner reads the rejection X-ray and verifies the audit log", async ({ page }) => {
  await signIn(page, "owner");
  await page.getByRole("link", { name: "Reports" }).click();
  await expect(page.getByRole("heading", { name: "Rejection X-ray" })).toBeVisible();
  await expect(page.locator(".tile").filter({ hasText: "Accepted first time" })).toBeVisible();
  await shot(page, "4-reports");

  await page.getByRole("link", { name: "Skipped payers" }).click();
  await expect(page.getByRole("heading", { name: /Skipped payers/ })).toBeVisible();

  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Verify the hash chain" }).click();
  await expect(page.getByText(/^Intact: \d+ entries verified/)).toBeVisible();
  await shot(page, "5-audit");
});
