"use client";

import { FormEvent, useEffect, useState } from "react";
import DemoLayout from "../demo-layout";
import {
  buildReminderPreview, initialPreference, updatePreview, validatePreference,
  type PreviewReminder, type ReminderKind, type ReminderPreference,
} from "../../lib/demo-notifications";

const kindLabels: Record<ReminderKind, string> = {
  period: "Period check-ins",
  observation: "Observation check-ins",
  follow_up: "Follow-up check-ins",
};

function NotificationCenter() {
  const [preference, setPreference] = useState<ReminderPreference>(initialPreference);
  const [items, setItems] = useState<PreviewReminder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const timer = window.setTimeout(() => setLoading(false), 200);
    return () => window.clearTimeout(timer);
  }, []);

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const invalid = validatePreference(preference);
    if (invalid) { setError(invalid); setNotice(""); return; }
    setItems(buildReminderPreview(preference));
    setError("");
    setNotice(preference.optedIn
      ? "Preview updated. No reminder has been scheduled or delivered."
      : "Preview cleared. Notifications remain off.");
  }

  function optOut() {
    setPreference(previous => ({ ...previous, optedIn: false }));
    setItems([]);
    setError("");
    setNotice("Preview cleared. Notifications remain off.");
  }

  return <div className="demo-stack">
    <p className="demo-banner" role="status"><strong>Demo only.</strong> Preferences and reminders exist in this page&apos;s memory. Nothing is sent, saved or scheduled.</p>
    <div className="demo-two-column">
      <section className="panel" aria-labelledby="reminder-settings"><p className="eyebrow">YOUR CHOICE</p><h2 id="reminder-settings">Reminder preferences</h2>
        <form onSubmit={save}>
          <label className="demo-check"><input type="checkbox" checked={preference.optedIn} onChange={event => {
            if (!event.target.checked) optOut();
            else setPreference(previous => ({ ...previous, optedIn: true }));
          }} /> Enable preview preferences</label>
          <p className="field-help">Real notification delivery requires separate consent and approval.</p>
          {(Object.keys(kindLabels) as ReminderKind[]).map(kind => <label className="demo-check" key={kind}><input type="checkbox" checked={preference.kinds[kind]} disabled={!preference.optedIn} onChange={event => setPreference(previous => ({ ...previous, kinds: { ...previous.kinds, [kind]: event.target.checked } }))} /> {kindLabels[kind]}</label>)}
          <label htmlFor="preview-zone">IANA time zone</label><input id="preview-zone" value={preference.timezone} maxLength={64} onChange={event => setPreference(previous => ({ ...previous, timezone: event.target.value }))} />
          <div className="demo-time-grid"><div><label htmlFor="quiet-start">Quiet hours start</label><input id="quiet-start" type="time" value={preference.quietStart} onChange={event => setPreference(previous => ({ ...previous, quietStart: event.target.value }))} /></div><div><label htmlFor="quiet-end">Quiet hours end</label><input id="quiet-end" type="time" value={preference.quietEnd} onChange={event => setPreference(previous => ({ ...previous, quietEnd: event.target.value }))} /></div></div>
          <p className="field-help">Quiet hours are displayed as a preference preview. This page does not run a scheduler.</p>
          <div className="demo-actions"><button className="button button-primary" type="submit">Update preview</button><button className="button button-outline" type="button" onClick={optOut}>Turn off and clear</button></div>
        </form>
      </section>
      <section className="panel" aria-labelledby="reminder-center"><p className="eyebrow">SYNTHETIC CENTER</p><h2 id="reminder-center">Upcoming previews</h2>
        {loading && <p role="status">Loading preview…</p>}
        {error && <p role="alert" className="notice error">{error}</p>}
        {notice && <p role="status" className="notice success">{notice}</p>}
        {!loading && items.filter(item => !item.cancelled).length === 0 && <div className="empty-state"><span aria-hidden="true">✦</span><h3>Nothing here yet</h3><p>Choose preview options, or leave notifications off.</p></div>}
        {!loading && <ul className="demo-reminder-list">{items.filter(item => !item.cancelled).map(item => <li key={item.id}><div><strong>{item.title}</strong><p>{item.read ? "Read" : "Unread"} · Generic preview, without health details</p></div><div className="demo-actions">{!item.read && <button type="button" className="text-button" onClick={() => setItems(previous => updatePreview(previous, item.id, "read"))}>Mark read</button>}<button type="button" className="text-button" onClick={() => setItems(previous => updatePreview(previous, item.id, "cancel"))}>Cancel preview</button></div></li>)}</ul>}
      </section>
    </div>
  </div>;
}

export default function NotificationsPage() {
  return <DemoLayout section="notifications">{session => <NotificationCenter key={session.user.id} />}</DemoLayout>;
}
