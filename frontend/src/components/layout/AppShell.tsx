import Link from "next/link";
import type { ReactNode } from "react";
import { Wordmark } from "@/components/ui/Wordmark";
import { SideNav } from "./SideNav";

/** Every page except a live session, which gives its whole window to the conversation. */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <header className="shell-rail">
        <Link href="/" className="brand" aria-label="hanashiAI">
          <Wordmark />
        </Link>
        <SideNav />
        <div className="rail-foot">
          <Link href="/sources">Sources and licences</Link>
          <span title="No sign-in: single demo user (ADR 002)">Demo mode · no sign-in</span>
        </div>
      </header>
      <main id="main" className="shell-main">
        {children}
      </main>
    </div>
  );
}
