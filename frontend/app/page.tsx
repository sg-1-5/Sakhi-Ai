import Link from "next/link";

export default function Home() {
  return (
    <main className="landing-shell">
      <nav className="landing-nav" aria-label="Main navigation">
        <span className="brand-mark" aria-hidden="true">✦</span>
        <span className="brand-name">Sakhi<span> AI</span></span>
        <Link className="nav-signin" href="/login">Sign in <span aria-hidden="true">↗</span></Link>
      </nav>
      <div className="landing-content">
        <div className="hero-copy">
          <p className="eyebrow">A quiet space for your own records</p>
          <h1>Your cycle, <em>your way.</em></h1>
          <p className="hero-description">Keep your period dates together in a private, simple space. See what you recorded, make corrections, and stay in control.</p>
          <div className="hero-actions">
            <Link className="button button-primary" href="/register">Create an account <span aria-hidden="true">→</span></Link>
            <Link className="button button-outline" href="/login">I already have an account</Link>
          </div>
          <p className="hero-footnote">For adults · Your observations stay yours · No predictions or medical advice</p>
        </div>
        <div className="hero-art" aria-hidden="true">
          <div className="art-orbit art-orbit-one" /><div className="art-orbit art-orbit-two" />
          <div className="art-sun">✳</div>
          <div className="art-card"><span className="art-card-label">A gentle place to begin</span><span className="art-card-title">Your history,<br />at a glance.</span><span className="art-card-line" /><span className="art-card-line short" /><span className="art-card-dots">● ● ● ● ●</span></div>
          <div className="art-flower">✿</div>
        </div>
      </div>
      <footer className="landing-footer">Sakhi AI <span>·</span> Educational research prototype</footer>
    </main>
  );
}
