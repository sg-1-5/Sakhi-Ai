"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { currentSession, logout, type Session } from "../lib/api";

type DemoSection = "notifications" | "chat";

export default function DemoLayout({ section, children }: {
  section: DemoSection;
  children: (session: Session) => ReactNode;
}) {
  const router = useRouter();
  const [session, setSession] = useState<Session | null>(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");
  const identity = useRef<string | null>(null);
  const generation = useRef(0);
  const verification = useRef(0);
  const requests = useRef(new Set<AbortController>());

  const clear = useCallback(() => {
    generation.current++;
    for (const request of requests.current) request.abort();
    requests.current.clear();
    identity.current = null;
    setSession(null);
    router.replace("/login");
  }, [router]);

  useEffect(() => {
    let mounted = true;
    const inFlight = requests.current;
    const verify = async () => {
      const request = new AbortController();
      const currentGeneration = generation.current;
      const currentVerification = ++verification.current;
      requests.current.add(request);
      try {
        const found = await currentSession(request.signal);
        if (!mounted || request.signal.aborted || currentGeneration !== generation.current || currentVerification !== verification.current) return;
        if (!Number.isFinite(Date.parse(found.expires_at)) || Date.parse(found.expires_at) <= Date.now()
          || (identity.current !== null && identity.current !== `${found.user.id}:${found.csrf_token}`)) {
          clear();
          return;
        }
        identity.current = `${found.user.id}:${found.csrf_token}`;
        setSession(found);
        setError("");
      } catch {
        if (mounted && !request.signal.aborted && currentGeneration === generation.current && currentVerification === verification.current) clear();
      } finally {
        requests.current.delete(request);
        if (mounted && currentGeneration === generation.current) setChecking(false);
      }
    };
    void verify();
    const onFocus = () => { void verify(); };
    const onVisible = () => { if (document.visibilityState === "visible") void verify(); };
    const interval = window.setInterval(() => { void verify(); }, 30_000);
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      mounted = false;
      window.clearInterval(interval);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisible);
      for (const request of inFlight) request.abort();
      inFlight.clear();
    };
  }, [clear]);

  useEffect(() => {
    if (!session) return;
    const check = () => { if (Date.now() >= Date.parse(session.expires_at)) clear(); };
    const remaining = Date.parse(session.expires_at) - Date.now();
    const timeout = window.setTimeout(check, Math.max(0, Math.min(remaining, 2_147_483_647)));
    const interval = window.setInterval(check, 1000);
    window.addEventListener("pageshow", check);
    return () => { window.clearTimeout(timeout); window.clearInterval(interval); window.removeEventListener("pageshow", check); };
  }, [session, clear]);

  const signOut = async () => {
    if (!session) return;
    const request = new AbortController();
    requests.current.add(request);
    try { await logout(session.csrf_token); }
    catch { setError("Sign-out could not be confirmed. Your local preview has been cleared."); }
    finally { requests.current.delete(request); clear(); }
  };

  if (checking || !session) return <main className="loading-screen" role="status">{error || "Checking your session…"}</main>;

  return <div className="dashboard-shell">
    <aside className="sidebar" aria-label="Dashboard navigation">
      <Link href="/dashboard" className="sidebar-brand"><span className="brand-mark">✦</span><span>Sakhi <strong>AI</strong></span></Link>
      <p className="sidebar-caption">YOUR SPACE</p>
      <nav className="side-links" aria-label="Sections">
        <Link href="/dashboard"><span aria-hidden="true">◫</span> Dashboard</Link>
        <Link href="/notifications" className={section === "notifications" ? "active" : ""} aria-current={section === "notifications" ? "page" : undefined}><span aria-hidden="true">◉</span> Reminders demo</Link>
        <Link href="/chat" className={section === "chat" ? "active" : ""} aria-current={section === "chat" ? "page" : undefined}><span aria-hidden="true">✦</span> Chat demo</Link>
      </nav>
      <div className="sidebar-bottom"><p>These previews use synthetic content only. No reminders are delivered and no AI service is contacted.</p><button type="button" className="text-button" onClick={() => void signOut()}>Sign out <span aria-hidden="true">↗</span></button></div>
    </aside>
    <main className="dashboard-main">
      <header className="dashboard-top"><div><span className="eyebrow">SYNTHETIC PREVIEW</span><h1>{section === "chat" ? "A space to ask." : "Gentle reminders."}</h1><p>{section === "chat" ? "Explore the conversation interface without sharing health records." : "Explore preferences without enabling real delivery."}</p></div><div className="account-chip" title="Signed-in account"><span className="account-avatar" aria-hidden="true">✿</span><span>{session.user.email}</span></div></header>
      {error && <p role="alert" className="notice error">{error}</p>}
      {children(session)}
    </main>
  </div>;
}
