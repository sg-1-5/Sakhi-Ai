import type { Period } from "./api";

const DAY_MS = 86_400_000;

export function dateOrdinal(value: string): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(0);
  date.setUTCHours(0, 0, 0, 0);
  date.setUTCFullYear(year, month - 1, day);
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null;
  return Math.floor(date.getTime() / DAY_MS);
}

export function dateFromOrdinal(ordinal: number): string {
  const date = new Date(ordinal * DAY_MS);
  const year = String(date.getUTCFullYear()).padStart(4, "0");
  return `${year}-${String(date.getUTCMonth() + 1).padStart(2, "0")}-${String(date.getUTCDate()).padStart(2, "0")}`;
}

export function todayLocal(now = new Date()): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

export function moveMonth(year: number, month: number, offset: number): { year: number; month: number } {
  const absolute = year * 12 + month - 1 + offset;
  return { year: Math.floor(absolute / 12), month: ((absolute % 12) + 12) % 12 + 1 };
}

export type CalendarDay = {
  date: string;
  day: number;
  recorded: boolean;
  starts: boolean;
  ongoingStart: boolean;
};

export function calendarDays(year: number, month: number, records: Period[]): (CalendarDay | null)[] {
  const first = dateOrdinal(`${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-01`);
  const next = moveMonth(year, month, 1);
  const end = dateOrdinal(`${String(next.year).padStart(4, "0")}-${String(next.month).padStart(2, "0")}-01`);
  if (first === null || end === null) return [];
  const leading = (new Date(first * DAY_MS).getUTCDay() + 6) % 7;
  const days: (CalendarDay | null)[] = Array.from({ length: leading }, () => null);
  for (let ordinal = first; ordinal < end; ordinal++) {
    const date = dateFromOrdinal(ordinal);
    const starts = records.some(record => record.start_date === date);
    const ongoingStart = records.some(record => record.start_date === date && record.end_date === null);
    const recorded = records.some(record => {
      const start = dateOrdinal(record.start_date);
      const finish = record.end_date === null ? null : dateOrdinal(record.end_date);
      return start !== null && finish !== null && finish >= start && start <= ordinal && ordinal <= finish;
    });
    days.push({ date, day: ordinal - first + 1, starts, ongoingStart, recorded });
  }
  return days;
}

export type Measurement = { start: string; days: number };
export type HistoryPage = { items: Period[]; next_cursor: string | null };
export type LoadedHistory = { records: Period[]; more: boolean; repeated: boolean; pagesRead: number };

export async function loadBoundedHistory(
  fetchPage: (cursor?: string) => Promise<HistoryPage>,
  maxPages = 3,
  signal?: AbortSignal,
): Promise<LoadedHistory> {
  if (!Number.isInteger(maxPages) || maxPages < 1 || maxPages > 3) throw new Error("Invalid history page bound");
  const collected: Period[] = [];
  let cursor: string | undefined;
  let pagesRead = 0;
  for (let page = 0; page < maxPages; page++) {
    signal?.throwIfAborted();
    const result = await fetchPage(cursor);
    signal?.throwIfAborted();
    pagesRead++;
    collected.push(...result.items);
    cursor = result.next_cursor ?? undefined;
    if (!cursor) break;
  }
  const seen = new Set<string>();
  const records = collected.filter(record => {
    if (seen.has(record.id)) return false;
    seen.add(record.id);
    return true;
  });
  return { records, more: Boolean(cursor), repeated: records.length !== collected.length, pagesRead };
}

export type Summary = {
  intervals: Measurement[];
  durations: Measurement[];
  averageInterval: number | null;
  averageDuration: number | null;
  intervalRange: [number, number] | null;
  durationRange: [number, number] | null;
  invalidCount: number;
};

function mean(measurements: Measurement[]): number | null {
  return measurements.length ? measurements.reduce((sum, item) => sum + item.days, 0) / measurements.length : null;
}

function range(measurements: Measurement[]): [number, number] | null {
  return measurements.length ? [Math.min(...measurements.map(item => item.days)), Math.max(...measurements.map(item => item.days))] : null;
}

export function summarizeRecords(records: Period[]): Summary {
  const unique = [...new Map(records.map(record => [record.id, record])).values()];
  const valid = unique.filter(record => {
    const start = dateOrdinal(record.start_date);
    const end = record.end_date === null ? null : dateOrdinal(record.end_date);
    return start !== null && (record.end_date === null || (end !== null && end >= start));
  }).sort((a, b) => a.start_date.localeCompare(b.start_date) || a.id.localeCompare(b.id));
  const intervals: Measurement[] = [];
  for (let index = 1; index < valid.length; index++) {
    intervals.push({ start: valid[index].start_date, days: dateOrdinal(valid[index].start_date)! - dateOrdinal(valid[index - 1].start_date)! });
  }
  const durations = valid.flatMap(record => record.end_date === null ? [] : [
    { start: record.start_date, days: dateOrdinal(record.end_date)! - dateOrdinal(record.start_date)! + 1 },
  ]);
  return {
    intervals, durations,
    averageInterval: mean(intervals), averageDuration: mean(durations),
    intervalRange: range(intervals), durationRange: range(durations),
    invalidCount: unique.length - valid.length,
  };
}
