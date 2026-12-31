"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError, type BleedingInput, type Observation, type ObservationKind,
  type ObservationPage, type Period, type Session, type SymptomInput,
  correctObservation, createObservation, deleteObservation, observationHistory,
} from "../../lib/api";

import { publicPrototype, sampleStarts } from "../../lib/prototype";

type RecordInput = SymptomInput | BleedingInput;
type RecordItem = Observation<RecordInput>;
type Draft = {
  date: string; timezone: string; periodId: string; symptomKind: SymptomInput["kind"];
  severity: string; flow: string; overflow: string; leakage: string;
  product: string; changes: string; windowStart: string; minutes: string; complete: string;
};
const pageSize = 8;
const demoMode = process.env.NEXT_PUBLIC_SAKHI_DEMO_MODE === "true";
const localZone = () => {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; }
  catch { return "UTC"; }
};
const blank = (): Draft => ({
  date: "", timezone: localZone(), periodId: "", symptomKind: "cramps", severity: "",
  flow: "", overflow: "", leakage: "", product: "", changes: "",
  windowStart: "", minutes: "", complete: "",
});
const safeMessage = (reason: unknown) => reason instanceof ApiError ? reason.message : "Please try again.";
const display = (value: string) => new Intl.DateTimeFormat("en", {
  day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
}).format(new Date(`${value}T12:00:00Z`));

function inputFromDraft(kind: ObservationKind, draft: Draft): RecordInput {
  const base = { date: draft.date, timezone: draft.timezone, ...(draft.periodId ? { period_id: draft.periodId } : {}) };
  if (kind === "symptoms") return {
    ...base, kind: draft.symptomKind,
    ...(draft.severity !== "" ? { severity: Number(draft.severity) } : {}),
  };
  return {
    ...base,
    ...(draft.flow ? { flow: draft.flow as BleedingInput["flow"] } : {}),
    ...(draft.overflow !== "" ? { overflow: draft.overflow === "true" } : {}),
    ...(draft.leakage !== "" ? { leakage_count: Number(draft.leakage) } : {}),
    ...(draft.product ? { product_type: draft.product as BleedingInput["product_type"] } : {}),
    ...(draft.changes !== "" ? { product_change_count: Number(draft.changes) } : {}),
    ...(draft.windowStart ? { window_start: draft.windowStart } : {}),
    ...(draft.minutes !== "" ? { observation_minutes: Number(draft.minutes) } : {}),
    ...(draft.complete !== "" ? { window_complete: draft.complete === "true" } : {}),
  };
}

function draftFromItem(item: RecordItem): Draft {
  const observation = item.observation;
  const symptom = observation as SymptomInput;
  const bleeding = observation as BleedingInput;
  return {
    date: observation.date, timezone: observation.timezone, periodId: observation.period_id ?? "",
    symptomKind: symptom.kind ?? "cramps", severity: symptom.severity?.toString() ?? "",
    flow: bleeding.flow ?? "", overflow: bleeding.overflow === undefined ? "" : String(bleeding.overflow),
    leakage: bleeding.leakage_count?.toString() ?? "", product: bleeding.product_type ?? "",
    changes: bleeding.product_change_count?.toString() ?? "", windowStart: bleeding.window_start ?? "",
    minutes: bleeding.observation_minutes?.toString() ?? "",
    complete: bleeding.window_complete === undefined ? "" : String(bleeding.window_complete),
  };
}

export default function Observations({ session, periods, onUnauthorized }: {
  session: Session; periods: Period[]; onUnauthorized: () => void;
}) {
  const [example, setExample] = useState("simple");
  const [kind, setKind] = useState<ObservationKind>("symptoms");
  const [draft, setDraft] = useState<Draft>(blank);
  const [editing, setEditing] = useState<RecordItem | null>(null);
  const [pages, setPages] = useState<Partial<Record<ObservationKind, ObservationPage<RecordInput>>>>({});
  const [cursors, setCursors] = useState<Record<ObservationKind, (string | undefined)[]>>({ symptoms: [undefined], bleeding: [undefined] });
  const [pageNumbers, setPageNumbers] = useState<Record<ObservationKind, number>>({ symptoms: 0, bleeding: 0 });
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const active = useRef(true);
  const request = useRef<AbortController | null>(null);
  const mutation = useRef<AbortController | null>(null);
  const keys = useRef(new Map<string, string>());

  const load = useCallback(async (target: ObservationKind, cursor?: string): Promise<boolean> => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true); setError("");
    try {
      const page = await observationHistory<RecordInput>(target, pageSize, cursor, controller.signal);
      if (!active.current || controller.signal.aborted) return false;
      setPages(current => ({ ...current, [target]: page }));
      return true;
    } catch (reason) {
      if (!active.current || controller.signal.aborted) return false;
      if (reason instanceof ApiError && reason.status === 401) onUnauthorized();
      else setError(safeMessage(reason));
      return false;
    } finally {
      if (request.current === controller) request.current = null;
      if (active.current && !controller.signal.aborted) setLoading(false);
    }
  }, [onUnauthorized]);

  useEffect(() => {
    active.current = true;
    const pendingKeys = keys.current;
    queueMicrotask(() => { if (active.current) void load("symptoms"); });
    return () => {
      active.current = false;
      request.current?.abort(); mutation.current?.abort();
      pendingKeys.clear();
    };
  }, [load]);

  function selectKind(next: ObservationKind) {
    if (next === kind) return;
    setKind(next); setEditing(null); setDraft(blank()); setError(""); setNotice("");
    if (!pages[next]) void load(next);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const sample: Draft = {
      ...blank(), date: draft.date, periodId: draft.periodId, timezone: "UTC",
      ...(kind === "symptoms" ? {
        symptomKind: example === "simple" ? "cramps" : "fatigue",
        severity: example === "simple" ? "3" : "0",
      } : example === "simple" ? { flow: "light" } : {
        flow: "moderate", overflow: "false", leakage: "0", product: "pad", changes: "1",
        windowStart: `${draft.date}T09:00:00Z`, minutes: "60", complete: "true",
      }),
    };
    const inputDraft = publicPrototype ? sample : draft;
    const needsWindow = kind === "bleeding" && (inputDraft.overflow !== "" || inputDraft.leakage !== "" || inputDraft.changes !== "");
    if (needsWindow && (!inputDraft.windowStart || !inputDraft.minutes || inputDraft.complete !== "true")) {
      setError("Counts and overflow need a complete observation window with a start time and duration.");
      return;
    }
    if (kind === "bleeding" && !inputDraft.flow && !needsWindow) {
      setError("Choose at least one bleeding observation."); return;
    }
    if (inputDraft.changes !== "" && (!inputDraft.product || inputDraft.product === "other")) {
      setError("Choose a named product type for replacement counts."); return;
    }
    const identity = editing ? `${kind}:${editing.id}:${editing.revision}` : `${kind}:create:${JSON.stringify(inputDraft)}`;
    const key = keys.current.get(identity) ?? crypto.randomUUID();
    keys.current.set(identity, key);
    const controller = new AbortController(); mutation.current = controller;
    setBusy(true); setError(""); setNotice("");
    try {
      const input = inputFromDraft(kind, inputDraft);
      if (editing) await correctObservation(kind, editing, input, session.csrf_token, key, controller.signal);
      else await createObservation(kind, input, session.csrf_token, key, controller.signal);
      if (!active.current || controller.signal.aborted) return;
      keys.current.delete(identity);
      setEditing(null); setDraft(blank());
      setNotice(editing ? "Observation corrected." : "Observation recorded.");
      setCursors(current => ({ ...current, [kind]: [undefined] }));
      setPageNumbers(current => ({ ...current, [kind]: 0 }));
      await load(kind);
    } catch (reason) {
      if (!active.current || controller.signal.aborted) return;
      if (reason instanceof ApiError && reason.status === 401) onUnauthorized();
      else setError(safeMessage(reason));
    } finally {
      if (mutation.current === controller) mutation.current = null;
      if (active.current && !controller.signal.aborted) setBusy(false);
    }
  }

  async function remove(item: RecordItem) {
    if (busy || !window.confirm("Delete this observation? This cannot be undone.")) return;
    const identity = `${kind}:delete:${item.id}:${item.revision}`;
    const key = keys.current.get(identity) ?? crypto.randomUUID();
    keys.current.set(identity, key);
    const controller = new AbortController(); mutation.current = controller;
    setBusy(true); setError(""); setNotice("");
    try {
      await deleteObservation(kind, item, session.csrf_token, key, controller.signal);
      if (!active.current || controller.signal.aborted) return;
      keys.current.delete(identity); setEditing(null); setDraft(blank());
      setNotice("Observation deleted.");
      setCursors(current => ({ ...current, [kind]: [undefined] }));
      setPageNumbers(current => ({ ...current, [kind]: 0 }));
      await load(kind);
    } catch (reason) {
      if (!active.current || controller.signal.aborted) return;
      if (reason instanceof ApiError && reason.status === 401) onUnauthorized();
      else setError(safeMessage(reason));
    } finally {
      if (mutation.current === controller) mutation.current = null;
      if (active.current && !controller.signal.aborted) setBusy(false);
    }
  }

  async function nextPage() {
    const cursor = pages[kind]?.next_cursor;
    if (!cursor) return;
    const next = pageNumbers[kind] + 1;
    if (await load(kind, cursor)) {
      setCursors(current => ({ ...current, [kind]: [...current[kind].slice(0, next), cursor] }));
      setPageNumbers(current => ({ ...current, [kind]: next }));
    }
  }
  async function previousPage() {
    const previous = pageNumbers[kind] - 1;
    if (previous < 0) return;
    if (await load(kind, cursors[kind][previous])) setPageNumbers(current => ({ ...current, [kind]: previous }));
  }

  const page = pages[kind];
  const setField = (field: keyof Draft, value: string) => setDraft(current => ({ ...current, [field]: value }));
  const windowRequired = kind === "bleeding" && (draft.overflow !== "" || draft.leakage !== "" || draft.changes !== "");

  return <section className="panel observations-panel" id="observations" aria-label="Symptom and bleeding observations">
    <div className="section-head"><div><p className="eyebrow">YOUR OBSERVATIONS</p><h2>Record what you notice</h2><p>Blank means unreported. Zero and no are explicit observations, only when you choose them.</p></div></div>
    <div className="observation-tabs" role="group" aria-label="Observation type">
      <button type="button" className={kind === "symptoms" ? "button button-primary" : "button button-outline"} aria-pressed={kind === "symptoms"} onClick={() => selectKind("symptoms")}>Symptoms</button>
      <button type="button" className={kind === "bleeding" ? "button button-primary" : "button button-outline"} aria-pressed={kind === "bleeding"} onClick={() => selectKind("bleeding")}>Bleeding and product use</button>
    </div>
    {notice && <p className="notice success" role="status">{notice}</p>}
    {error && <p className="notice error" role="alert">{error}</p>}
    <div className="observations-grid">
      {!demoMode && <form className="observation-form" onSubmit={save}>
        <h3>{editing ? "Correct observation" : "New observation"}</h3>
        <label htmlFor="observation-date">Observation date</label>{publicPrototype ? <select id="observation-date" required value={draft.date} onChange={event => setField("date", event.target.value)}><option value="">Select a fictional date</option>{sampleStarts.map(date => <option key={date}>{date}</option>)}</select> : <input id="observation-date" type="date" required value={draft.date} onChange={event => setField("date", event.target.value)} />}
        {!publicPrototype && <><label htmlFor="observation-zone">IANA time zone</label><input id="observation-zone" required maxLength={64} value={draft.timezone} onChange={event => setField("timezone", event.target.value)} /></>}
        <label htmlFor="observation-period">Related period (optional)</label><select id="observation-period" value={draft.periodId} onChange={event => setField("periodId", event.target.value)}><option value="">No period link</option>{draft.periodId && !periods.some(period => period.id === draft.periodId) && <option value={draft.periodId}>Previously linked period</option>}{periods.map(period => <option key={period.id} value={period.id}>{display(period.start_date)}{period.end_date ? ` to ${display(period.end_date)}` : " (ongoing)"}</option>)}</select>
        {publicPrototype ? <><label htmlFor="observation-example">Fictional example</label><select id="observation-example" value={example} onChange={event => setExample(event.target.value)}><option value="simple">{kind === "symptoms" ? "Cramps, severity 3" : "Light flow"}</option><option value="detailed">{kind === "symptoms" ? "Fatigue, severity 0" : "Moderate flow, one pad replacement"}</option></select></> : kind === "symptoms" ? <>
          <label htmlFor="symptom-kind">Symptom kind</label><select id="symptom-kind" value={draft.symptomKind} onChange={event => setField("symptomKind", event.target.value)}><option value="cramps">Cramps</option><option value="pain">Pain</option><option value="mood">Mood</option><option value="fatigue">Fatigue</option><option value="other">Other</option></select>
          <label htmlFor="symptom-severity">Subjective severity (optional)</label><select id="symptom-severity" value={draft.severity} onChange={event => setField("severity", event.target.value)}><option value="">Unreported</option>{Array.from({ length: 11 }, (_, value) => <option key={value} value={value}>{value}</option>)}</select><p className="field-help">0 means you explicitly reported none. This is your own rating, not a clinical score.</p>
        </> : <>
          <label htmlFor="bleeding-flow">Flow (optional)</label><select id="bleeding-flow" value={draft.flow} onChange={event => setField("flow", event.target.value)}><option value="">Unreported</option><option value="unknown">Explicitly unknown</option><option value="spotting">Spotting</option><option value="light">Light</option><option value="moderate">Moderate</option><option value="heavy">Heavy</option></select>
          <label htmlFor="bleeding-overflow">Overflow during window (optional)</label><select id="bleeding-overflow" value={draft.overflow} onChange={event => setField("overflow", event.target.value)}><option value="">Unreported</option><option value="false">No, explicitly none</option><option value="true">Yes, at least one</option></select>
          <label htmlFor="bleeding-leakage">Distinct leakage incidents (optional)</label><input id="bleeding-leakage" type="number" min="0" max="100" step="1" value={draft.leakage} onChange={event => setField("leakage", event.target.value)} placeholder="Unreported" />
          <label htmlFor="bleeding-product">Product type (optional)</label><select id="bleeding-product" value={draft.product} onChange={event => setField("product", event.target.value)}><option value="">Unreported</option><option value="pad">Pad</option><option value="tampon">Tampon</option><option value="cup">Cup</option><option value="disc">Disc</option><option value="other">Other / mixed</option></select>
          <label htmlFor="bleeding-changes">Actual replacements (optional)</label><input id="bleeding-changes" type="number" min="0" max="100" step="1" value={draft.changes} onChange={event => setField("changes", event.target.value)} placeholder="Unreported" /><p className="field-help">Count actual replacements of one named product. Do not count cup or disc emptying without replacement.</p>
          <label htmlFor="window-start">Window start with time-zone offset {windowRequired ? "(required)" : "(optional)"}</label><input id="window-start" type="text" inputMode="text" placeholder="2026-12-24T09:00:00+05:30" value={draft.windowStart} required={windowRequired} onChange={event => setField("windowStart", event.target.value)} /><p className="field-help">Use a local time and offset matching the IANA time zone above.</p>
          <label htmlFor="window-minutes">Elapsed minutes {windowRequired ? "(required)" : "(optional)"}</label><input id="window-minutes" type="number" min="1" max="1440" step="1" value={draft.minutes} required={windowRequired} onChange={event => setField("minutes", event.target.value)} />
          <label htmlFor="window-complete">Window complete {windowRequired ? "(required)" : "(optional)"}</label><select id="window-complete" value={draft.complete} required={windowRequired} onChange={event => setField("complete", event.target.value)}><option value="">Unreported</option><option value="false">No, partial coverage</option><option value="true">Yes, complete coverage</option></select>
        </>}
        <div className="edit-buttons"><button className="button button-primary" disabled={busy}>{busy ? "Saving…" : editing ? "Save correction" : "Save observation"}</button>{editing && <button type="button" className="button button-outline" onClick={() => { setEditing(null); setDraft(blank()); }}>Cancel</button>}</div>
      </form>}
      <div className="observation-history" aria-live="polite"><h3>{kind === "symptoms" ? "Symptom" : "Bleeding"} history</h3>
        {loading && <p role="status">Loading observations…</p>}
        {!loading && page?.items.length === 0 && <p className="empty-state">No observations recorded here yet. Missing observations do not mean nothing happened.</p>}
        {!loading && page && page.items.length > 0 && <ol className="period-list">{page.items.map(item => {
          const observation = item.observation;
          const symptom = observation as SymptomInput;
          const bleeding = observation as BleedingInput;
          return <li className="period-item" key={item.id}><div className="period-body"><div className="period-row"><h4>{display(observation.date)}</h4><span className="status-pill complete">Revision {item.revision}</span></div>
            {kind === "symptoms" ? <p>{symptom.kind} · Severity {symptom.severity === undefined ? "unreported" : symptom.severity}</p> : <p>Flow {bleeding.flow ?? "unreported"} · Overflow {bleeding.overflow === undefined ? "unreported" : bleeding.overflow ? "yes" : "no"} · Leakage {bleeding.leakage_count ?? "unreported"} · {bleeding.product_type ?? "Product unreported"} replacements {bleeding.product_change_count ?? "unreported"}{bleeding.window_start ? ` · Window ${bleeding.window_start}, ${bleeding.observation_minutes} minutes (${bleeding.window_complete ? "complete" : "partial"})` : ""}</p>}
            {!demoMode && <div className="period-actions"><button type="button" onClick={() => { setEditing(item); setDraft(draftFromItem(item)); setError(""); }}>Correct</button><button type="button" className="danger-link" onClick={() => void remove(item)}>Delete</button></div>}
          </div></li>;
        })}</ol>}
        <div className="pagination"><button type="button" className="button button-outline" disabled={loading || pageNumbers[kind] === 0} onClick={() => void previousPage()}>Previous</button><span>Observation page {pageNumbers[kind] + 1}</span><button type="button" className="button button-outline" disabled={loading || !page?.next_cursor} onClick={() => void nextPage()}>Next</button></div>
        <p className="history-note">History can change between pages. Linked periods are chosen explicitly. These records are not sent to AI.</p>
      </div>
    </div>
  </section>;
}
