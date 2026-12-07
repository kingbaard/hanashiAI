"use client";

import Link from "next/link";
import { useEffect, useId, useState } from "react";
import { api, errorMessage, type Session } from "@/lib/api/client";
import { REGISTER_LABELS, STATUS_LABELS, STYLE_LABELS, formatDateTime } from "@/lib/labels";
import { useScenarios } from "./useScenarios";

export function SessionList() {
  const id = useId();
  const { scenarios } = useScenarios();
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.GET("/api/v1/sessions").then(({ data, error }) => {
      if (cancelled) return;
      if (data) setSessions(data.items);
      else setError(errorMessage(error, "Could not load sessions."));
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const title = (scenarioId: string) =>
    scenarios?.find((s) => s.id === scenarioId)?.title ?? scenarioId;

  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>Your sessions</h2>
      {error && <p role="alert">{error}</p>}
      {!sessions && !error && <p>Loading…</p>}
      {sessions?.length === 0 && <p className="muted">No sessions yet.</p>}
      {sessions && sessions.length > 0 && (
        <ul className="session-list">
          {sessions.map((s) => (
            <li key={s.id}>
              <Link href={`/sessions/${s.id}`}>
                <span className="session-title">{s.title?.text ?? title(s.scenario)}</span>
                <span className="muted">
                  {s.title && `${title(s.scenario)} · `}
                  {s.speaking_style !== "standard" && `${STYLE_LABELS[s.speaking_style]} · `}
                  {REGISTER_LABELS[s.register]} · {formatDateTime(s.created_at)} · {s.turn_count}{" "}
                  turns
                </span>
              </Link>
              <span className={`badge badge-${s.status}`}>{STATUS_LABELS[s.status]}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
