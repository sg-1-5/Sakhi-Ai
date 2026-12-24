"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import { ApiError, cycleHistory, type Period } from "../../lib/api";
import { calendarDays, loadBoundedHistory, moveMonth, summarizeRecords, todayLocal, type Measurement } from "../../lib/calendar-analytics";

const PAGE_SIZE = 100;
const MAX_PAGES = 3;
const weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function Chart({ title, measurements }: { title: string; measurements: Measurement[] }) {
  if (!measurements.length) return <div className="analytics-empty"><h3>{title}</h3><p>Not enough recorded information yet.</p></div>;
  const maximum = Math.max(1, ...measurements.map(item => item.days));
  return <div className="analytics-chart"><h3>{title}</h3><ol aria-label={title}>
    {measurements.slice(-8).map((item, index) => <li key={`${item.start}-${index}`}>
      <span className="chart-date">{item.start}</span>
      <span className="chart-track" aria-hidden="true"><span style={{ width: `${Math.max(3, item.days / maximum * 100)}%` }} /></span>
      <strong>{item.days} {item.days === 1 ? "day" : "days"}</strong>
    </li>)}
  </ol><p className="chart-caption">Showing up to eight most recent measurements from loaded records.</p></div>;
}

export default function CalendarAnalytics({ refreshKey, onUnauthorized }: { refreshKey: number; onUnauthorized: () => void }) {
  const today = todayLocal();
  const [view, setView] = useState(() => ({ year: Number(today.slice(0, 4)), month: Number(today.slice(5, 7)) }));
  const [draft, setDraft] = useState({ from: "", through: "" });
  const [bounds, setBounds] = useState({ from: "", through: "" });
  const [records, setRecords] = useState<Period[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [more, setMore] = useState(false);
  const [repeated, setRepeated] = useState(false);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    async function load() {
      setLoading(true); setError(""); setRecords([]); setMore(false); setRepeated(false);
      try {
        const result = await loadBoundedHistory(cursor => cycleHistory(PAGE_SIZE, cursor, bounds.from, bounds.through, controller.signal), MAX_PAGES, controller.signal);
        if (active) {
          setRecords(result.records);
          setRepeated(result.repeated);
          setMore(result.more);
        }
      } catch (reason) {
        if (!active) return;
        if (reason instanceof ApiError && reason.status === 401) onUnauthorized();
        else setError(reason instanceof ApiError ? reason.message : "History could not be loaded. Please try again.");
      } finally { if (active) setLoading(false); }
    }
    void load();
    return () => { active = false; controller.abort(); };
  }, [bounds, refreshKey, onUnauthorized]);

  function applyFilter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (draft.from && draft.through && draft.from > draft.through) {
      setError("The first date must be on or before the last date.");
      return;
    }
    setBounds({ ...draft });
  }

  const days = useMemo(() => calendarDays(view.year, view.month, records), [view, records]);
  const summary = useMemo(() => summarizeRecords(records), [records]);
  const monthName = new Intl.DateTimeFormat("en", { month: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2024, view.month - 1, 1)));
  const partial = more || repeated;
  const average = (value: number | null) => value === null ? "Not enough records" : `${value.toFixed(1)} days`;

  return <section className="panel analytics-panel" id="calendar" aria-label="Calendar and recorded history statistics">
    <div className="analytics-heading"><div><p className="eyebrow">YOUR RECORDED DATES</p><h2>Calendar &amp; history</h2><p>See dates you recorded and simple measurements from the records loaded below.</p></div><span className="record-count">{loading ? "Loading" : `${records.length} loaded`}</span></div>
    <form className="filter-form analytics-filter" onSubmit={applyFilter} aria-label="Filter analytics by period start date">
      <div><label htmlFor="analytics-from">From start date</label><input id="analytics-from" type="date" value={draft.from} onChange={event => setDraft(previous => ({ ...previous, from: event.target.value }))} /></div>
      <div><label htmlFor="analytics-through">Through start date</label><input id="analytics-through" type="date" value={draft.through} onChange={event => setDraft(previous => ({ ...previous, through: event.target.value }))} /></div>
      <button className="button button-outline" disabled={loading}>Apply range</button>
    </form>
    {loading && <p role="status">Loading recorded history…</p>}
    {error && <p className="notice error" role="alert">{error}</p>}
    {!loading && !error && <>
      <p className="analytics-scope">{bounds.from || bounds.through ? `Start dates ${bounds.from || "earliest"} through ${bounds.through || "latest"}. ` : "All requested start dates. "}Loaded {records.length} records across at most {MAX_PAGES} pages of {PAGE_SIZE}. {more ? "More history exists beyond this limit; measurements are partial." : "No further page was returned."}</p>
      {(partial || summary.invalidCount > 0) && <p className="notice error" role="status">{repeated ? "A record repeated across pages. " : ""}{summary.invalidCount ? `${summary.invalidCount} invalid record(s) were excluded. ` : ""}The displayed measurements may be incomplete.</p>}
      <p className="history-note">Pages are not a frozen snapshot. Edits between requests can cause repeats or omissions, even when no further page is returned. Missing records never confirm that no period occurred.</p>
      <div className="analytics-grid">
        <div className="calendar-card"><div className="calendar-heading"><h3>{monthName} {view.year}</h3><div className="calendar-nav" aria-label="Calendar navigation"><button type="button" onClick={() => setView(moveMonth(view.year, view.month, -12))} aria-label="Previous year">«</button><button type="button" onClick={() => setView(moveMonth(view.year, view.month, -1))} aria-label="Previous month">‹</button><button type="button" onClick={() => setView(moveMonth(view.year, view.month, 1))} aria-label="Next month">›</button><button type="button" onClick={() => setView(moveMonth(view.year, view.month, 12))} aria-label="Next year">»</button></div></div>
          <div className="calendar-grid" role="group" aria-label={`${monthName} ${view.year} recorded dates`}>
            {weekdays.map(day => <span className="calendar-weekday" key={day} aria-hidden="true">{day}</span>)}
            {days.map((day, index) => day ? <span key={day.date} role="img" aria-label={`${day.day} ${monthName} ${view.year}${day.ongoingStart ? ", ongoing period start recorded" : day.starts ? ", period start recorded" : day.recorded ? ", within a completed period" : ", no record loaded"}`} className={`calendar-day${day.recorded ? " recorded" : ""}${day.starts ? " started" : ""}${day.ongoingStart ? " ongoing-start" : ""}${day.date === today ? " today" : ""}`}>{day.day}</span> : <span key={`blank-${index}`} className="calendar-day blank" aria-hidden="true" />)}
          </div><p className="calendar-legend"><span className="legend-recorded" /> Completed record dates <span className="legend-ongoing" /> Ongoing start only</p><p className="history-note">An ongoing record has no recorded end date; only its start is marked. Unmarked dates mean no observation was loaded.</p>
        </div>
        <div className="analytics-stats"><h3>Historical measurements</h3><div className="stat-pair"><div><span>Recorded start interval average</span><strong>{average(summary.averageInterval)}</strong><small>{summary.intervals.length} consecutive loaded start pairs</small></div><div><span>Completed period duration average</span><strong>{average(summary.averageDuration)}</strong><small>{summary.durations.length} completed loaded records</small></div></div>
          <p className="history-note">Start interval range: {summary.intervalRange ? `${summary.intervalRange[0]}–${summary.intervalRange[1]} days` : "unavailable"}. Completed duration range: {summary.durationRange ? `${summary.durationRange[0]}–${summary.durationRange[1]} days` : "unavailable"}. Start intervals are days between recorded starts; an unrecorded period may fall between them. Duration counts both recorded start and end dates. These are descriptive measurements, not predictions.</p>
          <Chart title="Days between recorded starts" measurements={summary.intervals} />
          <Chart title="Completed period durations" measurements={summary.durations} />
        </div>
      </div>
    </>}
  </section>;
}
