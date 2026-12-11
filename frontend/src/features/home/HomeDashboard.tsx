"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { RobotAvatar } from "@/features/conversation/RobotAvatar";
import { ScenarioCard } from "@/features/scenarios/ScenarioCard";
import { SessionList } from "@/features/sessions/SessionList";
import { useScenarios } from "@/features/sessions/useScenarios";
import { useSessions, type Sessions } from "@/features/sessions/useSessions";
import type { Scenario } from "@/lib/api/client";
import { formatDateTime } from "@/lib/labels";

const RECENT = 4;

/** "What can I practice right now?" (design.md §7.1): continue, pick a scenario, look back. */
export function HomeDashboard() {
  const list = useSessions();
  const { scenarios, error } = useScenarios();
  return (
    <>
      <Feature list={list} scenarios={scenarios} />
      <section aria-labelledby="scenarios-h">
        <div className="section-head">
          <h2 id="scenarios-h">Start a conversation</h2>
        </div>
        {error && <p role="alert">{error}</p>}
        {!scenarios && !error && <p className="muted">Loading scenarios…</p>}
        {scenarios && (
          <ul className="scenario-grid">
            {scenarios.map((s) => (
              <li key={s.id}>
                <ScenarioCard scenario={s} />
              </li>
            ))}
          </ul>
        )}
      </section>
      <SessionList
        list={list}
        scenarios={scenarios}
        heading="Recent conversations"
        limit={RECENT}
      />
    </>
  );
}

/** The newest conversation that was started and not ended, or a first suggestion. */
function Feature({ list, scenarios }: { list: Sessions; scenarios: Scenario[] | null }) {
  const { sessions, error } = list;
  const open = sessions?.find((s) => s.status !== "ended" && s.turn_count > 0);
  const scenario = scenarios?.find((s) => s.id === open?.scenario);
  const waiting = !sessions && !error;
  return (
    <section
      className="feature"
      aria-label={open ? "Continue your conversation" : "Suggestion"}
      aria-busy={waiting}
      data-scenario={open?.scenario ?? "free_conversation"}
    >
      <div className="feature-text">
        {waiting ? (
          <p className="muted">Loading…</p>
        ) : open ? (
          <>
            <p className="eyebrow">Pick up where you left off</p>
            <p className="feature-title">{open.title?.text ?? scenario?.title ?? open.scenario}</p>
            <p className="muted">
              {open.title && scenario && `${scenario.title} · `}
              {open.turn_count} turns · started {formatDateTime(open.created_at)}
            </p>
            <div className="actions">
              <Link href={`/sessions/${open.id}`} className="button primary large">
                Continue talking
                <ArrowRight aria-hidden="true" size={18} />
              </Link>
            </div>
          </>
        ) : (
          <>
            <p className="eyebrow">A good place to start</p>
            <p className="feature-title">Just chat</p>
            <p className="muted">
              Talk about your day, a hobby or your plans. Speak when you are ready; your partner
              waits for you.
            </p>
            <div className="actions">
              <Link href="/practice?scenario=free_conversation" className="button primary large">
                Start talking
                <ArrowRight aria-hidden="true" size={18} />
              </Link>
            </div>
          </>
        )}
      </div>
      <RobotAvatar mood="idle" decorative />
    </section>
  );
}
