import assert from "node:assert/strict";
import { randomBytes, randomUUID } from "node:crypto";
import { chromium } from "playwright-core";

const base = process.env.E2E_BASE_URL;
if (!base) throw new Error("E2E_BASE_URL must identify a disposable prototype");
const browser = await chromium.launch({
  executablePath: process.env.CHROME_EXECUTABLE_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe",
  headless: true,
});

try {
  const context = await browser.newContext({
    ignoreHTTPSErrors: new URL(base).hostname === "127.0.0.1",
  });
  const page = await context.newPage();
  const email = `prototype-${randomUUID()}@example.test`;
  const password = randomBytes(24).toString("base64url");
  await page.goto(`${base}/dashboard`);
  await page.waitForURL("**/login");
  await page.getByRole("link", { name: "Create an account" }).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const registered = page.waitForResponse(response => new URL(response.url()).pathname === "/api/v1/auth/register");
  await page.getByRole("button", { name: "Create account" }).click();
  assert.equal((await registered).status(), 201, "Registration response");
  await page.waitForURL(url => url.pathname === "/login" && url.searchParams.get("registered") === "1");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/dashboard");
  const cookie = (await context.cookies()).find(item => item.name === "sakhi_session");
  assert.ok(cookie?.secure && cookie.httpOnly && cookie.sameSite === "Lax");

  await page.locator("#start-date").selectOption("2020-01-01");
  await page.getByRole("button", { name: "Save period start" }).click();
  await page.getByText("Period start recorded.").waitFor();
  await page.getByRole("button", { name: "Add end date" }).click();
  await page.locator("#edit-end").selectOption("2020-01-05");
  await page.getByRole("button", { name: "Save changes" }).click();
  await page.getByText("Period completed.").waitFor();
  await page.locator("#observation-date").selectOption("2020-01-01");
  await page.getByRole("button", { name: "Save observation" }).click();
  await page.getByText("Observation recorded.").waitFor();
  await page.getByRole("button", { name: "Bleeding and product use" }).click();
  await page.locator("#observation-date").selectOption("2020-01-01");
  await page.locator("#observation-example").selectOption("detailed");
  await page.getByRole("button", { name: "Save observation" }).click();
  await page.getByText("Observation recorded.").waitFor();

  await page.getByRole("link", { name: "Chat demo" }).click();
  await page.getByText("Start a conversation preview").waitFor();
  assert.equal(await page.locator("textarea").count(), 0);
  await page.getByRole("button", { name: "What can this preview do?" }).click();
  await page.getByText(/This is a synthetic chat preview/).waitFor();
  await page.goto(`${base}/dashboard`);
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL("**/login");
  console.log("PASS: HTTPS registration, login, secure session, presets, preview and logout");
} finally {
  await browser.close();
}
