import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { promisify } from "node:util";
import axe from "axe-core";
import { chromium } from "playwright-core";

const execFileAsync = promisify(execFile);
const base = process.env.E2E_BASE_URL ?? "http://127.0.0.1:13230";
const chromePath = process.env.CHROME_EXECUTABLE_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const account = `dashboard-${randomUUID().slice(0, 12)}@example.test`;
const otherAccount = `dashboard-${randomUUID().slice(0, 12)}@example.test`;
const password = `Synthetic-only-${randomUUID()}!`;
const steps = [];

async function step(label, action) {
  await action();
  steps.push(label);
  console.log(`PASS ${label}`);
}

async function scanAccessibility(page) {
  await page.addScriptTag({ content: axe.source });
  const violations = await page.evaluate(async () => {
    const result = await window.axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    });
    return result.violations.map(item => ({
      id: item.id,
      nodes: item.nodes.map(node => ({ target: node.target, contrast: node.any.map(check => check.data) })),
    }));
  });
  assert.deepEqual(violations, [], `Accessibility violations: ${JSON.stringify(violations)}`);
}

async function signIn(page, email) {
  await page.goto(`${base}/login`);
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/dashboard", { timeout: 15000 });
  await page.getByRole("heading", { name: "Cycle history" }).waitFor();
}

async function register(page, email) {
  await page.goto(`${base}/register`);
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL("**/login?registered=1", { timeout: 15000 });
  await page.getByText("Account created. You can sign in now.").waitFor();
}

const browser = await chromium.launch({ executablePath: chromePath, headless: true });
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const cacheChecks = [];
  let consoleLeak = false;
  page.on("response", response => {
    if (response.url().includes("/api/v1/")) {
      cacheChecks.push(response.headers()["cache-control"] === "no-store");
    }
  });
  page.on("console", entry => {
    const output = entry.text();
    if (output.includes(account) || output.includes("2020-")) consoleLeak = true;
  });

  await step("landing page accessibility", async () => {
    await page.goto(base);
    await scanAccessibility(page);
  });
  await step("protected dashboard redirects unauthenticated browser", async () => {
    await page.goto(`${base}/dashboard`);
    await page.waitForURL("**/login", { timeout: 15000 });
    await scanAccessibility(page);
  });
  await step("registration and login use real browser cookies", async () => {
    await page.goto(`${base}/register`);
    await scanAccessibility(page);
    await register(page, account);
    await signIn(page, account);
    const cookie = (await context.cookies()).find(item => item.name === "sakhi_session");
    assert.ok(cookie?.httpOnly);
    assert.equal(cookie.sameSite, "Lax");
    assert.equal(cookie.secure, false); // This test backend is local development only.
    await page.getByRole("heading", { name: "No records here yet" }).waitFor();
  });
  await step("real session opens synthetic reminder and chat previews", async () => {
    await page.getByRole("link", { name: /Reminders demo/ }).click();
    await page.waitForURL("**/notifications");
    await page.getByRole("heading", { name: "Reminder preferences" }).waitFor();
    await page.getByRole("link", { name: /Chat demo/ }).click();
    await page.waitForURL("**/chat");
    await page.getByLabel("Your message").fill("What can this preview do?");
    await page.getByRole("button", { name: "Send" }).click();
    await page.getByText(/I cannot review your records/).waitFor();
    await page.getByRole("link", { name: /Dashboard/ }).click();
    await page.waitForURL("**/dashboard");
    await page.getByRole("heading", { name: "Cycle history" }).waitFor();
  });
  await step("loading, empty and browser-storage states", async () => {
    await page.route("**/api/v1/cycles**", async route => {
      await new Promise(resolve => setTimeout(resolve, 350));
      await route.continue();
    });
    await page.reload();
    await page.getByText("Opening your space…").waitFor();
    await page.getByRole("heading", { name: "No records here yet" }).waitFor();
    await page.unroute("**/api/v1/cycles**");
    const storage = await page.evaluate(async () => ({
      local: localStorage.length,
      session: sessionStorage.length,
      cacheNames: await caches.keys(),
    }));
    assert.deepEqual(storage, { local: 0, session: 0, cacheNames: [] });
  });
  await step("CSRF, Origin and no-store protection", async () => {
    const result = await page.evaluate(async () => {
      const current = await fetch("/api/v1/auth/session", { credentials: "same-origin" });
      const session = await current.json();
      const body = JSON.stringify({ date: "2020-01-01", timezone: "UTC" });
      const missing = await fetch("/api/v1/periods", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() }, body });
      const wrong = await fetch("/api/v1/periods", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID(), "X-CSRF-Token": "wrong" }, body });
      const history = await fetch("/api/v1/cycles", { credentials: "same-origin", cache: "no-store" });
      return { missing: missing.status, wrong: wrong.status, currentNoStore: current.headers.get("cache-control"), historyNoStore: history.headers.get("cache-control"), csrf: session.csrf_token };
    });
    assert.equal(result.missing, 403);
    assert.equal(result.wrong, 403);
    assert.equal(result.currentNoStore, "no-store");
    assert.equal(result.historyNoStore, "no-store");
    const badOrigin = await context.request.post(`${base}/api/v1/periods`, {
      headers: { Origin: "https://untrusted.invalid", "X-CSRF-Token": result.csrf, "Idempotency-Key": randomUUID() },
      data: { date: "2020-01-01", timezone: "UTC" },
    });
    assert.equal(badOrigin.status(), 403);
  });
  await step("period creation and nullable ongoing end date", async () => {
    await page.getByLabel("Start date", { exact: true }).fill("2020-01-01");
    await page.getByLabel("Time zone", { exact: true }).fill("UTC");
    await page.getByRole("button", { name: "Save period start" }).click();
    await page.getByText("Period start recorded.").waitFor();
    await page.getByText("Ongoing · end date not recorded").waitFor();
  });
  let firstId;
  await step("cross-account period isolation", async () => {
    firstId = await page.evaluate(async () => (await (await fetch("/api/v1/cycles")).json()).items[0].id);
    const other = await browser.newContext();
    try {
      const otherPage = await other.newPage();
      await register(otherPage, otherAccount);
      await signIn(otherPage, otherAccount);
      await otherPage.getByRole("heading", { name: "No records here yet" }).waitFor();
      const foreign = await otherPage.evaluate(async id => {
        const session = await (await fetch("/api/v1/auth/session")).json();
        return (await fetch(`/api/v1/periods/${id}`, { method: "DELETE", credentials: "same-origin", headers: { "X-CSRF-Token": session.csrf_token, "Idempotency-Key": crypto.randomUUID(), "If-Match": '"1"' } })).status;
      }, firstId);
      assert.equal(foreign, 404);
    } finally { await other.close(); }
  });
  await step("completion, correction and stale revision", async () => {
    await page.getByRole("button", { name: "Add end date" }).click();
    await page.locator(".edit-form").getByLabel("End date").fill("2020-01-05");
    await page.locator(".edit-form").getByRole("button", { name: "Save changes" }).click();
    await page.getByText("Period completed.").waitFor();
    await page.getByRole("button", { name: "Correct" }).click();
    await page.locator(".edit-form").getByLabel("Start date").fill("2020-01-02");
    await page.locator(".edit-form").getByLabel("End date").fill("2020-01-06");
    await page.locator(".edit-form").getByRole("button", { name: "Save changes" }).click();
    await page.getByText("Record updated.").waitFor();
    const stale = await page.evaluate(async id => {
      const session = await (await fetch("/api/v1/auth/session")).json();
      return (await fetch(`/api/v1/periods/${id}`, { method: "PUT", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token, "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify({ start_date: "2020-01-02", end_date: "2020-01-06", timezone: "UTC", expected_revision: 1 }) })).status;
    }, firstId);
    assert.equal(stale, 409);
  });
  await step("validation error and deletion", async () => {
    await page.getByLabel("Start date", { exact: true }).fill("2020-01-10");
    await page.getByLabel("Time zone", { exact: true }).fill("Invalid/Zone");
    await page.getByRole("button", { name: "Save period start" }).click();
    await page.getByRole("alert").getByText("Please check the information you entered.").waitFor();
    page.once("dialog", dialog => dialog.accept());
    await page.getByRole("button", { name: "Delete" }).click();
    await page.getByText("Record deleted.").waitFor();
    await page.getByRole("heading", { name: "No records here yet" }).waitFor();
  });
  await step("idempotent replay and multi-page history", async () => {
    const seed = await page.evaluate(async () => {
      const session = await (await fetch("/api/v1/auth/session")).json();
      const headers = () => ({ "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token, "Idempotency-Key": crypto.randomUUID() });
      const statuses = [];
      let replaySameId = false;
      for (let index = 0; index < 9; index++) {
        const start = `2020-02-${String(1 + index * 3).padStart(2, "0")}`;
        const body = JSON.stringify({ date: start, timezone: "UTC" });
        const requestHeaders = headers();
        const created = await fetch("/api/v1/periods", { method: "POST", credentials: "same-origin", headers: requestHeaders, body });
        statuses.push(created.status);
        const record = await created.json();
        if (index === 0) {
          const replay = await fetch("/api/v1/periods", { method: "POST", credentials: "same-origin", headers: requestHeaders, body });
          replaySameId = replay.status === 201 && (await replay.json()).id === record.id;
        }
        if (index < 8) {
          const end = `2020-02-${String(2 + index * 3).padStart(2, "0")}`;
          const closed = await fetch(`/api/v1/periods/${record.id}/end`, { method: "PUT", credentials: "same-origin", headers: headers(), body: JSON.stringify({ date: end }) });
          statuses.push(closed.status);
        }
      }
      return { statuses, replaySameId };
    });
    assert.equal(seed.statuses.length, 17);
    assert.ok(seed.statuses.every(status => status === 201 || status === 200));
    assert.equal(seed.replaySameId, true);
    await page.reload();
    await page.getByText("8 on this page").waitFor();
    await page.getByText("Ongoing · end date not recorded").waitFor();
    await page.getByRole("button", { name: "Next →" }).click();
    await page.getByRole("region", { name: "Period records" }).getByText("Page 2", { exact: true }).waitFor();
    await page.getByText("1 on this page").waitFor();
    await page.getByRole("button", { name: "← Previous" }).click();
    await page.getByRole("region", { name: "Period records" }).getByText("Page 1", { exact: true }).waitFor();
    const storage = await page.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length, cacheNames: await caches.keys() }));
    assert.deepEqual(storage, { local: 0, session: 0, cacheNames: [] });
  });
  await step("dashboard hides records when advertised session time expires", async () => {
    const expiresAt = new Date(Date.now() + 2500).toISOString();
    await page.route("**/api/v1/auth/session", async route => {
      const response = await route.fetch();
      const body = await response.json();
      body.expires_at = expiresAt;
      await route.fulfill({ response, body: JSON.stringify(body) });
    });
    await page.reload();
    await page.getByRole("heading", { name: "Cycle history" }).waitFor();
    await page.waitForURL("**/login", { timeout: 10000 });
    await page.unroute("**/api/v1/auth/session");
    await signIn(page, account);
  });
  await step("mobile layout and accessible controls", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole("heading", { name: "Cycle history" }).waitFor();
    assert.equal(await page.getByRole("button", { name: "Sign out" }).isVisible(), true);
    assert.equal(await page.getByLabel("From start date").count(), 2);
    const dimensions = await page.evaluate(() => ({ width: innerWidth, scrollWidth: document.documentElement.scrollWidth }));
    assert.ok(dimensions.scrollWidth <= dimensions.width + 1, "mobile view has horizontal overflow");
    await scanAccessibility(page);
    if (process.env.E2E_SCREENSHOT_PATH) await page.screenshot({ path: process.env.E2E_SCREENSHOT_PATH, fullPage: true });
  });
  await step("logout clears the cookie and protects the route", async () => {
    await page.getByRole("button", { name: "Sign out" }).click();
    await page.waitForURL("**/login", { timeout: 15000 });
    assert.equal((await context.cookies()).some(item => item.name === "sakhi_session"), false);
    await page.goto(`${base}/dashboard`);
    await page.waitForURL("**/login", { timeout: 15000 });
  });
  if (process.env.E2E_DB_ADMIN_PASSWORD) {
    await step("expired database session cannot open dashboard", async () => {
      await signIn(page, account);
      const psql = process.env.E2E_PSQL_PATH ?? "C:/Program Files/PostgreSQL/17/bin/psql.exe";
      const dbName = process.env.E2E_DB_NAME ?? "sakhi_dashboard_test";
      assert.ok(dbName.endsWith("_test"), "session expiry requires a disposable test database");
      const args = ["-h", "127.0.0.1", "-p", process.env.E2E_DB_PORT ?? "15433", "-U", process.env.E2E_DB_ADMIN_USER ?? "dashboard_admin", "-d", dbName, "-v", "ON_ERROR_STOP=1"];
      const options = { env: { ...process.env, PGPASSWORD: process.env.E2E_DB_ADMIN_PASSWORD } };
      const cluster = await execFileAsync(psql, [...args, "-Atq", "-c", "SHOW data_directory"], options);
      assert.ok(cluster.stdout.includes("sakhi-dashboard-acceptance-"), "session expiry requires the isolated acceptance cluster");
      await execFileAsync(psql, [...args, "-c", "UPDATE sessions SET expires_at = now() - interval '1 second'"], options);
      await page.reload();
      await page.waitForURL("**/login", { timeout: 15000 });
    });
  }
  await step("all API responses are no-store and console is free of observations", async () => {
    assert.ok(cacheChecks.length >= 10);
    assert.ok(cacheChecks.every(Boolean), "an API response lacked Cache-Control: no-store");
    assert.equal(consoleLeak, false);
  });
  await context.close();
  console.log(`Browser acceptance: ${steps.length} passed, 0 failed`);
} finally {
  await browser.close();
}
