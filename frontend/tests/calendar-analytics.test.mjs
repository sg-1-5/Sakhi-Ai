import assert from "node:assert/strict";
import { test } from "node:test";
import {
  calendarDays, dateFromOrdinal, dateOrdinal, loadBoundedHistory, moveMonth, summarizeRecords, todayLocal,
} from "../lib/calendar-analytics.ts";

const record = (id, start_date, end_date = null) => ({ id, start_date, end_date, timezone: "UTC", source: "manual", revision: 1 });

test("strict local dates and leap-year boundaries", () => {
  assert.equal(dateOrdinal("2024-02-29") !== null, true);
  assert.equal(dateOrdinal("2023-02-29"), null);
  assert.equal(dateOrdinal("2024-02-30"), null);
  assert.equal(dateOrdinal("2024-2-9"), null);
  assert.equal(dateFromOrdinal(dateOrdinal("2024-02-29") + 1), "2024-03-01");
  assert.deepEqual(moveMonth(2024, 1, -1), { year: 2023, month: 12 });
  assert.deepEqual(moveMonth(2024, 12, 1), { year: 2025, month: 1 });
});

test("calendar shows completed cross-month dates and ongoing starts only", () => {
  const days = calendarDays(2024, 2, [record("a", "2024-01-30", "2024-02-02"), record("b", "2024-02-29")]);
  assert.equal(days.filter(Boolean).length, 29);
  assert.equal(days.find(day => day?.date === "2024-02-01").recorded, true);
  assert.equal(days.find(day => day?.date === "2024-02-02").recorded, true);
  assert.equal(days.find(day => day?.date === "2024-02-03").recorded, false);
  const leapDay = days.find(day => day?.date === "2024-02-29");
  assert.equal(leapDay.ongoingStart, true);
  assert.equal(leapDay.recorded, false);
  assert.equal(days.find(day => day?.date === "2024-02-28").recorded, false);
});

test("calendar date strings do not shift under a different local timezone", () => {
  const local = new Date(2024, 1, 29, 23, 30);
  assert.equal(todayLocal(local), "2024-02-29");
  assert.equal(calendarDays(2024, 2, [record("a", "2024-02-29")]).find(day => day?.ongoingStart).date, "2024-02-29");
  const east = { ...record("east", "2024-02-29"), timezone: "Pacific/Kiritimati" };
  const west = { ...record("west", "2024-02-29"), timezone: "America/Los_Angeles" };
  assert.equal(calendarDays(2024, 2, [east, west]).find(day => day?.ongoingStart).date, "2024-02-29");
});

test("historical averages use explicit start-pair and completed-record denominators", () => {
  const summary = summarizeRecords([
    record("c", "2024-03-01", null),
    record("a", "2024-01-01", "2024-01-05"),
    record("b", "2024-01-31", "2024-02-02"),
  ]);
  assert.deepEqual(summary.intervals.map(item => item.days), [30, 30]);
  assert.deepEqual(summary.durations.map(item => item.days), [5, 3]);
  assert.equal(summary.averageInterval, 30);
  assert.equal(summary.averageDuration, 4);
  assert.deepEqual(summary.intervalRange, [30, 30]);
  assert.deepEqual(summary.durationRange, [3, 5]);
});

test("empty, ongoing-only and invalid records do not create fabricated durations", () => {
  assert.equal(summarizeRecords([]).averageInterval, null);
  const summary = summarizeRecords([record("a", "2024-02-29"), record("b", "2024-03-29"), record("bad", "2024-02-30", "2024-03-01")]);
  assert.equal(summary.invalidCount, 1);
  assert.equal(summary.averageDuration, null);
  assert.equal(summary.intervals.length, 1);
  assert.equal(summary.intervals[0].days, 29);
});

test("duplicate page records do not inflate denominators", () => {
  const summary = summarizeRecords([record("a", "2024-01-01", "2024-01-03"), record("a", "2024-01-01", "2024-01-03"), record("b", "2024-02-01", "2024-02-03")]);
  assert.equal(summary.intervals.length, 1);
  assert.equal(summary.durations.length, 2);
});

test("bounded pagination reads all available pages and keeps cursor order", async () => {
  const cursors = [];
  const loaded = await loadBoundedHistory(async cursor => {
    cursors.push(cursor);
    return cursor ? { items: [record("b", "2024-01-01")], next_cursor: null } : { items: [record("a", "2024-02-01")], next_cursor: "next" };
  });
  assert.deepEqual(cursors, [undefined, "next"]);
  assert.equal(loaded.pagesRead, 2);
  assert.equal(loaded.records.length, 2);
  assert.equal(loaded.more, false);
});

test("bounded pagination flags incomplete pages and repeated records", async () => {
  const loaded = await loadBoundedHistory(async cursor => ({
    items: [record(cursor ? "a" : "b", "2024-02-01")], next_cursor: cursor ? "third" : "second",
  }), 2);
  assert.equal(loaded.pagesRead, 2);
  assert.equal(loaded.more, true);
  const repeated = await loadBoundedHistory(async cursor => ({ items: [record("a", "2024-02-01")], next_cursor: cursor ? null : "again" }));
  assert.equal(repeated.records.length, 1);
  assert.equal(repeated.repeated, true);
});

test("pagination fails closed on invalid bounds or a failed page", async () => {
  await assert.rejects(loadBoundedHistory(async () => ({ items: [], next_cursor: null }), 4));
  await assert.rejects(loadBoundedHistory(async cursor => {
    if (cursor) throw new Error("synthetic connection failure");
    return { items: [record("a", "2024-01-01")], next_cursor: "second" };
  }));
});

test("cancellation after a page prevents another account-bound cursor request", async () => {
  const controller = new AbortController();
  let calls = 0;
  await assert.rejects(loadBoundedHistory(async () => {
    calls++;
    controller.abort();
    return { items: [record("a", "2024-01-01")], next_cursor: "old-account-cursor" };
  }, 3, controller.signal));
  assert.equal(calls, 1);
});
