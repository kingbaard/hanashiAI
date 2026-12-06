import Link from "next/link";

export function SiteHeader() {
  return (
    <header className="site-header">
      <Link href="/" className="brand">
        hanashiAI
      </Link>
      <nav aria-label="Site" className="site-nav">
        <Link href="/dictionary">Dictionary</Link>
        <Link href="/sources">Sources</Link>
        <span className="env-badge" title="No sign-in: single demo user (ADR 002)">
          Demo mode · no sign-in
        </span>
      </nav>
    </header>
  );
}
