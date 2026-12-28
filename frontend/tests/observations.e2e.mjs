import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import axe from "axe-core";
import { chromium } from "playwright-core";

const base = process.env.E2E_BASE_URL ?? "http://127.0.0.1:13240";
const chromePath = process.env.CHROME_EXECUTABLE_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe";
const password = `Synthetic-only-${randomUUID()}!`;
const first = `observation-${randomUUID().slice(0, 12)}@example.test`;
const second = `observation-${randomUUID().slice(0, 12)}@example.test`;
const steps = [];
const step = async (label, action) => { await action(); steps.push(label); console.log(`PASS ${label}`); };

async function registerAndLogin(page, email) {
  await page.goto(`${base}/register`);
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await page.waitForURL("**/login?registered=1");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/dashboard");
  await page.locator("#observations").getByRole("heading", { name: "Record what you notice" }).waitFor();
}

const browser = await chromium.launch({ executablePath: chromePath, headless: true });
try {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const responseHeaders = [];
  const observedIds = [];
  page.on("response", async response => {
    if (response.url().includes("/api/v1/symptoms") || response.url().includes("/api/v1/bleeding")) {
      responseHeaders.push({ status: response.status(), cache: response.headers()["cache-control"] });
      if (response.request().method() === "POST" && response.ok()) {
        const data = await response.json(); observedIds.push(data.id);
      }
    }
  });

  await step("register and authenticate synthetic account", async () => {
    await registerAndLogin(page, first);
    assert.ok((await context.cookies()).some(cookie => cookie.name === "sakhi_session" && cookie.httpOnly));
  });
  const panel = page.locator("#observations");
  await step("symptom severity zero is explicit", async () => {
    await panel.getByLabel("Observation date").fill("2020-03-09");
    await panel.getByLabel("IANA time zone").fill("Asia/Kolkata");
    await panel.getByLabel("Subjective severity (optional)").selectOption("0");
    await panel.getByRole("button", { name: "Save observation" }).click();
    await panel.getByText("cramps · Severity 0").waitFor();
  });
  await step("symptom correction keeps revision protection", async () => {
    await panel.getByRole("button", { name: "Correct" }).first().click();
    await panel.getByLabel("Subjective severity (optional)").selectOption("4");
    await panel.getByRole("button", { name: "Save correction" }).click();
    await panel.getByText("cramps · Severity 4").waitFor();
  });
  await step("bleeding zero and false require a complete anchored window", async () => {
    await panel.getByRole("button", { name: "Bleeding and product use" }).click();
    await panel.getByLabel("Observation date").fill("2020-03-09");
    await panel.getByLabel("IANA time zone").fill("Asia/Kolkata");
    await panel.getByLabel("Flow (optional)").selectOption("light");
    await panel.getByLabel("Overflow during window (optional)").selectOption("false");
    await panel.getByLabel("Distinct leakage incidents (optional)").fill("0");
    await panel.getByLabel("Product type (optional)").selectOption("pad");
    await panel.getByLabel("Actual replacements (optional)").fill("0");
    await panel.getByLabel(/Window start with time-zone offset/).fill("2020-03-09T09:00:00+05:30");
    await panel.getByLabel(/Elapsed minutes/).fill("60");
    await panel.getByLabel(/Window complete/).selectOption("true");
    await panel.getByRole("button", { name: "Save observation" }).click();
    await panel.getByText(/Flow light · Overflow no · Leakage 0 · pad replacements 0/).waitFor();
  });
  await step("incomplete count input is rejected before network mutation", async () => {
    await panel.getByLabel("Observation date").fill("2020-03-10");
    await panel.getByLabel("Distinct leakage incidents (optional)").fill("0");
    const before = responseHeaders.length;
    await panel.getByRole("button", { name: "Save observation" }).click();
    assert.equal(await panel.getByLabel(/Window start with time-zone offset/).evaluate(input => input.checkValidity()), false);
    assert.equal(responseHeaders.length, before);
  });
  await step("bleeding correction and deletion", async () => {
    await panel.getByRole("button", { name: "Correct" }).first().click();
    await panel.getByLabel("Flow (optional)").selectOption("moderate");
    await panel.getByRole("button", { name: "Save correction" }).click();
    await panel.getByText(/Flow moderate · Overflow no · Leakage 0/).waitFor();
    page.once("dialog", dialog => void dialog.accept());
    await panel.getByRole("button", { name: "Delete" }).first().click();
    await panel.getByText("Observation deleted.").waitFor();
    await panel.getByText(/No observations recorded here yet/).waitFor();
  });
  await step("mobile observation form meets basic accessibility checks", async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.addScriptTag({ content: axe.source });
    const violations = await page.evaluate(async () => (await window.axe.run(document.querySelector("#observations"), {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    })).violations.map(item => item.id));
    assert.deepEqual(violations, []);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), true);
  });
  await step("logout clears observation state and a new account cannot read prior records", async () => {
    await page.getByRole("button", { name: /Sign out/ }).click();
    await page.waitForURL("**/login");
    assert.equal(await page.getByText(/cramps · Severity 4/).count(), 0);
    await registerAndLogin(page, second);
    const response = await context.request.get(`${base}/api/v1/symptoms/${observedIds[0]}`);
    assert.equal(response.status(), 404);
    assert.equal(response.headers()["cache-control"], "no-store");
    await panel.getByRole("button", { name: "Symptoms" }).click();
    await panel.getByText(/No observations recorded here yet/).waitFor();
  });
  assert.ok(responseHeaders.length >= 4);
  assert.ok(responseHeaders.every(item => item.cache === "no-store"), JSON.stringify(responseHeaders));
  console.log(`${steps.length} observation browser steps passed`);
} finally {
  await browser.close();
}
