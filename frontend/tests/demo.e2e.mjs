import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import axe from "axe-core";

const base = process.env.E2E_BASE_URL ?? "http://127.0.0.1:13250";
const chromePath = process.env.CHROME_EXECUTABLE_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const browser = await chromium.launch({ executablePath: chromePath, headless: true });
const steps = [];
async function step(name, action) { await action(); steps.push(name); console.log(`PASS ${name}`); }

try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  let account = "demo-a";
  let expiresAt = "2099-01-01T00:00:00Z";
  let unauthorized = false;
  const apiPaths = [];
  await page.route("**/api/v1/**", async route => {
    const path = new URL(route.request().url()).pathname;
    apiPaths.push(path);
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (path === "/api/v1/auth/session" && route.request().method() === "GET") {
      if (unauthorized) await route.fulfill({ status: 401, headers, body: "{}" });
      else await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: account, email: `${account}@example.test` }, expires_at: expiresAt, csrf_token: `csrf-${account}` }) });
      return;
    }
    if (path === "/api/v1/auth/session" && route.request().method() === "DELETE") {
      await route.fulfill({ status: 204, headers });
      return;
    }
    throw Error(`Unexpected API request: ${path}`);
  });

  await step("unauthenticated reminder route redirects", async () => {
    unauthorized = true;
    await page.goto(`${base}/notifications`);
    await page.waitForURL("**/login");
    unauthorized = false;
  });

  await step("reminder preview requires opt-in and allows cancellation", async () => {
    await page.goto(`${base}/notifications`);
    await page.getByRole("heading", { name: "Reminder preferences" }).waitFor();
    await page.getByRole("heading", { name: "Nothing here yet" }).waitFor();
    await page.getByLabel("Enable preview preferences").check();
    await page.getByLabel("Period check-ins").check();
    await page.getByRole("button", { name: "Update preview" }).click();
    await page.getByText("Period check-in preview").waitFor();
    await page.getByRole("button", { name: "Mark read" }).click();
    await page.getByText("Read · Generic preview, without health details").waitFor();
    await page.getByRole("button", { name: "Cancel preview" }).click();
    await page.getByRole("heading", { name: "Nothing here yet" }).waitFor();
    await page.getByRole("button", { name: "Turn off and clear" }).click();
    assert.equal(await page.getByLabel("Enable preview preferences").isChecked(), false);
    assert.equal(apiPaths.every(path => path === "/api/v1/auth/session"), true);
  });

  await step("chat preview abstains, supports language and clears conversation", async () => {
    await page.getByRole("link", { name: /Chat demo/ }).click();
    await page.waitForURL("**/chat");
    await page.getByLabel("Your message").fill("What does this demo do?");
    await page.getByRole("button", { name: "Send" }).click();
    await page.getByText(/I cannot review your records/).waitFor();
    await page.getByText("No citations are available in this synthetic preview.").waitFor();
    await page.getByLabel("Reply language").selectOption("hi");
    await page.getByRole("button", { name: "Where can I find my cycle history?" }).click();
    await page.getByText(/काल्पनिक चैट पूर्वावलोकन/).waitFor();
    await page.getByRole("button", { name: "Clear conversation" }).click();
    await page.getByRole("heading", { name: "Start a conversation preview" }).waitFor();
    assert.equal(await page.locator(".chat-thread").getByText("What does this demo do?").count(), 0);
    assert.equal(apiPaths.every(path => path === "/api/v1/auth/session"), true);
  });

  await step("mobile preview has no storage or automated accessibility violations", async () => {
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
    assert.deepEqual(await page.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length, caches: await caches.keys() })), { local: 0, session: 0, caches: [] });
    await page.addScriptTag({ content: axe.source });
    const violations = await page.evaluate(async () => (await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] } })).violations.map(item => item.id));
    assert.deepEqual(violations, []);
  });

  await step("near-future expiry removes chat and redirects", async () => {
    expiresAt = new Date(Date.now() + 2000).toISOString();
    await page.reload();
    await page.getByRole("heading", { name: "Start a conversation preview" }).waitFor();
    await page.waitForURL("**/login", { timeout: 6000 });
    assert.equal(await page.getByLabel("Your message").count(), 0);
  });

  await step("account switch invalidates the existing preview", async () => {
    expiresAt = "2099-01-01T00:00:00Z";
    await page.goto(`${base}/chat`);
    await page.getByRole("heading", { name: "Start a conversation preview" }).waitFor();
    account = "demo-b";
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await page.waitForURL("**/login");
  });

  await context.close();
  console.log(`${steps.length} demo browser steps passed`);
} finally {
  await browser.close();
}
