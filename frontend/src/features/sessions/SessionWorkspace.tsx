"use client";

import Link from "next/link";
import { ArrowLeft, BookOpen, Ellipsis, MessageSquareText, Pause, Play } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Popover } from "@/components/ui/Popover";
import {
  api,
  errorMessage,
  type Session,
  type Transcript,
  type Turn,
  type TurnAnalysis,
} from "@/lib/api/client";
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
  type FeedbackTone,
  type WorkspaceLink,
} from "@/features/conversation/ConversationPanel";
import { starterFor } from "@/features/conversation/starters";
import { summarize } from "@/features/analysis/ReplyAnalysis";
import { DictionaryPanel } from "@/features/dictionary/DictionaryPanel";
import { AnalysisPanel, type PanelState, type Target } from "@/features/workspace/AnalysisPanel";
import { isCurrent, learnerReplies } from "@/features/workspace/aggregate";
import { titleExpected, useTitleRefresh } from "./useTitleRefresh";
import { useSessionAnalyses, useSessionSummary } from "@/features/workspace/useSessionInsights";
import { useScenarios } from "./useScenarios";
import { ObjectivesCard } from "@/features/scene/ObjectivesCard";
import { confirmDelete, deleteSession } from "./deleteSession";
import { VoiceStage } from "./VoiceStage";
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
  // While talking, the analysis is opened when wanted; an ended session is there to be reviewed.
  const ended = session?.status === "ended";
  const [panelOpen, setPanelOpen] = useState(false);
  const [dictionaryOpen, setDictionaryOpen] = useState(false);
  const dictionaryToggle = useRef<HTMLButtonElement>(null);
  const showPanel = ended || panelOpen;
  const panelToggle = useRef<HTMLButtonElement>(null);
  const replies = learnerReplies(turns);
  const selected =
    replies.find((r) => r.turn.id === chosen) ??
    (chosen === null ? replies.at(-1) : undefined) ??
    null;
  const analyses = useSessionAnalyses(sessionId, replies);
  const summary = useSessionSummary(sessionId, ended, replies);
  useTitleRefresh(sessionId, titleExpected(session, turns), setSession);
  const [scene, setScene] = useScene(sessionId, turns, session?.status === "active");
  // The wrap-up offer the learner answered with "Keep talking" (by the reply it followed).
  const [keptTalking, setKeptTalking] = useState<string | null>(null);
  const wrap = scene?.wrap_up;
  const wrapUpOpen =
    session?.status === "active" &&
    !!wrap &&
    turns?.at(-1)?.id === wrap.after_turn_id &&
    keptTalking !== wrap.after_turn_id;
  const [moving, setMoving] = useState(false);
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
    setPanelOpen(true);
    setDictionaryOpen(false);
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
    beginner: session?.skill_level === "beginner",
    group: session?.setup?.group ?? false,
    onScene: setScene,
    onEndSession: () => void run("end"),
    selectedTurnId: showPanel && panel.tab !== "conversation" ? (selected?.turn.id ?? null) : null,
    onOpenFeedback: (turnId) => open({ turnId }),
    feedbackLabel: (turn) => {
      const a = analyses.get(turn.id);
      if (!isCurrent(a, turn)) return "Feedback";
      if (a.state === "completed") return summarize(a);
      return a.state === "failed" ? "Feedback not available" : "Feedback: checking…";
    },
    feedbackTone: (turn) => {
      const a = analyses.get(turn.id);
      return isCurrent(a, turn) ? tone(a) : "waiting";
    },
    scenario: session?.scenario,
    // A general first line would not fit a scene of the learner's own.
    starter:
      session && !session.setup?.situation
        ? starterFor(session.scenario, session.register)
        : undefined,
    scene: (scene?.objectives || scene?.restaurant) && (
      <>
        {/* After the session the objectives are in Conversation Analysis. */}
        {!ended && <ObjectivesCard objectives={scene.objectives} />}
        <SceneCard scene={scene} open={!ended && !smallScreen()} />
      </>
    ),
    narrations: scene?.narrations,
    feeling: scene?.feeling?.feeling,
    partner: scene?.partner,
    companion: scene?.companion,
    setting: scene ? scene.setting : undefined,
    situation: session?.setup?.situation,
    move:
      scene?.move_offer && !wrapUpOpen
        ? { offer: scene.move_offer, onAnswer: (go) => void answerMove(go), busy: moving }
        : null,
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
        if (data) {
          setSession(data);
          if (data.status === "ended") setPanel((p) => ({ ...p, tab: "conversation" }));
        } else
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

  /** The learner's answer to the offer to go somewhere (ADR 023). */
  async function answerMove(go: boolean) {
    const offer = scene?.move_offer;
    if (!offer) return;
    setMoving(true);
    setActionError(null);
    const { data, error, response } = await api.POST("/api/v1/sessions/{session_id}/scene/move", {
      params: { path: { session_id: sessionId } },
      body: { after_turn_id: offer.after_turn_id, go },
    });
    setMoving(false);
    if (data) setScene(data);
    // The conversation has moved on: the offer is gone, which is no error for the learner.
    else if (response.status === 409) setScene((s) => s && { ...s, move_offer: null });
    else setActionError(errorMessage(error, "Could not save your answer."));
  }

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
      if (data.status === "ended") setPanel((p) => ({ ...p, tab: "conversation" }));
      setAnnouncement(`Session ${STATUS_LABELS[data.status].toLowerCase()}.`);
      headingRef.current?.focus();
    } else {
      setActionError(errorMessage(error, `Could not ${action} the session.`));
    }
  }

  /** FR-100: deletion removes the session everywhere at once; it cannot be undone. */
  async function remove() {
    if (!confirmDelete()) return;
    setBusy(true);
    setActionError(null);
    const failed = await deleteSession(sessionId);
    setBusy(false);
    if (failed) setActionError(failed);
    else setDeleted(true);
  }

  if (deleted) {
    return (
      <main id="main" className="plain-page">
        <h1 ref={deletedRef} tabIndex={-1}>
          Session deleted
        </h1>
        <p>
          The session is gone from your history. Its recordings and stored data are being removed.
        </p>
        <Link href="/">Back to home</Link>
      </main>
    );
  }
  if (loadError) {
    return (
      <main id="main" className="plain-page">
        <p role="alert">{loadError}</p>
        <Link href="/">Back to home</Link>
      </main>
    );
  }
  if (!session) {
    return (
      <main id="main" className="plain-page">
        <p>Loading…</p>
      </main>
    );
  }

  const scenario = scenarios?.find((s) => s.id === session.scenario);

  const place = scenario?.title ?? session.scenario;
  const about = [
    session.title && place,
    short(REGISTER_LABELS[session.register]),
    session.speaking_style !== "standard" && short(STYLE_LABELS[session.speaking_style]),
    SKILL_LABELS[session.skill_level],
  ].filter(Boolean);

  function closePanel() {
    setPanelOpen(false);
    panelToggle.current?.focus();
  }

  function closeDictionary() {
    setDictionaryOpen(false);
    dictionaryToggle.current?.focus();
  }

  const choosingVoice = session.choosing_voice;

  return (
    <main id="main" className={`session${ended ? " session-review" : ""}`}>
      <header className="session-bar">
        <Link href="/" className="button quiet" aria-label="Back to home" title="Back to home">
          <ArrowLeft aria-hidden="true" size={20} />
        </Link>
        <div className="session-name">
          <h1 ref={headingRef} tabIndex={-1}>
            {session.title ? (
              session.title.text
            ) : (
              <>
                {place} {scenario && <span lang="ja">{scenario.title_ja}</span>}
              </>
            )}
          </h1>
          <p className="muted">
            {session.status !== "active" && (
              <span className={`badge badge-${session.status}`}>
                {STATUS_LABELS[session.status]}
              </span>
            )}
            {about.join(" · ")}
          </p>
        </div>
        {!ended && !choosingVoice && (
          <button
            type="button"
            className="quiet panel-toggle"
            ref={panelToggle}
            aria-pressed={panelOpen}
            onClick={() => {
              setDictionaryOpen(false);
              setPanelOpen((v) => !v);
            }}
          >
            <MessageSquareText aria-hidden="true" size={18} />
            <span>Feedback</span>
          </button>
        )}
        {!ended && !choosingVoice && (
          <button
            type="button"
            className="quiet panel-toggle"
            ref={dictionaryToggle}
            aria-pressed={dictionaryOpen}
            onClick={() => {
              setPanelOpen(false);
              setDictionaryOpen((v) => !v);
            }}
          >
            <BookOpen aria-hidden="true" size={18} />
            <span>Dictionary</span>
          </button>
        )}
        <div className="session-controls" role="group" aria-label="Session controls">
          {session.status === "active" && !choosingVoice && (
            <button type="button" className="quiet" onClick={() => run("pause")} disabled={busy}>
              <Pause aria-hidden="true" size={18} />
              <span>Pause</span>
            </button>
          )}
          {session.status === "paused" && (
            <button type="button" className="primary" onClick={() => run("resume")} disabled={busy}>
              <Play aria-hidden="true" size={18} />
              <span>Resume</span>
            </button>
          )}
          {!ended && (
            <button type="button" onClick={() => run("end")} disabled={busy}>
              End session
            </button>
          )}
          <Popover
            label="More about this session"
            hideLabel
            icon={<Ellipsis aria-hidden="true" size={20} />}
          >
            <dl className="meta">
              <div>
                <dt>Politeness</dt>
                <dd>{REGISTER_LABELS[session.register]}</dd>
              </div>
              <div>
                <dt>Speaking style</dt>
                <dd>{STYLE_LABELS[session.speaking_style]}</dd>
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
              {session.title && (
                <div>
                  <dt>Name</dt>
                  <dd>
                    <span title={`Title written by ${session.title.model_id}`}>
                      AI-written title
                    </span>
                  </dd>
                </div>
              )}
            </dl>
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
          </Popover>
        </div>
      </header>
      {actionError && (
        <p role="alert" className="session-alert">
          {actionError}
        </p>
      )}
      <p role="status" className="visually-hidden">
        {announcement}
      </p>

      {choosingVoice ? (
        <VoiceStage
          session={session}
          partner={scene?.partner}
          furigana={furigana}
          onChosen={(chosen) => {
            setSession(chosen);
            headingRef.current?.focus();
          }}
        />
      ) : (
        <div
          className={`session-body${showPanel || (dictionaryOpen && !ended) ? " with-panel" : ""}`}
        >
          <ConversationPanel
            sessionId={sessionId}
            sessionStatus={session.status}
            workspace={link}
          />
          {showPanel && (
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
              onClose={ended ? undefined : closePanel}
            />
          )}
          {!ended && <DictionaryPanel open={dictionaryOpen} onClose={closeDictionary} />}
        </div>
      )}
    </main>
  );
}

/** Where the partner is a small header, the menu starts closed. */
function smallScreen(): boolean {
  return window.matchMedia?.("(max-width: 899px)").matches ?? false;
}

/** "Polite (です・ます)" → "Polite": the full label is under "More about this session". */
function short(label: string): string {
  return label.replace(/ \(.*\)$/, "");
}

function tone(analysis: TurnAnalysis): FeedbackTone {
  if (analysis.state !== "completed") return "waiting";
  const has = (d: string) => analysis.items.some((i) => i.disposition === d);
  return has("correction")
    ? "points"
    : has("suggestion") || has("uncertain")
      ? "suggestions"
      : "clear";
}
