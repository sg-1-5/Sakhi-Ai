import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const base = process.env.E2E_BASE_URL;
const username = process.env.E2E_BASIC_USER;
const password = process.env.E2E_BASIC_PASSWORD;
if (!base || !username || !password) throw new Error("Isolated demo URL and tester credentials required");
const browser = await chromium.launch({
  executablePath: process.env.CHROME_EXECUTABLE_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe",
  headless: true,
});
try {
  const context = await browser.newContext({ httpCredentials: { username, password } });
  const page = await context.newPage();
  await page.route("**/api/v1/auth/session", route => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      user: { id: "synthetic", email: "demo@example.test" },
      expires_at: "2099-01-01T00:00:00Z",
      csrf_token: "synthetic",
    }),
  }));
  await page.goto(`${base}/chat`);
  await page.getByText("Start a conversation preview").waitFor();
  assert.equal(await page.locator("textarea").count(), 0);
  await page.getByRole("button", { name: "What can this preview do?" }).click();
  await page.getByText(/This is a synthetic chat preview/).waitFor();
  console.log("PASS: synthetic preview accepts preset questions and has no free-text field");
} finally {
  await browser.close();
}
