import assert from "node:assert/strict";
import test from "node:test";
import { buildReminderPreview, initialPreference, updatePreview, validatePreference } from "../lib/demo-notifications.ts";
import { delayedPreviewReply, previewReply } from "../lib/demo-chat.ts";

test("reminders default off and synthetic previews require explicit opt-in", () => {
  const initial = initialPreference();
  assert.equal(initial.optedIn, false);
  assert.deepEqual(buildReminderPreview(initial), []);
  const selected = { ...initial, optedIn: true, kinds: { period: true, observation: false, follow_up: true } };
  const items = buildReminderPreview(selected);
  assert.deepEqual(items.map(item => item.id), ["period", "follow_up"]);
  assert.equal(JSON.stringify(items).includes("account"), false);
  assert.equal(JSON.stringify(items).includes("delivery"), false);
  assert.deepEqual(buildReminderPreview({ ...selected, optedIn: false }), []);
});

test("timezone and quiet hours are validated before building previews", () => {
  const initial = initialPreference();
  assert.equal(validatePreference({ ...initial, timezone: "Asia/Kolkata" }), null);
  assert.match(validatePreference({ ...initial, timezone: "Not/A_Zone" }), /IANA/);
  assert.match(validatePreference({ ...initial, quietStart: "25:00" }), /quiet-hour/);
  assert.match(validatePreference({ ...initial, quietStart: "08:00" }), /quiet-hour/);
  assert.deepEqual(buildReminderPreview({ ...initial, optedIn: true, kinds: { period: true, observation: false, follow_up: false }, timezone: "Not/A_Zone" }), []);
});

test("read and cancel affect only the selected local preview", () => {
  const chosen = { ...initialPreference(), optedIn: true, kinds: { period: true, observation: true, follow_up: false } };
  const original = buildReminderPreview(chosen);
  const read = updatePreview(original, "period", "read");
  const cancelled = updatePreview(read, "period", "cancel");
  assert.equal(original[0].read, false);
  assert.equal(cancelled[0].cancelled, true);
  assert.equal(cancelled[1].cancelled, false);
});

test("chat replies abstain in all three languages and fabricate no sources", () => {
  for (const language of ["en", "hi", "hinglish"]) {
    const reply = previewReply(language);
    assert.ok(reply.text.length > 20);
    assert.deepEqual(reply.citations, []);
  }
});

test("cancelled chat preview cannot deliver a late reply", async () => {
  const controller = new AbortController();
  const pending = delayedPreviewReply("en", controller.signal);
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
  await assert.rejects(delayedPreviewReply("en", controller.signal), { name: "AbortError" });
});
