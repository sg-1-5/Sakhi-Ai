"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import CalendarAnalytics from "./calendar-analytics";
import Observations from "./observations";
import {
  ApiError, type CyclePage, type Period, type Session,
  correctPeriod, currentSession, cycleHistory, deletePeriod,
  endPeriod, logout, startPeriod,
} from "../../lib/api";

import { publicPrototype, sampleStarts, sampleEnds } from "../../lib/prototype";

function SampleDate({ id, value, change, dates, required }: { id: string; value: string; change: (value: string) => void; dates: string[]; required?: boolean }) {
  return <select id={id} value={value} required={required} onChange={event => change(event.target.value)}><option value="">{required ? "Select a fictional date" : "None"}</option>{dates.map(date => <option key={date}>{date}</option>)}</select>;
}

const PAGE_SIZE = 8;
const readableDate = (value: string) => new Intl.DateTimeFormat("en", {
  day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
}).format(new Date(`${value}T12:00:00Z`));
const message = (error: unknown) => error instanceof ApiError ? error.message : "Something went wrong. Please try again.";

const demoMode = process.env.NEXT_PUBLIC_SAKHI_DEMO_MODE === "true";

export default function Dashboard() {
  const router = useRouter();
  const [session, setSession] = useState<Session | null>(null);
  const [checking, setChecking] = useState(true);
  const [page, setPage] = useState<CyclePage | null>(null);
  const [loadingPage, setLoadingPage] = useState(false);
  const [pageNumber, setPageNumber] = useState(0);
  const [historyVersion, setHistoryVersion] = useState(0);
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined]);
  const [from, setFrom] = useState("");
  const [through, setThrough] = useState("");
  const [applied, setApplied] = useState({ from: "", through: "" });
  const [startDate, setStartDate] = useState("");
  const [timezone, setTimezone] = useState(() => {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; }
    catch { return "UTC"; }
  });
  const [editor, setEditor] = useState<{ period: Period; mode: "end" | "correct" } | null>(null);
  const [editStart, setEditStart] = useState("");
  const [editEnd, setEditEnd] = useState("");
  const [editTimezone, setEditTimezone] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const pendingKeys = useRef(new Map<string, string>());
  const authGeneration = useRef(0);
  const initialRequest = useRef<AbortController | null>(null);
  const historyRequest = useRef<AbortController | null>(null);

  const clearSession = useCallback(() => {
    authGeneration.current++;
    initialRequest.current?.abort();
    historyRequest.current?.abort();
    pendingKeys.current.clear();
    setSession(null); setPage(null); setEditor(null);
    setStartDate(""); setEditStart(""); setEditEnd(""); setEditTimezone("");
    setFrom(""); setThrough(""); setApplied({ from: "", through: "" });
    setCursors([undefined]); setPageNumber(0);
    setNotice(""); setError(""); setLoadingPage(false); setBusy(false);
    router.replace("/login");
  }, [router]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    const generation = authGeneration.current;
    initialRequest.current = controller;
    void currentSession(controller.signal).then(async found => {
      if (!active || controller.signal.aborted || generation !== authGeneration.current) return;
      if (!Number.isFinite(Date.parse(found.expires_at)) || Date.parse(found.expires_at) <= Date.now()) {
        clearSession();
        return;
      }
      setSession(found);
      try {
        const first = await cycleHistory(PAGE_SIZE, undefined, undefined, undefined, controller.signal);
        if (active && !controller.signal.aborted && generation === authGeneration.current) setPage(first);
      } catch (reason) {
        if (!active || controller.signal.aborted || generation !== authGeneration.current) return;
        if (reason instanceof ApiError && reason.status === 401) clearSession();
        else setError(message(reason));
      }
    }).catch(reason => {
      if (!active || controller.signal.aborted || generation !== authGeneration.current) return;
      if (reason instanceof ApiError && reason.status === 401) clearSession();
      else setError(message(reason));
    })
      .finally(() => {
        if (initialRequest.current === controller) initialRequest.current = null;
        if (active && generation === authGeneration.current) setChecking(false);
      });
    return () => { active = false; controller.abort(); };
  }, [clearSession]);

  useEffect(() => {
    if (!session) return;
    const expiresAt = Date.parse(session.expires_at);
    const checkExpiry = () => {
      if (!Number.isFinite(expiresAt) || Date.now() >= expiresAt) clearSession();
    };
    const remaining = Number.isFinite(expiresAt) ? expiresAt - Date.now() : 0;
    const timeout = window.setTimeout(checkExpiry, Math.max(0, Math.min(remaining, 2_147_483_647)));
    const interval = window.setInterval(checkExpiry, 1000);
    const onVisibility = () => { if (document.visibilityState === "visible") checkExpiry(); };
    window.addEventListener("focus", checkExpiry);
    window.addEventListener("pageshow", checkExpiry);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearTimeout(timeout); window.clearInterval(interval);
      window.removeEventListener("focus", checkExpiry);
      window.removeEventListener("pageshow", checkExpiry);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [session, clearSession]);

  async function loadPage(cursor?: string, bounds = applied): Promise<boolean> {
    historyRequest.current?.abort();
    const controller = new AbortController();
    const generation = authGeneration.current;
    historyRequest.current = controller;
    setLoadingPage(true); setError("");
    try {
      const loaded = await cycleHistory(PAGE_SIZE, cursor, bounds.from, bounds.through, controller.signal);
      if (controller.signal.aborted || generation !== authGeneration.current) return false;
      setPage(loaded);
      return true;
    }
    catch (reason) {
      if (controller.signal.aborted || generation !== authGeneration.current) return false;
      if (reason instanceof ApiError && reason.status === 401) { clearSession(); return false; }
      setError(message(reason));
      return false;
    } finally {
      if (historyRequest.current === controller) historyRequest.current = null;
      if (generation === authGeneration.current) setLoadingPage(false);
    }
  }

  async function refresh() {
    const generation = authGeneration.current;
    setCursors([undefined]); setPageNumber(0); setEditor(null);
    await loadPage(undefined);
    if (generation === authGeneration.current) setHistoryVersion(previous => previous + 1);
  }

  async function mutate(identity: string, action: (key: string) => Promise<unknown>, success: string): Promise<boolean> {
    if (!session) return false;
    const generation = authGeneration.current;
    setBusy(true); setError(""); setNotice("");
    const key = pendingKeys.current.get(identity) ?? crypto.randomUUID();
    pendingKeys.current.set(identity, key);
    try {
      await action(key);
      if (generation !== authGeneration.current) return false;
      pendingKeys.current.delete(identity);
      setNotice(success);
      await refresh();
      return generation === authGeneration.current;
    } catch (reason) {
      if (generation !== authGeneration.current) return false;
      if (reason instanceof ApiError && reason.status === 401) { clearSession(); return false; }
      setError(message(reason));
      return false;
    } finally { if (generation === authGeneration.current) setBusy(false); }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!session) return;
    const saved = await mutate(`start:${startDate}:${timezone}`, key => startPeriod(startDate, publicPrototype ? "UTC" : timezone, session.csrf_token, key), "Period start recorded.");
    if (saved) setStartDate("");
  }

  function edit(period: Period, mode: "end" | "correct") {
    setEditor({ period, mode });
    setEditStart(period.start_date);
    setEditEnd(period.end_date ?? "");
    setEditTimezone(period.timezone);
    setError("");
  }

  async function saveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!session || !editor) return;
    const { period, mode } = editor;
    if (mode === "end") {
      await mutate(`end:${period.id}:${editEnd}`, key => endPeriod(period.id, editEnd, session.csrf_token, key), "Period completed.");
    } else {
      await mutate(`correct:${period.id}:${period.revision}:${editStart}:${editEnd}:${editTimezone}`, key => correctPeriod(period, editStart, editEnd || null, publicPrototype ? "UTC" : editTimezone, session.csrf_token, key), "Record updated.");
    }
  }

  async function remove(period: Period) {
    if (!session || !window.confirm("Delete this period record? This cannot be undone.")) return;
    await mutate(`delete:${period.id}:${period.revision}`, key => deletePeriod(period, session.csrf_token, key), "Record deleted.");
  }

  async function signOut() {
    if (!session) return;
    const generation = authGeneration.current;
    setBusy(true); setError("");
    try { await logout(session.csrf_token); clearSession(); }
    catch (reason) { if (generation === authGeneration.current) setError(message(reason)); }
    finally { if (generation === authGeneration.current) setBusy(false); }
  }

  async function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (from && through && from > through) { setError("The start of the range must be on or before the end."); return; }
    const bounds = { from, through };
    if (await loadPage(undefined, bounds)) {
      setApplied(bounds); setCursors([undefined]); setPageNumber(0);
    }
  }

  async function nextPage() {
    if (!page?.next_cursor) return;
    const next = pageNumber + 1;
    const cursor = page.next_cursor;
    if (await loadPage(cursor)) {
      setCursors(previous => [...previous.slice(0, next), cursor]); setPageNumber(next);
    }
  }

  async function previousPage() {
    if (!pageNumber) return;
    const previous = pageNumber - 1;
    if (await loadPage(cursors[previous])) setPageNumber(previous);
  }

  if (checking) return <main className="loading-screen" role="status" aria-live="polite"><span className="brand-mark">✦</span><p>Opening your space…</p></main>;
  if (!session) return <main className="loading-screen"><span className="brand-mark">✦</span><p>{error || "Checking your session…"}</p>{error && <button className="button button-outline" onClick={() => window.location.reload()}>Try again</button>}</main>;

  return <div className="dashboard-shell">
    <aside className="sidebar" aria-label="Dashboard navigation">
      <Link href="/dashboard" className="sidebar-brand"><span className="brand-mark">✦</span><span>Sakhi <strong>AI</strong></span></Link>
      <p className="sidebar-caption">YOUR SPACE</p>
      <nav className="side-links" aria-label="Sections"><a className="active" href="#overview"><span aria-hidden="true">◫</span> Overview</a><a href="#history"><span aria-hidden="true">◷</span> Cycle history</a><a href="#calendar"><span aria-hidden="true">▦</span> Calendar &amp; stats</a><a href="#observations">Observations</a>{!demoMode && <Link href="/notifications"><span aria-hidden="true">◉</span> Reminders demo</Link>}<Link href="/chat"><span aria-hidden="true">✦</span> Chat demo</Link></nav>
      <div className="sidebar-bottom"><p>Your records are for your own reference. No medical conclusions are made here.</p><button type="button" className="text-button" onClick={signOut} disabled={busy}>Sign out <span aria-hidden="true">↗</span></button></div>
    </aside>
    <main className="dashboard-main" id="overview">
      <header className="dashboard-top"><div><span className="eyebrow">YOUR DASHBOARD</span><h1>Welcome to your space.</h1><p>Keep a simple record of your period dates, at your pace.</p></div><div className="account-chip" title="Signed-in account"><span className="account-avatar" aria-hidden="true">✿</span><span>{session.user.email}</span></div></header>
      {notice && <p className="notice success" role="status">{notice}</p>}
      {error && <p className="notice error" role="alert">{error}</p>}
      <section className="dashboard-grid" aria-label="Period records">
        {!demoMode && <div className="panel add-panel"><div className="panel-icon" aria-hidden="true">✳</div><p className="eyebrow">NEW OBSERVATION</p><h2>Record a period start</h2><p className="panel-description">Add the date your period began. You can complete or correct this record later.</p><form onSubmit={create}><label htmlFor="start-date">Start date</label>{publicPrototype ? <SampleDate id="start-date" value={startDate} change={setStartDate} dates={sampleStarts} required /> : <input id="start-date" type="date" required value={startDate} onChange={event => setStartDate(event.target.value)} />}{!publicPrototype && <><label htmlFor="start-timezone">Time zone</label><input id="start-timezone" required value={timezone} onChange={event => setTimezone(event.target.value)} maxLength={64} /></>}<button className="button button-primary full" disabled={busy}>{busy ? "Saving…" : "Save period start"}</button></form></div>}
        <div className="panel history-panel" id="history"><div className="section-head"><div><p className="eyebrow">YOUR RECORDS</p><h2>Cycle history</h2><p>Newest first. Ongoing records have no end date yet.</p></div><span className="record-count">{page?.items.length ?? 0} on this page</span></div>
          <form className="filter-form" onSubmit={filter} aria-label="Filter cycle history"><div><label htmlFor="from-date">From start date</label><input id="from-date" type="date" value={from} onChange={event => setFrom(event.target.value)} /></div><div><label htmlFor="through-date">Through start date</label><input id="through-date" type="date" value={through} onChange={event => setThrough(event.target.value)} /></div><button className="button button-outline" disabled={loadingPage}>Apply filters</button></form>
          {loadingPage && <p className="muted" role="status">Loading records…</p>}
          {!loadingPage && page?.items.length === 0 && <div className="empty-state"><span aria-hidden="true">✦</span><h3>No records here yet</h3><p>{applied.from || applied.through ? "Try a different date range." : "Record a period start to begin your history."}</p></div>}
          {!loadingPage && page && page.items.length > 0 && <ol className="period-list">{page.items.map(period => <li key={period.id} className="period-item"><div className="period-rail"><span /></div><div className="period-body"><div className="period-row"><div><h3>{readableDate(period.start_date)}</h3><p>{period.end_date ? `Ended ${readableDate(period.end_date)}` : "Ongoing · end date not recorded"}</p></div><span className={`status-pill ${period.end_date ? "complete" : "ongoing"}`}>{period.end_date ? "Completed" : "Ongoing"}</span></div>{!demoMode && <div className="period-actions">{!period.end_date && <button type="button" onClick={() => edit(period, "end")}>Add end date</button>}<button type="button" onClick={() => edit(period, "correct")}>Correct</button><button type="button" className="danger-link" onClick={() => void remove(period)}>Delete</button></div>}{editor?.period.id === period.id && <form className="edit-form" onSubmit={saveEdit}><h4>{editor.mode === "end" ? "Complete this period" : "Correct this record"}</h4>{editor.mode === "correct" && <><label htmlFor="edit-start">Start date</label>{publicPrototype ? <SampleDate id="edit-start" value={editStart} change={setEditStart} dates={sampleStarts} required /> : <input id="edit-start" type="date" required value={editStart} onChange={event => setEditStart(event.target.value)} />}</>}<label htmlFor="edit-end">End date {editor.mode === "correct" ? "(leave blank if ongoing)" : ""}</label>{publicPrototype ? <SampleDate id="edit-end" value={editEnd} change={setEditEnd} dates={sampleEnds} required={editor.mode === "end"} /> : <input id="edit-end" type="date" required={editor.mode === "end"} min={editor.mode === "end" ? period.start_date : undefined} value={editEnd} onChange={event => setEditEnd(event.target.value)} />}{editor.mode === "correct" && <>{!publicPrototype && <><label htmlFor="edit-timezone">Time zone</label><input id="edit-timezone" required value={editTimezone} maxLength={64} onChange={event => setEditTimezone(event.target.value)} /></>}</>}<div className="edit-buttons"><button className="button button-primary" disabled={busy}>{busy ? "Saving…" : "Save changes"}</button><button type="button" className="button button-outline" onClick={() => setEditor(null)}>Cancel</button></div></form>}</div></li>)}</ol>}
          <div className="pagination"><button className="button button-outline" type="button" onClick={previousPage} disabled={loadingPage || pageNumber === 0}>← Previous</button><span>Page {pageNumber + 1}</span><button className="button button-outline" type="button" onClick={nextPage} disabled={loadingPage || !page?.next_cursor}>Next →</button></div><p className="history-note">Your history can change between pages when records are edited or deleted.</p>
        </div>
      </section><CalendarAnalytics refreshKey={historyVersion} onUnauthorized={clearSession} /><Observations key={session.user.id} session={session} periods={page?.items ?? []} onUnauthorized={clearSession} /><footer className="dashboard-footer">Sakhi AI · A private record of what you choose to share · Educational prototype</footer>
    </main>
  </div>;
}
