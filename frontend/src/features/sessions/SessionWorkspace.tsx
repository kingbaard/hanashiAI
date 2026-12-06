"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, errorMessage, type Session } from "@/lib/api/client";
import { REGISTER_LABELS, SKILL_LABELS, STATUS_LABELS, formatDateTime } from "@/lib/labels";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { useScenarios } from "./useScenarios";

type Action = "pause" | "resume" | "end";

const ACTION_PATHS = {
  pause: "/api/v1/sessions/{session_id}/pause",
  resume: "/api/v1/sessions/{session_id}/resume",
  end: "/api/v1/sessions/{session_id}/end",
} as const;

export function SessionWorkspace({ sessionId }: { sessionId: string }) {
  const { scenarios } = useScenarios();
  const [session, setSession] = useState<Session | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [announcement, setAnnouncement] = useState("");
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/api/v1/sessions/{session_id}", { params: { path: { session_id: sessionId } } })
      .then(({ data, error, response }) => {
        if (cancelled) return;
        if (data) setSession(data);
        else
          setLoadError(
            response.status === 404 || response.status === 422
              ? "Session not found."
              : errorMessage(error, "Could not load the session."),
          );
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  async function run(action: Action) {
    if (action === "end" && !window.confirm("End this session? It cannot be resumed afterwards.")) {
      return;
    }
    setBusy(true);
    setActionError(null);
    const { data, error } = await api.POST(ACTION_PATHS[action], {
      params: { path: { session_id: sessionId } },
    });
    setBusy(false);
    if (data) {
      setSession(data);
      setAnnouncement(`Session ${STATUS_LABELS[data.status].toLowerCase()}.`);
      headingRef.current?.focus();
    } else {
      setActionError(errorMessage(error, `Could not ${action} the session.`));
    }
  }

  if (loadError) {
    return (
      <main id="main" className="workspace">
        <p role="alert">{loadError}</p>
        <Link href="/">Back to sessions</Link>
      </main>
    );
  }
  if (!session) {
    return (
      <main id="main" className="workspace">
        <p>Loading…</p>
      </main>
    );
  }

  const scenario = scenarios?.find((s) => s.id === session.scenario);

  return (
    <main id="main" className="workspace">
      <div className="session-header">
        <div>
          <h1 ref={headingRef} tabIndex={-1}>
            {scenario?.title ?? session.scenario}{" "}
            {scenario && <span lang="ja">{scenario.title_ja}</span>}
          </h1>
          <dl className="meta">
            <div>
              <dt>Status</dt>
              <dd>
                <span className={`badge badge-${session.status}`}>
                  {STATUS_LABELS[session.status]}
                </span>
              </dd>
            </div>
            <div>
              <dt>Register</dt>
              <dd>{REGISTER_LABELS[session.register]}</dd>
            </div>
            <div>
              <dt>Level</dt>
              <dd>{SKILL_LABELS[session.skill_level]}</dd>
            </div>
            <div>
              <dt>Started</dt>
              <dd>{formatDateTime(session.created_at)}</dd>
            </div>
            {session.ended_at && (
              <div>
                <dt>Ended</dt>
                <dd>{formatDateTime(session.ended_at)}</dd>
              </div>
            )}
          </dl>
        </div>
        <div className="actions" role="group" aria-label="Session controls">
          {session.status === "active" && (
            <button type="button" onClick={() => run("pause")} disabled={busy}>
              Pause
            </button>
          )}
          {session.status === "paused" && (
            <button type="button" className="primary" onClick={() => run("resume")} disabled={busy}>
              Resume
            </button>
          )}
          {session.status !== "ended" && (
            <button type="button" className="danger" onClick={() => run("end")} disabled={busy}>
              End session
            </button>
          )}
        </div>
      </div>
      {actionError && <p role="alert">{actionError}</p>}
      <p role="status" className="visually-hidden">
        {announcement}
      </p>

      <ConversationPanel sessionId={sessionId} sessionStatus={session.status} />

      <p>
        <Link href="/">← All sessions</Link>
      </p>
    </main>
  );
}
