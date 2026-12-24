import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, test } from "node:test";
import {
  ApiError, currentSession, deletePeriod, historyQuery,
  login, logout, correctPeriod, requestApi, startPeriod,
  observationQuery, observationHistory, createObservation, correctObservation, deleteObservation,
} from "../lib/api.ts";
import config from "../next.config.ts";

const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });

test("session request uses same-origin cookies and no-store", async () => {
  let captured;
  globalThis.fetch = async (path, options) => {
    captured = { path, options };
    return Response.json({ user: { id: "synthetic", email: "synthetic@example.test" }, expires_at: "2030-01-01T00:00:00Z", csrf_token: "synthetic-csrf" });
  };
  await currentSession();
  assert.equal(captured.path, "/api/v1/auth/session");
  assert.equal(captured.options.credentials, "same-origin");
  assert.equal(captured.options.cache, "no-store");
  assert.equal(captured.options.headers.get("X-CSRF-Token"), null);
});

test("login sends credentials only in the request body", async () => {
  let captured;
  globalThis.fetch = async (path, options) => {
    captured = { path, options };
    return Response.json({ user: { id: "synthetic", email: "synthetic@example.test" }, expires_at: "2030-01-01T00:00:00Z", csrf_token: "synthetic-csrf" });
  };
  await login("synthetic@example.test", "synthetic-password-123");
  assert.equal(captured.path, "/api/v1/auth/login");
  assert.deepEqual(JSON.parse(captured.options.body), { email: "synthetic@example.test", password: "synthetic-password-123" });
  assert.equal(captured.options.headers.get("X-CSRF-Token"), null);
});

test("period writes require CSRF and include durable idempotency key", async () => {
  const calls = [];
  globalThis.fetch = async (path, options) => {
    calls.push({ path, options });
    return Response.json({ id: "00000000-0000-4000-8000-000000000001", start_date: "2020-03-09", end_date: null, timezone: "UTC", source: "manual", revision: 1 });
  };
  await assert.rejects(requestApi("/api/v1/periods", { method: "POST", body: { date: "2020-03-09", timezone: "UTC" } }), /CSRF/);
  assert.equal(calls.length, 0);
  await startPeriod("2020-03-09", "UTC", "synthetic-csrf", "synthetic-idempotency-key");
  assert.equal(calls[0].options.headers.get("X-CSRF-Token"), "synthetic-csrf");
  assert.equal(calls[0].options.headers.get("Idempotency-Key"), "synthetic-idempotency-key");
  assert.equal(calls[0].options.credentials, "same-origin");
});

test("deletion sends a quoted revision with session CSRF", async () => {
  let captured;
  globalThis.fetch = async (path, options) => {
    captured = { path, options };
    return new Response(null, { status: 204 });
  };
  const period = { id: "00000000-0000-4000-8000-000000000001", revision: 7 };
  await deletePeriod(period, "synthetic-csrf", "synthetic-idempotency-key");
  assert.equal(captured.options.headers.get("If-Match"), '"7"');
  assert.equal(captured.options.headers.get("X-CSRF-Token"), "synthetic-csrf");
  assert.equal(captured.options.method, "DELETE");
});

test("correction preserves nullable end dates and revision", async () => {
  let captured;
  globalThis.fetch = async (path, options) => {
    captured = { path, options };
    return Response.json({ id: "00000000-0000-4000-8000-000000000001", start_date: "2020-03-09", end_date: null, timezone: "UTC", source: "manual", revision: 3 });
  };
  const period = { id: "00000000-0000-4000-8000-000000000001", revision: 2 };
  await correctPeriod(period, "2020-03-09", null, "UTC", "synthetic-csrf", "synthetic-idempotency-key");
  assert.deepEqual(JSON.parse(captured.options.body), { start_date: "2020-03-09", end_date: null, timezone: "UTC", expected_revision: 2 });
  assert.equal(captured.options.headers.get("X-CSRF-Token"), "synthetic-csrf");
});

test("logout requires the session-bound CSRF token", async () => {
  let called = 0;
  globalThis.fetch = async () => { called++; return new Response(null, { status: 204 }); };
  await assert.rejects(logout(""), /CSRF/);
  assert.equal(called, 0);
  await logout("synthetic-csrf");
  assert.equal(called, 1);
});

test("Next rewrites the public API to a server-side backend origin", async () => {
  const previous = process.env.BACKEND_INTERNAL_URL;
  process.env.BACKEND_INTERNAL_URL = "http://backend:8000";
  try {
    assert.deepEqual(await config.rewrites(), [{ source: "/api/v1/:path*", destination: "http://backend:8000/api/v1/:path*" }]);
  } finally {
    if (previous === undefined) delete process.env.BACKEND_INTERNAL_URL;
    else process.env.BACKEND_INTERNAL_URL = previous;
  }
});

test("Docker build context includes the imported API client", () => {
  const patterns = readFileSync(new URL("../.dockerignore", import.meta.url), "utf8").split(/\r?\n/);
  assert.ok(patterns.includes("!lib/"));
  assert.ok(patterns.includes("!lib/**"));
});

test("history cursor and filters stay in a same-origin query", () => {
  const path = historyQuery(8, "opaque-cursor", "2020-01-01", "2020-12-31");
  assert.equal(path, "/api/v1/cycles?limit=8&cursor=opaque-cursor&from_date=2020-01-01&through_date=2020-12-31");
});

test("observation history is bounded and forwards cancellation", async () => {
  const controller = new AbortController();
  let captured;
  globalThis.fetch = async (path, options) => {
    captured = { path, options };
    return Response.json({ items: [], next_cursor: null });
  };
  assert.equal(observationQuery("symptoms", 8, "opaque"), "/api/v1/symptoms?limit=8&cursor=opaque");
  await observationHistory("symptoms", 8, "opaque", controller.signal);
  assert.equal(captured.path, "/api/v1/symptoms?limit=8&cursor=opaque");
  assert.equal(captured.options.signal, controller.signal);
  assert.equal(captured.options.credentials, "same-origin");
  assert.equal(captured.options.cache, "no-store");
});

test("observation creation, correction and deletion carry session protections", async () => {
  const calls = [];
  globalThis.fetch = async (path, options) => {
    calls.push({ path, options });
    if (options.method === "DELETE") return new Response(null, { status: 204 });
    return Response.json({ id: "synthetic-id", observation: { date: "2026-12-01", timezone: "UTC", kind: "cramps", severity: 0, period_id: null }, revision: 2 });
  };
  const input = { date: "2026-12-01", timezone: "UTC", kind: "cramps", severity: 0 };
  await createObservation("symptoms", input, "csrf", "synthetic-key-12345");
  const item = { id: "synthetic-id", observation: input, revision: 1 };
  await correctObservation("symptoms", item, input, "csrf", "synthetic-key-67890");
  await deleteObservation("symptoms", item, "csrf", "synthetic-key-98765");
  assert.equal(calls.length, 3);
  assert.deepEqual(JSON.parse(calls[0].options.body), input);
  assert.equal(calls[0].options.headers.get("Idempotency-Key"), "synthetic-key-12345");
  assert.equal(calls[0].options.headers.get("X-CSRF-Token"), "csrf");
  assert.equal(JSON.parse(calls[1].options.body).expected_revision, 1);
  assert.equal(calls[2].options.headers.get("If-Match"), '"1"');
  assert.equal(calls[2].options.method, "DELETE");
  assert.ok(calls.every(call => call.options.credentials === "same-origin" && call.options.cache === "no-store"));
});

test("observation replay-unavailable errors do not reflect server details", async () => {
  globalThis.fetch = async () => Response.json({ error: { message: "private health data" } }, { status: 410 });
  await assert.rejects(createObservation("symptoms", { date: "2026-12-01", timezone: "UTC", kind: "cramps" }, "csrf", "synthetic-key-12345"), error => {
    assert.equal(error.status, 410);
    assert.equal(error.message.includes("private health data"), false);
    return true;
  });
});

test("session and history requests forward cancellation signals", async () => {
  const controller = new AbortController();
  const signals = [];
  globalThis.fetch = async (path, options) => {
    signals.push(options.signal);
    return Response.json(path.includes("/cycles") ? { items: [], next_cursor: null } : { user: { id: "synthetic", email: "synthetic@example.test" }, expires_at: "2030-01-01T00:00:00Z", csrf_token: "synthetic-csrf" });
  };
  await currentSession(controller.signal);
  await requestApi("/api/v1/cycles?limit=8", { signal: controller.signal });
  assert.deepEqual(signals, [controller.signal, controller.signal]);
});

test("API errors do not reflect server details", async () => {
  globalThis.fetch = async () => Response.json({ error: { message: "sensitive synthetic value" } }, { status: 503 });
  await assert.rejects(currentSession(), error => error instanceof ApiError && error.status === 503 && !error.message.includes("synthetic value"));
});
