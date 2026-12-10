"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { api, errorMessage, type Session } from "@/lib/api/client";
import { REGISTER_LABELS, STATUS_LABELS, STYLE_LABELS, formatDateTime } from "@/lib/labels";
import { confirmDelete, deleteSession } from "./deleteSession";
import { useScenarios } from "./useScenarios";

export function SessionList() {
  const id = useId();
  const { scenarios } = useScenarios();
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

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

  const name = (s: Session) => s.title?.text ?? title(s.scenario);

  async function remove(s: Session) {
    if (!confirmDelete(`${name(s)}, ${formatDateTime(s.created_at)}`)) return;
    setDeletingId(s.id);
    setDeleteError(null);
    setStatus("");
    const failed = await deleteSession(s.id);
    setDeletingId(null);
    if (failed) {
      setDeleteError(failed);
      return;
    }
    setSessions((list) => list?.filter((x) => x.id !== s.id) ?? null);
    setStatus("Session deleted.");
    heading.current?.focus(); // the button that had the focus is gone
  }

  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`} ref={heading} tabIndex={-1}>
        Your sessions
      </h2>
      {error && <p role="alert">{error}</p>}
      {deleteError && <p role="alert">{deleteError}</p>}
      <p role="status" className="visually-hidden">
        {status}
      </p>
      {!sessions && !error && <p>Loading…</p>}
      {sessions?.length === 0 && <p className="muted">No sessions yet.</p>}
      {sessions && sessions.length > 0 && (
        <ul className="session-list">
          {sessions.map((s) => (
            <li key={s.id}>
              <Link href={`/sessions/${s.id}`}>
                <span className="session-title">{name(s)}</span>
                <span className="muted">
                  {s.title && `${title(s.scenario)} · `}
                  {s.speaking_style !== "standard" && `${STYLE_LABELS[s.speaking_style]} · `}
                  {REGISTER_LABELS[s.register]} · {formatDateTime(s.created_at)} · {s.turn_count}{" "}
                  turns
                </span>
              </Link>
              <span className="session-actions">
                <span className={`badge badge-${s.status}`}>{STATUS_LABELS[s.status]}</span>
                <button
                  type="button"
                  className="danger small"
                  aria-label={`Delete ${name(s)}, ${formatDateTime(s.created_at)}`}
                  disabled={deletingId !== null}
                  onClick={() => void remove(s)}
                >
                  {deletingId === s.id ? "Deleting…" : "Delete"}
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
