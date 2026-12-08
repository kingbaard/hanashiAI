"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage, type Session, type Transcript, type Turn } from "@/lib/api/client";
import {
  REGISTER_LABELS,
  SKILL_LABELS,
  STATUS_LABELS,
  STYLE_LABELS,
  formatDateTime,
} from "@/lib/labels";
import {
  ConversationPanel,
  applyTranscript,
  useFuriganaPreference,
  type WorkspaceLink,
} from "@/features/conversation/ConversationPanel";
import { summarize } from "@/features/analysis/ReplyAnalysis";
import { AnalysisPanel, type PanelState, type Target } from "@/features/workspace/AnalysisPanel";
import { isCurrent, learnerReplies } from "@/features/workspace/aggregate";
import { titleExpected, useTitleRefresh } from "./useTitleRefresh";
import { useSessionAnalyses, useSessionSummary } from "@/features/workspace/useSessionInsights";
import { useScenarios } from "./useScenarios";
import { ObjectivesCard } from "@/features/scene/ObjectivesCard";
import { SceneCard } from "@/features/scene/SceneCard";
import { useScene } from "@/features/scene/useScene";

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

  // Shared by the conversation (left) and the analysis panel (right), M7.
  const [turns, setTurns] = useState<Turn[] | null>(null);
  const [furigana, setFurigana] = useFuriganaPreference();
  // The reply shown in the analysis panel; null follows the latest reply.
  const [chosen, setChosen] = useState<string | null>(null);
  const [panel, setPanel] = useState<PanelState>({
    tab: "reply",
    scope: "session",
    itemId: null,
    span: null,
    focusPending: false,
  });
  const replies = learnerReplies(turns);
  const selected =
    replies.find((r) => r.turn.id === chosen) ??
    (chosen === null ? replies.at(-1) : undefined) ??
    null;
  const analyses = useSessionAnalyses(sessionId, replies);
  const summary = useSessionSummary(sessionId, session?.status === "ended", replies);
  useTitleRefresh(sessionId, titleExpected(session, turns), setSession);
  const scene = useScene(sessionId, turns, session?.status === "active");
  // The wrap-up offer the learner answered with "Keep talking" (by the reply it followed).
  const [keptTalking, setKeptTalking] = useState<string | null>(null);
  const wrap = scene?.wrap_up;
  const wrapUpOpen =
    session?.status === "active" &&
    !!wrap &&
    turns?.at(-1)?.id === wrap.after_turn_id &&
    keptTalking !== wrap.after_turn_id;
  const [deleted, setDeleted] = useState(false);
  const deletedRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (deleted) deletedRef.current?.focus();
  }, [deleted]);

  const selectReply = useCallback((turnId: string) => {
    setChosen(turnId);
    setPanel((p) => ({ ...p, itemId: null, span: null }));
  }, []);
  const open = useCallback((target: Target) => {
    setChosen(target.turnId);
    setPanel((p) => ({
      ...p,
      tab: "reply",
      itemId: target.itemId ?? null,
      span: target.span ?? null,
      focusPending: true,
    }));
  }, []);
  const onTranscript = useCallback(
    (transcript: Transcript) => setTurns((t) => applyTranscript(t, transcript)),
    [],
  );
  const link: WorkspaceLink = {
    turns,
    setTurns,
    furigana,
    setFurigana,
    selectedTurnId: selected?.turn.id ?? null,
    onOpenFeedback: (turnId) => open({ turnId }),
    feedbackLabel: (turn) => {
      const a = analyses.get(turn.id);
      if (!isCurrent(a, turn)) return "Feedback";
      if (a.state === "completed") return summarize(a);
      return a.state === "failed" ? "Feedback not available" : "Feedback: checking…";
    },
    scene: (
      <>
        <ObjectivesCard objectives={scene?.objectives} />
        <SceneCard scene={scene} />
      </>
    ),
    wrapUp:
      wrapUpOpen && wrap
        ? {
            onEnd: () => void run("end", false),
            onKeepTalking: () => setKeptTalking(wrap.after_turn_id),
            busy,
          }
        : null,
  };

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

  /** ``ask``: confirm before ending (not after the learner chose "End session" in the
   * partner's wrap-up offer, which is already an explicit choice). */
  async function run(action: Action, ask = true) {
    if (
      action === "end" &&
      ask &&
      !window.confirm("End this session? It cannot be resumed afterwards.")
    ) {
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

  /** FR-100: deletion removes the session everywhere at once; it cannot be undone. */
  async function remove() {
    if (
      !window.confirm(
        "Delete this session? Its recordings, transcripts, replies and feedback will be removed. This cannot be undone.",
      )
    ) {
      return;
    }
    setBusy(true);
    setActionError(null);
    const { error, response } = await api.DELETE("/api/v1/sessions/{session_id}", {
      params: { path: { session_id: sessionId } },
    });
    setBusy(false);
    if (response.ok) setDeleted(true);
    else setActionError(errorMessage(error, "Could not delete the session."));
  }

  if (deleted) {
    return (
      <main id="main" className="workspace">
        <h1 ref={deletedRef} tabIndex={-1}>
          Session deleted
        </h1>
        <p>
          The session is gone from your history. Its recordings and stored data are being removed.
        </p>
        <Link href="/">Back to sessions</Link>
      </main>
    );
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
            {session.title ? (
              session.title.text
            ) : (
              <>
                {scenario?.title ?? session.scenario}{" "}
                {scenario && <span lang="ja">{scenario.title_ja}</span>}
              </>
            )}
          </h1>
          {session.title && (
            <p className="muted session-subtitle">
              {scenario?.title ?? session.scenario}{" "}
              {scenario && <span lang="ja">{scenario.title_ja}</span>}
              {" · "}
              <span title={`Title written by ${session.title.model_id}`}>AI-written title</span>
            </p>
          )}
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
              <dt>Speaking style</dt>
              <dd>{STYLE_LABELS[session.speaking_style]}</dd>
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
          <a
            className="button"
            href={`/api/v1/sessions/${sessionId}/export`}
            download
            title="Turns, every transcript version, AI replies and feedback with their sources (no audio)"
          >
            Export JSON
          </a>
          <button type="button" className="danger" onClick={remove} disabled={busy}>
            Delete session
          </button>
        </div>
      </div>
      {actionError && <p role="alert">{actionError}</p>}
      <p role="status" className="visually-hidden">
        {announcement}
      </p>

      <div className="session-grid">
        <ConversationPanel sessionId={sessionId} sessionStatus={session.status} workspace={link} />
        <AnalysisPanel
          session={session}
          turns={turns ?? []}
          replies={replies}
          selected={selected}
          analyses={analyses}
          summary={{ ...summary, objectives: scene?.objectives ?? null }}
          state={panel}
          furigana={furigana}
          onSelectReply={selectReply}
          onState={(change) => setPanel((p) => ({ ...p, ...change }))}
          onOpen={open}
          onTranscript={onTranscript}
        />
      </div>

      <p>
        <Link href="/">← All sessions</Link>
      </p>
    </main>
  );
}
