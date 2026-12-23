"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { login } from "../../lib/api";

export default function LoginForm({ registered }: { registered: boolean }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      await login(email, password);
      setPassword("");
      router.replace("/dashboard");
    } catch {
      setError("Sign in failed. Check your details or try again shortly.");
    } finally { setBusy(false); }
  }

  return <main className="auth-shell"><div className="auth-intro"><Link href="/" className="brand-link"><span className="brand-mark">✦</span> Sakhi AI</Link><p className="eyebrow">Welcome back</p><h1>Your space is waiting.</h1><p>Sign in to see and manage the dates you have recorded.</p></div><section className="auth-card" aria-labelledby="login-title"><h2 id="login-title">Sign in</h2>{registered && <p className="notice success" role="status">Account created. You can sign in now.</p>}<form onSubmit={submit}><label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /><label htmlFor="password">Password</label><input id="password" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} />{error && <p className="notice error" role="alert">{error}</p>}<button className="button button-primary full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button></form><p className="auth-switch">New here? <Link href="/register">Create an account</Link></p></section></main>;
}
