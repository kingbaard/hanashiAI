"use client";

import Link from "next/link";
import { Trash2 } from "lucide-react";
import { useId, useRef, useState } from "react";
import type { Scenario, Session } from "@/lib/api/client";
import { REGISTER_LABELS, STATUS_LABELS, STYLE_LABELS, formatDateTime } from "@/lib/labels";
import { PlaceArt } from "@/components/ui/PlaceArt";
import { confirmDelete, deleteSession } from "./deleteSession";
import type { Sessions } from "./useSessions";

/** Past conversations, each with its delete button. ``limit`` shows only the newest. */
export function SessionList({
  list,
  scenarios,
  heading,
  limit,
}: {
  list: Sessions;
  scenarios: Scenario[] | null;
  heading: string;
  limit?: number;
}) {
  const id = useId();
  const { sessions, error, forget } = list;
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const headingRef = useRef<HTMLHeadingElement>(null);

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
    forget(s.id);
    setStatus("Session deleted.");
    headingRef.current?.focus(); // the button that had the focus is gone
  }

  const shown = sessions?.slice(0, limit);
  return (
    <section aria-labelledby={`${id}-h`}>
      <div className="section-head">
        <h2 id={`${id}-h`} ref={headingRef} tabIndex={-1}>
          {heading}
        </h2>
        {limit !== undefined && sessions && sessions.length > limit && (
          <Link href="/history">See all {sessions.length}</Link>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {deleteError && <p role="alert">{deleteError}</p>}
      <p role="status" className="visually-hidden">
        {status}
      </p>
      {!sessions && !error && <p className="muted">Loading…</p>}
      {sessions?.length === 0 && (
        <div className="empty">
          <p>
            <strong>No conversations yet.</strong> Your conversations and their feedback will be
            kept here.
          </p>
          <Link href="/practice" className="button">
            Start your first conversation
          </Link>
        </div>
      )}
      {shown && shown.length > 0 && (
        <ul className="session-list">
          {shown.map((s) => (
            <li key={s.id}>
              <Link href={`/sessions/${s.id}`}>
                <span className="session-thumb" data-scenario={s.scenario}>
                  <PlaceArt place={s.place} scenario={s.scenario} />
                </span>
                <span className="session-text">
                  <span className="session-title">{name(s)}</span>
                  <span className="muted">
                    {s.title && `${title(s.scenario)} · `}
                    {s.speaking_style !== "standard" && `${STYLE_LABELS[s.speaking_style]} · `}
                    {REGISTER_LABELS[s.register]} · {formatDateTime(s.created_at)} · {s.turn_count}{" "}
                    turns
                  </span>
                </span>
              </Link>
              <span className={`badge badge-${s.status}`}>{STATUS_LABELS[s.status]}</span>
              <button
                type="button"
                className="quiet icon-button"
                aria-label={`Delete ${name(s)}, ${formatDateTime(s.created_at)}`}
                title="Delete"
                disabled={deletingId !== null}
                onClick={() => void remove(s)}
              >
                <Trash2 aria-hidden="true" size={18} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
