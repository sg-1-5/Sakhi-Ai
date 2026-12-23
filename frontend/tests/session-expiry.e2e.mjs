import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const base = process.env.E2E_BASE_URL ?? "http://127.0.0.1:13230";
const chromePath = process.env.CHROME_EXECUTABLE_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const record = { id: "00000000-0000-4000-8000-000000000001", start_date: "2020-05-01", end_date: null, timezone: "UTC", source: "manual", revision: 1 };
const browser = await chromium.launch({ executablePath: chromePath, headless: true });

try {
  const page = await browser.newPage();
  page.setDefaultTimeout(8000);
  let sessionCalls = 0;
  await page.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (url.pathname === "/api/v1/auth/session") {
      sessionCalls++;
      const expires_at = new Date(Date.now() + (sessionCalls === 1 ? 2500 : 60_000)).toISOString();
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: "synthetic-account", email: "synthetic@example.test" }, expires_at, csrf_token: "synthetic-csrf" }) });
    } else if (url.pathname === "/api/v1/cycles") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [record], next_cursor: null }) });
    }
  });
  await page.goto(`${base}/dashboard`);
  await page.getByRole("heading", { name: "Cycle history" }).waitFor();
  await page.getByRole("heading", { name: "May 1, 2020" }).waitFor();
  try {
    await page.waitForURL("**/login", { timeout: 6500 });
  } catch {
    throw new Error(`Near-future session did not redirect; current URL ${page.url()}, session calls ${sessionCalls}`);
  }
  assert.equal(await page.getByText("May 1, 2020").count(), 0);
  assert.deepEqual(await page.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length, cache: await caches.keys() })), { local: 0, session: 0, cache: [] });
  console.log(`PASS near-future expiry redirect and clearing (session calls: ${sessionCalls})`);
  await page.close();

  const reloaded = await browser.newPage();
  let shortenOnReload = false;
  await reloaded.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (url.pathname === "/api/v1/auth/session") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: "synthetic-account", email: "synthetic@example.test" }, expires_at: new Date(Date.now() + (shortenOnReload ? 2500 : 60_000)).toISOString(), csrf_token: "synthetic-csrf" }) });
    } else if (url.pathname === "/api/v1/cycles") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [record], next_cursor: null }) });
    }
  });
  await reloaded.goto(`${base}/dashboard`);
  await reloaded.getByRole("heading", { name: "May 1, 2020" }).waitFor();
  shortenOnReload = true;
  await reloaded.reload();
  await reloaded.getByRole("heading", { name: "May 1, 2020" }).waitFor();
  await reloaded.waitForURL("**/login", { timeout: 6500 });
  assert.equal(await reloaded.getByText("May 1, 2020").count(), 0);
  console.log("PASS reviewer reload scenario clears records within six seconds");
  await reloaded.close();

  const alreadyExpired = await browser.newPage();
  let expiredHistoryCalls = 0;
  await alreadyExpired.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (url.pathname === "/api/v1/auth/session") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: "synthetic-account", email: "synthetic@example.test" }, expires_at: new Date(Date.now() - 1000).toISOString(), csrf_token: "synthetic-csrf" }) });
    } else if (url.pathname === "/api/v1/cycles") {
      expiredHistoryCalls++;
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [record], next_cursor: null }) });
    }
  });
  await alreadyExpired.goto(`${base}/dashboard`);
  await alreadyExpired.waitForURL("**/login", { timeout: 8000 });
  assert.equal(expiredHistoryCalls, 0);
  console.log("PASS already-expired session does not request history");
  await alreadyExpired.close();

  const pending = await browser.newPage();
  pending.setDefaultTimeout(8000);
  const audit = { starts: 0, signals: 0, aborts: 0 };
  await pending.exposeBinding("__historyAudit", (_, event) => {
    if (event === "start") audit.starts++;
    if (event === "signal") audit.signals++;
    if (event === "abort") audit.aborts++;
  });
  await pending.addInitScript(() => {
    const original = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const url = typeof input === "string" ? input : input.url;
      if (url.includes("/api/v1/cycles")) {
        void window.__historyAudit("start");
        if (init?.signal) {
          void window.__historyAudit("signal");
          init.signal.addEventListener("abort", () => { void window.__historyAudit("abort"); }, { once: true });
        }
      }
      return original(input, init);
    };
  });
  let releasePage;
  let markPageStarted;
  const gate = new Promise(resolve => { releasePage = resolve; });
  const pageStarted = new Promise(resolve => { markPageStarted = resolve; });
  let historyCalls = 0;
  await pending.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (url.pathname === "/api/v1/auth/session") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: "synthetic-account", email: "synthetic@example.test" }, expires_at: new Date(Date.now() + 4000).toISOString(), csrf_token: "synthetic-csrf" }) });
    } else if (url.pathname === "/api/v1/cycles") {
      historyCalls++;
      if (historyCalls === 1) {
        await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [record], next_cursor: "synthetic-next" }) });
      } else {
        markPageStarted();
        await gate;
        try { await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [record], next_cursor: null }) }); }
        catch { /* Navigation may cancel the request before fulfillment. */ }
      }
    }
  });
  await pending.goto(`${base}/dashboard`);
  await pending.getByRole("heading", { name: "May 1, 2020" }).waitFor();
  await pending.getByRole("button", { name: "Next →" }).click();
  await Promise.race([pageStarted, new Promise((_, reject) => setTimeout(() => reject(new Error("Second page request did not start")), 8000))]);
  await pending.waitForURL("**/login", { timeout: 8000 });
  releasePage();
  await new Promise(resolve => setTimeout(resolve, 200));
  assert.equal(await pending.getByText("May 1, 2020").count(), 0);
  assert.equal(audit.starts >= 2, true);
  assert.equal(audit.signals >= 2 && audit.aborts >= 1, true, `History request was not canceled after expiry: ${JSON.stringify(audit)}`);
  console.log("PASS pending history request canceled after expiry");
  await pending.close();

  const mutation = await browser.newPage();
  mutation.setDefaultTimeout(8000);
  let releaseMutation;
  let markMutationStarted;
  const mutationGate = new Promise(resolve => { releaseMutation = resolve; });
  const mutationStarted = new Promise(resolve => { markMutationStarted = resolve; });
  let historyAfterMutation = 0;
  await mutation.route("**/api/v1/**", async route => {
    const url = new URL(route.request().url());
    const headers = { "Content-Type": "application/json", "Cache-Control": "no-store" };
    if (url.pathname === "/api/v1/auth/session") {
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ user: { id: "synthetic-account", email: "synthetic@example.test" }, expires_at: new Date(Date.now() + 4000).toISOString(), csrf_token: "synthetic-csrf" }) });
    } else if (url.pathname === "/api/v1/cycles") {
      historyAfterMutation++;
      await route.fulfill({ status: 200, headers, body: JSON.stringify({ items: [], next_cursor: null }) });
    } else if (url.pathname === "/api/v1/periods") {
      markMutationStarted();
      await mutationGate;
      try { await route.fulfill({ status: 201, headers, body: JSON.stringify(record) }); }
      catch { /* Navigation may cancel the response after expiry. */ }
    }
  });
  await mutation.goto(`${base}/dashboard`);
  await mutation.getByRole("heading", { name: "No records here yet" }).waitFor();
  await mutation.getByText("0 loaded").waitFor();
  const initialHistoryCalls = historyAfterMutation;
  await mutation.getByLabel("Start date", { exact: true }).fill("2020-05-01");
  await mutation.getByLabel("Time zone", { exact: true }).fill("UTC");
  await mutation.getByRole("button", { name: "Save period start" }).click();
  await Promise.race([mutationStarted, new Promise((_, reject) => setTimeout(() => reject(new Error("Mutation request did not start")), 8000))]);
  await mutation.waitForURL("**/login", { timeout: 8000 });
  releaseMutation();
  await new Promise(resolve => setTimeout(resolve, 200));
  assert.equal(historyAfterMutation, initialHistoryCalls, "An expired mutation response triggered a history reload");
  assert.equal(await mutation.getByText("Period start recorded.").count(), 0);
  assert.equal(await mutation.getByText("2020-05-01").count(), 0);
  console.log("PASS late mutation response cannot restore sensitive state");
  await mutation.close();
} finally { await browser.close(); }
