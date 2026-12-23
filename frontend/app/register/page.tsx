"use client";

import { FormEvent, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { register } from "../../lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<{ fingerprint: string; key: string } | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    const fingerprint = `${email}\0${password}`;
    if (pending.current?.fingerprint !== fingerprint) pending.current = { fingerprint, key: crypto.randomUUID() };
    try {
      await register(email, password, pending.current.key);
      pending.current = null; setPassword(""); router.replace("/login?registered=1");
    } catch { setError("We could not create your account. Check your details or try again shortly."); }
    finally { setBusy(false); }
  }

  return <main className="auth-shell"><div className="auth-intro"><Link href="/" className="brand-link"><span className="brand-mark">✦</span> Sakhi AI</Link><p className="eyebrow">Begin with confidence</p><h1>A little space for you.</h1><p>Record your period history privately and update it whenever you need to.</p></div><section className="auth-card" aria-labelledby="register-title"><h2 id="register-title">Create an account</h2><form onSubmit={submit}><label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /><label htmlFor="password">Password</label><input id="password" type="password" autoComplete="new-password" required minLength={15} maxLength={128} value={password} onChange={e => setPassword(e.target.value)} /><p className="field-help">Use at least 15 characters. Your password is never shown after you submit it.</p>{error && <p className="notice error" role="alert">{error}</p>}<button className="button button-primary full" disabled={busy}>{busy ? "Creating account…" : "Create account"}</button></form><p className="auth-switch">Already registered? <Link href="/login">Sign in</Link></p></section></main>;
}
