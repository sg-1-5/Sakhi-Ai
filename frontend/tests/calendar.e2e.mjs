import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import axe from "axe-core";

const base = process.env.E2E_BASE_URL ?? "http://127.0.0.1:13240";
const chromePath = process.env.CHROME_EXECUTABLE_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const period = (id, start_date, end_date = null) => ({ id, start_date, end_date, timezone: "UTC", source: "manual", revision: 1 });
const items = [period("four", "2024-02-29"), period("three", "2024-01-31", "2024-02-02"), period("two", "2024-01-01", "2024-01-05")];
const calls = [];
const steps = [];
async function step(label, action) { await action(); steps.push(label); console.log(`PASS ${label}`); }

async function mockApi(page, expiresAt = "2099-01-01T00:00:00Z", mode = "normal") {
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (url.pathname === "/api/v1/auth/session") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: "synthetic-account", email: "synthetic@example.test" }, expires_at: expiresAt, csrf_token: "synthetic-csrf" }) });
      return;
    }
    if (url.pathname === "/api/v1/cycles") {
      calls.push(url);
      const limit = url.searchParams.get("limit");
      const cursor = url.searchParams.get("cursor");
      const historyPage = mode === "partial" && limit === "100"
        ? { items: Array.from({ length: 100 }, (_, index) => period(`${cursor ?? "first"}-${index}`, new Date(Date.UTC(2024, 0, 1) - ((cursor === "third" ? 200 : cursor === "second" ? 100 : 0) + index) * 86_400_000).toISOString().slice(0, 10))), next_cursor: cursor === "third" ? "fourth" : cursor === "second" ? "third" : "second" }
        : mode === "duplicate" && limit === "100" ? { items: [items[0]], next_cursor: cursor ? null : "again" }
        : limit === "100" ? cursor ? { items: [period("one", "2023-12-01", "2023-12-04")], next_cursor: null } : { items, next_cursor: "synthetic-next" } : { items, next_cursor: null };
      await route.fulfill({ status: 200, headers, body: JSON.stringify(historyPage) });
      return;
    }
    await route.fulfill({ status: 404, headers, body: JSON.stringify({ error: { code: "not_found", message: "Not found" } }) });
  });
}

const browser = await chromium.launch({ executablePath: chromePath, headless: true });
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  await mockApi(page);
  await step("authenticated dashboard loads two bounded analytics pages", async () => {
    await page.goto(`${base}/dashboard`);
    await page.getByText("4 loaded").waitFor();
    const analyticsCalls = calls.filter(call => call.searchParams.get("limit") === "100");
    assert.deepEqual(new Set(analyticsCalls.map(call => call.searchParams.get("cursor"))), new Set([null, "synthetic-next"]));
    assert.ok(analyticsCalls.length <= 3); // Next development mode may mount the view twice.
    assert.ok(calls.some(call => call.searchParams.get("cursor") === "synthetic-next"));
    assert.match(await page.locator("#calendar").innerText(), /2 consecutive loaded start pairs|3 consecutive loaded start pairs/);
  });
  await step("month and year navigation preserve calendar dates", async () => {
    const now = new Date();
    let year = now.getFullYear();
    let month = now.getMonth() + 1;
    while (year > 2024) { await page.getByRole("button", { name: "Previous year" }).click(); year--; }
    while (month > 2) { await page.getByRole("button", { name: "Previous month" }).click(); month--; }
    while (month < 2) { await page.getByRole("button", { name: "Next month" }).click(); month++; }
    await page.getByRole("heading", { name: "February 2024" }).waitFor();
    await page.getByRole("img", { name: "29 February 2024, ongoing period start recorded", exact: true }).waitFor();
    await page.getByRole("img", { name: "1 February 2024, within a completed period", exact: true }).waitFor();
    await page.getByRole("img", { name: "3 February 2024, no record loaded", exact: true }).waitFor();
  });
  await step("analytics filter uses inclusive start-date parameters", async () => {
    await page.getByLabel("From start date", { exact: true }).last().fill("2024-01-01");
    await page.getByLabel("Through start date", { exact: true }).last().fill("2024-02-29");
    await page.getByRole("button", { name: "Apply range" }).click();
    await page.getByText("4 loaded").waitFor();
    assert.ok(calls.some(call => call.searchParams.get("limit") === "100" && call.searchParams.get("from_date") === "2024-01-01" && call.searchParams.get("through_date") === "2024-02-29"));
  });
  await step("mobile calendar has no overflow or automated accessibility violations", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
    await page.addScriptTag({ content: axe.source });
    const violations = await page.evaluate(async () => (await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] } })).violations.map(item => ({ id: item.id, targets: item.nodes.map(node => node.target) })));
    assert.deepEqual(violations, []);
  });
  await step("recorded health data is absent from browser storage", async () => {
    assert.deepEqual(await page.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length, caches: await caches.keys() })), { local: 0, session: 0, caches: [] });
  });
  await context.close();

  const partialContext = await browser.newContext();
  const partialPage = await partialContext.newPage();
  await mockApi(partialPage, "2099-01-01T00:00:00Z", "partial");
  await step("pagination cap explicitly labels incomplete analytics", async () => {
    await partialPage.goto(`${base}/dashboard`);
    await partialPage.getByText("300 loaded").waitFor();
    await partialPage.getByText("More history exists beyond this limit; measurements are partial.").waitFor();
  });
  await partialContext.close();

  const duplicateContext = await browser.newContext();
  const duplicatePage = await duplicateContext.newPage();
  await mockApi(duplicatePage, "2099-01-01T00:00:00Z", "duplicate");
  await step("duplicate pages are deduplicated and visibly qualified", async () => {
    await duplicatePage.goto(`${base}/dashboard`);
    await duplicatePage.getByText("1 loaded").waitFor();
    await duplicatePage.getByText("A record repeated across pages.", { exact: false }).waitFor();
  });
  await duplicateContext.close();

  const expiryContext = await browser.newContext();
  const expiryPage = await expiryContext.newPage();
  await mockApi(expiryPage, new Date(Date.now() + 4000).toISOString());
  await step("session expiry removes calendar and redirects without reload", async () => {
    await expiryPage.goto(`${base}/dashboard`);
    await expiryPage.getByText("4 loaded").waitFor();
    await expiryPage.waitForURL("**/login", { timeout: 10000 });
    assert.equal(await expiryPage.getByText("Calendar & history").count(), 0);
  });
  await expiryContext.close();

  const switchContext = await browser.newContext();
  const switchPage = await switchContext.newPage();
  let accountId = "synthetic-first";
  let releaseOldPage;
  let sawOldPage;
  const oldPageGate = new Promise(resolve => { releaseOldPage = resolve; });
  const oldPageRequested = new Promise(resolve => { sawOldPage = resolve; });
  const oldCursors = [];
  await switchPage.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (url.pathname === "/api/v1/auth/session" && route.request().method() === "DELETE") {
      accountId = "synthetic-second";
      await route.fulfill({ status: 204, headers: { "Cache-Control": "no-store" }, body: "" });
    } else if (url.pathname === "/api/v1/auth/session") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: accountId, email: `${accountId}@example.test` }, expires_at: "2099-01-01T00:00:00Z", csrf_token: "synthetic-csrf" }) });
    } else if (url.pathname === "/api/v1/cycles" && url.searchParams.get("limit") === "100" && accountId === "synthetic-first") {
      oldCursors.push(url.searchParams.get("cursor"));
      sawOldPage();
      await oldPageGate;
      try { await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [period("old-account-record", "2024-02-29")], next_cursor: "old-account-cursor" }) }); }
      catch { /* The browser canceled the old request. */ }
    } else if (url.pathname === "/api/v1/cycles") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [], next_cursor: null }) });
    }
  });
  await step("logout and account change cancel old paginated history", async () => {
    await switchPage.goto(`${base}/dashboard`);
    await Promise.race([oldPageRequested, new Promise((_, reject) => setTimeout(() => reject(new Error("Old history request did not start")), 10000))]);
    await switchPage.getByRole("button", { name: "Sign out" }).click();
    await switchPage.waitForURL("**/login", { timeout: 10000 });
    releaseOldPage();
    await switchPage.goto(`${base}/dashboard`);
    await switchPage.getByText("0 loaded").waitFor();
    assert.ok(oldCursors.length >= 1 && oldCursors.length <= 2);
    assert.ok(oldCursors.every(cursor => cursor === null));
    assert.equal(await switchPage.getByText("old-account-record").count(), 0);
  });
  await switchContext.close();
  console.log(`${steps.length} browser steps passed, 0 failed`);
} finally { await browser.close(); }
