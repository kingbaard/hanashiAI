"use client";

import {
  Fragment,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type Dispatch,
  type FormEvent,
  type KeyboardEvent,
  type SetStateAction,
  type ReactNode,
} from "react";
import { WrapUpBanner } from "@/features/scene/SceneCard";
import {
  api,
  errorMessage,
  type Narration,
  type SessionStatus,
  type Transcript,
  type Turn,
  type TurnEvents,
} from "@/lib/api/client";
import { AudioRecorder } from "@/features/voice/AudioRecorder";
import { HandsFreeControls } from "@/features/voice/HandsFreeControls";
import { useHandsFree } from "@/features/voice/useHandsFree";
import type { Recording } from "@/features/voice/useRecorder";
import { DUCKED_VOLUME, ReplyPlayer } from "./replyPlayer";
import { ReplyAnalysis } from "@/features/analysis/ReplyAnalysis";
import { AnnotatedJapaneseText } from "@/features/dictionary/AnnotatedJapaneseText";
import { RobotAvatar, type RobotMood } from "./RobotAvatar";
import { TranscriptEditor, transcriptLabel } from "./TranscriptEditor";
import { openTurnStream } from "./turnStream";

const MAX_CHARS = 500;
const MAX_SECONDS = 60;
const NETWORK_RETRIES = 3;
const AUTOPLAY_KEY = "hanashi.autoplay-replies";
const MODE_KEY = "hanashi.input-mode";
const THINKING_SOUND_KEY = "hanashi.thinking-sound";
const FURIGANA_KEY = "hanashi.furigana";
const AVATAR_KEY = "hanashi.avatar";
/** In hands-free, a soft sound plays if the reply has not started this long after the turn. */
const THINKING_CUE_MS = 1500;

type InputMode = "hands-free" | "push-to-talk";

type Ids = { clientTurnId: string; idempotencyKey: string };
type Draft = Ids & { text: string };
type PendingVoice = Ids & { recording: Recording };

function newIds(): Ids {
  return { clientTurnId: crypto.randomUUID(), idempotencyKey: crypto.randomUUID() };
}

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function extension(mimeType: string) {
  if (mimeType.startsWith("audio/wav")) return "wav";
  if (mimeType.startsWith("audio/ogg")) return "ogg";
  if (mimeType.startsWith("audio/mp4")) return "m4a";
  return "webm";
}

const TRANSCRIBING_TEXT = "Transcribing your speech…";
const THINKING_TEXT = "Thinking of a reply…";

function isPending(t: Turn) {
  return t.speaker === "learner" && (t.status === "queued" || t.status === "processing");
}

/** A reply whose speech is still being produced (and that the learner has not cut off). */
function isLiveReply(t: Turn, interrupted: Set<string>) {
  return (
    t.speaker === "assistant" &&
    t.audio?.status === "pending" &&
    !t.interruption &&
    !interrupted.has(t.id)
  );
}

/** Replaces the reply to `learnerId` (a discarded, regenerated reply has a new id). */
function withReply(turns: Turn[], learnerId: string, replyId: string | null) {
  return turns.filter(
    (t) => t.speaker !== "assistant" || t.in_reply_to_turn_id !== learnerId || t.id === replyId,
  );
}

/** Furigana on or off (FR-031): the profile's preference unless switched here (kept in the
 * browser). Shared by the conversation and the analysis tabs. */
export function useFuriganaPreference(): [boolean, (on: boolean) => void] {
  const [furigana, setFurigana] = useState(
    () => typeof window === "undefined" || window.localStorage.getItem(FURIGANA_KEY) !== "0",
  );
  useEffect(() => {
    if (window.localStorage.getItem(FURIGANA_KEY) !== null) return;
    let cancelled = false;
    api
      .GET("/api/v1/me")
      .then(({ data }) => {
        if (!cancelled && data) setFurigana(data.preferences.display.furigana ?? true);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);
  const set = useCallback((on: boolean) => {
    setFurigana(on);
    window.localStorage.setItem(FURIGANA_KEY, on ? "1" : "0");
  }, []);
  return [furigana, set];
}

/** The displayed turn after a transcript edit, confirmation or revert (M4). */
export function applyTranscript(turns: Turn[] | null, transcript: Transcript): Turn[] {
  const current = transcript.revisions.find(
    (r) => r.revision_no === transcript.current_revision_no,
  );
  return (turns ?? []).map((t) =>
    t.id === transcript.turn_id && current
      ? {
          ...t,
          text: current.text,
          revision_no: current.revision_no,
          confirmed: transcript.confirmed,
          original_text: transcript.original_text,
        }
      : t,
  );
}

/** Connects the conversation to the analysis workspace (M7). */
export type WorkspaceLink = {
  turns: Turn[] | null;
  setTurns: Dispatch<SetStateAction<Turn[] | null>>;
  furigana: boolean;
  setFurigana: (on: boolean) => void;
  /** The learner reply shown in the analysis panel. */
  selectedTurnId: string | null;
  /** Opens a learner reply's feedback in the analysis panel. */
  onOpenFeedback: (turnId: string) => void;
  /** One line on the reply's feedback, for its button. */
  feedbackLabel: (turn: Turn) => string;
  /** The scene card (ADR 009), shown above the turns. */
  scene?: ReactNode;
  /** Lines the scene manager narrated (ADR 014), each shown after the reply it followed. */
  narrations?: Narration[];
  /** Set while the partner's wrap-up offer is open: listening is held until the learner picks. */
  wrapUp?: { onEnd: () => void; onKeepTalking: () => void; busy: boolean } | null;
};

/**
 * The conversation: transcript of turns with audio replay, the recorder (voice is the main
 * input) and an optional typed mode. Every submission keeps its client_turn_id and
 * Idempotency-Key across network retries, so a retry can never create a duplicate turn.
 */
export function ConversationPanel({
  sessionId,
  sessionStatus,
  workspace,
}: {
  sessionId: string;
  sessionStatus: SessionStatus;
  /** In the session workspace: turns and settings shared with the analysis panel. Without it
   * (standalone), feedback is shown under each reply. */
  workspace?: WorkspaceLink;
}) {
  const id = useId();
  const [ownTurns, setOwnTurns] = useState<Turn[] | null>(null);
  const turns = workspace ? workspace.turns : ownTurns;
  const setTurns = workspace ? workspace.setTurns : setOwnTurns;
  const narrations = workspace?.narrations ?? [];
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft>(() => ({ text: "", ...newIds() }));
  const [failedVoice, setFailedVoice] = useState<PendingVoice | null>(null);
  const [sending, setSending] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [typing, setTyping] = useState(false);
  // Rendered only on the client after the session loads, so localStorage is available.
  const [autoplay, setAutoplay] = useState(
    () => typeof window === "undefined" || window.localStorage.getItem(AUTOPLAY_KEY) !== "0",
  );
  const [autoplayId, setAutoplayId] = useState<string | null>(null);
  const [mode, setMode] = useState<InputMode>(() =>
    typeof window !== "undefined" && window.localStorage.getItem(MODE_KEY) === "push-to-talk"
      ? "push-to-talk"
      : "hands-free",
  );
  // The turn whose <audio> element is playing (a whole reply or a replay), if any.
  const [playingAudioId, setPlayingAudioId] = useState<string | null>(null);
  const [ownFurigana, setOwnFurigana] = useFuriganaPreference();
  const furigana = workspace ? workspace.furigana : ownFurigana;
  const setFurigana = workspace ? workspace.setFurigana : setOwnFurigana;
  const [avatar, setAvatar] = useState(
    () => typeof window === "undefined" || window.localStorage.getItem(AVATAR_KEY) !== "0",
  );
  const [pttRecording, setPttRecording] = useState(false);
  const [thinkingSound, setThinkingSound] = useState(
    () => typeof window === "undefined" || window.localStorage.getItem(THINKING_SOUND_KEY) !== "0",
  );
  // Barge-in (ADR 005 slice 3): replies the learner cut off here, and whether the learner is
  // speaking over the AI right now (the mic stays open until that utterance is sent).
  const [interrupted, setInterrupted] = useState<Set<string>>(() => new Set());
  const interruptedRef = useRef(new Set<string>());
  const [bargingIn, setBargingIn] = useState(false);
  const interruptSent = useRef<Promise<void> | null>(null);
  const panel = useRef<HTMLElement>(null);
  // Streamed reply sentences playing or about to play (Web Audio, ADR 005).
  const [speaking, setSpeaking] = useState(false);
  const [player] = useState(() => new ReplyPlayer(setSpeaking));
  const mounted = useRef(true);
  const listEnd = useRef<HTMLDivElement>(null);
  const compose = useRef<HTMLDivElement>(null);
  const announced = useRef(new Set<string>());
  const streams = useRef(new Set<() => void>());
  const playLive = useRef(false);

  useEffect(() => {
    mounted.current = true;
    const open = streams.current;
    return () => {
      mounted.current = false;
      open.forEach((close) => close());
      open.clear();
      player.close();
    };
  }, [player]);

  const upsert = useCallback(
    (incoming: Turn[], reply?: { learnerId: string; id: string | null }) => {
      setTurns((current) => {
        const kept = reply ? withReply(current ?? [], reply.learnerId, reply.id) : (current ?? []);
        const byId = new Map(kept.map((t) => [t.id, t]));
        for (const t of incoming) byId.set(t.id, t);
        return [...byId.values()].sort((a, b) => a.sequence_no - b.sequence_no);
      });
    },
    [setTurns],
  );

  /** A transcript edit, confirmation or revert (M4): the turn shows the current revision. */
  const onTranscript = useCallback(
    (transcript: Transcript) => setTurns((turns) => applyTranscript(turns, transcript)),
    [setTurns],
  );

  const applyEvents = useCallback(
    (data: TurnEvents, { live }: { live: boolean }) => {
      const reply = data.reply;
      upsert(reply ? [data.turn, reply] : [data.turn], {
        learnerId: data.turn.id,
        id: reply?.id ?? null,
      });
      if (reply?.status === "completed" && !announced.current.has(reply.id)) {
        announced.current.add(reply.id);
        setAnnouncement(`Reply: ${reply.text ?? ""}`);
      }
      // A reply already heard sentence by sentence (or cut off) is not autoplayed when done.
      if (
        live &&
        reply?.audio?.status === "ready" &&
        !reply.interruption &&
        !interruptedRef.current.has(reply.id) &&
        !player.handles(reply.id)
      ) {
        setAutoplayId(reply.id);
      }
      if (data.done && !reply) {
        if (player.currentReply) player.stop();
        setAnnouncement(data.turn.error?.message ?? "The reply could not be generated.");
      }
    },
    [upsert, player],
  );

  const poll = useCallback(
    async (turnId: string, live: boolean) => {
      while (mounted.current) {
        const { data } = await api
          .GET("/api/v1/turns/{turn_id}/events", { params: { path: { turn_id: turnId } } })
          .catch(() => ({ data: undefined }));
        if (!mounted.current) return;
        if (data) {
          applyEvents(data, { live: live && data.done });
          if (data.done) return;
        }
        await sleep(data?.poll_after_ms ?? 2000);
      }
    },
    [applyEvents],
  );

  /** Follows a turn live (Server-Sent Events, playing sentences as they arrive), else polls. */
  const follow = useCallback(
    (turnId: string, live: boolean) => {
      if (!mounted.current) return;
      const close = openTurnStream(turnId, {
        onTurn: (turn) => upsert([turn]),
        onReply: (reply) => {
          upsert([reply], { learnerId: turnId, id: reply.id });
          if (player.currentReply && player.currentReply !== reply.id) player.stop();
        },
        onChunk: (chunk) => {
          if (live && playLive.current && !interruptedRef.current.has(chunk.reply_id)) {
            player.play(chunk);
          }
        },
        onDone: (data) => {
          streams.current.delete(close!);
          applyEvents(data, { live });
        },
        onFallback: () => {
          streams.current.delete(close!);
          void poll(turnId, live);
        },
      });
      if (close) streams.current.add(close);
      else void poll(turnId, live);
    },
    [applyEvents, poll, upsert, player],
  );

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/api/v1/sessions/{session_id}/turns", { params: { path: { session_id: sessionId } } })
      .then(({ data, error }) => {
        if (cancelled) return;
        if (!data) {
          setLoadError(errorMessage(error, "Could not load the conversation."));
          return;
        }
        data.items.forEach((t) => t.speaker === "assistant" && announced.current.add(t.id));
        upsert(data.items);
        const pendingLearner = data.items.find(isPending);
        const pendingAudio = data.items.find(
          (t) => t.speaker === "assistant" && t.audio?.status === "pending",
        );
        const resume = pendingLearner?.id ?? pendingAudio?.in_reply_to_turn_id;
        if (resume) follow(resume, false);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId, follow, upsert]);

  // Keep the newest turn in view just above the pinned input controls.
  useEffect(() => {
    const end = listEnd.current;
    if (!end) return;
    end.style.scrollMarginBottom = `${(compose.current?.offsetHeight ?? 0) + 16}px`;
    end.scrollIntoView?.({ block: "nearest" });
  }, [turns]);

  const pending = turns?.some(isPending) || turns?.some((t) => isLiveReply(t, interrupted));
  const active = sessionStatus === "active";
  const canSend = active && !pending && !sending;
  // The AI is talking: sentences playing, a reply's audio playing or about to autoplay, or a
  // streamed reply between two sentences.
  const streamingReply = player.currentReply;
  const aiSpeaking =
    speaking ||
    playingAudioId !== null ||
    autoplayId !== null ||
    (streamingReply !== null &&
      !!turns?.some((t) => t.id === streamingReply && isLiveReply(t, interrupted)));

  /** Turn audio elements in this panel (whole replies and replays). */
  function audioElements() {
    return [...(panel.current?.querySelectorAll("audio") ?? [])];
  }

  const onTurnPlaying = useCallback((turnId: string, playing: boolean) => {
    setPlayingAudioId((current) => (playing ? turnId : current === turnId ? null : current));
  }, []);

  function markInterrupted(replyId: string) {
    interruptedRef.current.add(replyId);
    setInterrupted(new Set(interruptedRef.current));
  }

  const bargeIn = {
    // Speech may be starting: lower the AI's voice (also weakens any echo that triggered this).
    onMaybe: () => {
      player.duck(true);
      audioElements().forEach((a) => (a.volume = DUCKED_VOLUME));
    },
    onCancelled: () => {
      player.duck(false);
      audioElements().forEach((a) => (a.volume = 1));
      setBargingIn(false);
    },
    // Confirmed: stop the AI and tell the server how much of the reply was heard.
    onConfirmed: () => {
      const streamed = speaking || (streamingReply !== null && aiSpeaking);
      const replyId = streamed ? streamingReply : (playingAudioId ?? autoplayId);
      const heard = streamed ? player.heardChunks() : null;
      player.stop();
      performance.mark?.("hanashi:barge-in", { detail: replyId });
      audioElements().forEach((a) => {
        a.pause();
        a.volume = 1;
      });
      setAutoplayId(null);
      setPlayingAudioId(null);
      setBargingIn(true);
      const reply = turns?.find((t) => t.id === replyId && t.speaker === "assistant");
      if (!reply || reply.interruption) return;
      markInterrupted(reply.id);
      interruptSent.current = api
        .POST("/api/v1/turns/{turn_id}/interrupt", {
          params: { path: { turn_id: reply.id } },
          body: { heard_chunks: heard },
        })
        .then(({ data }) => {
          if (data) applyEvents(data, { live: false });
        })
        .catch(() => undefined);
    },
  };

  const handsFree = useHandsFree({
    // Released while a turn is sent or answered. While the AI speaks it stays open only if the
    // learner may interrupt; once they do, it stays open until their utterance ends.
    suspended:
      !active || sending || (!!pending && !aiSpeaking && !bargingIn) || !!workspace?.wrapUp,
    aiSpeaking,
    maxMs: MAX_SECONDS * 1000,
    onUtterance: (recording) => void sendUtterance(recording),
    bargeIn,
  });

  /** Sends a hands-free utterance; after a barge-in, only once the interruption is recorded. */
  async function sendUtterance(recording: Recording) {
    const interruption = interruptSent.current;
    interruptSent.current = null;
    if (interruption) await interruption;
    setBargingIn(false);
    await sendVoice({ recording, ...newIds() });
  }

  // The learner is waiting: their turn is being sent, transcribed or answered and the AI is not
  // speaking yet (ADR 005 slice 4: thinking cue).
  const thinking = active && (sending || !!pending) && !aiSpeaking && !bargingIn;
  const lastTurn = turns?.at(-1);
  // The robot avatar mirrors the conversation; the same states are given as text elsewhere.
  const mood: RobotMood = !active
    ? "sleeping"
    : aiSpeaking
      ? "speaking"
      : bargingIn || handsFree.state === "hearing" || pttRecording
        ? "listening"
        : thinking
          ? "thinking"
          : submitError || loadError || lastTurn?.status === "failed"
            ? "confused"
            : handsFree.state === "listening"
              ? "ready"
              : "idle";
  useEffect(() => {
    if (!thinking || !handsFree.on || !thinkingSound) return;
    const timer = setTimeout(() => player.cue(), THINKING_CUE_MS);
    return () => clearTimeout(timer);
  }, [thinking, handsFree.on, thinkingSound, player]);

  // Streamed sentences play when replies play automatically (always in hands-free).
  useEffect(() => {
    playLive.current = autoplay || handsFree.on;
  }, [autoplay, handsFree.on]);

  // Ending the conversation silences the AI too.
  useEffect(() => {
    if (!handsFree.on) player.stop();
  }, [handsFree.on, player]);

  /** POST with network retries that reuse the same identifiers. */
  async function submit(
    send: () => Promise<{ data?: TurnEvents; error?: unknown }>,
  ): Promise<"ok" | "rejected" | "network"> {
    setSending(true);
    setSubmitError(null);
    try {
      for (let attempt = 0; attempt < NETWORK_RETRIES; attempt++) {
        try {
          const { data, error } = await send();
          if (data) {
            applyEvents(data, { live: false });
            follow(data.turn.id, true);
            return "ok";
          }
          setSubmitError(errorMessage(error, "Could not send your reply."));
          return "rejected";
        } catch {
          await sleep(500 * 2 ** attempt);
        }
      }
      setSubmitError("Network error: your reply was not confirmed. Retry to send it safely.");
      return "network";
    } finally {
      setSending(false);
    }
  }

  async function sendVoice(voice: PendingVoice) {
    const outcome = await submit(() =>
      api.POST("/api/v1/sessions/{session_id}/turns/voice", {
        params: {
          path: { session_id: sessionId },
          header: { "Idempotency-Key": voice.idempotencyKey },
        },
        body: { client_turn_id: voice.clientTurnId, audio: "" },
        bodySerializer: () => {
          const form = new FormData();
          form.append("client_turn_id", voice.clientTurnId);
          form.append("audio", voice.recording.blob, `turn.${extension(voice.recording.mimeType)}`);
          return form;
        },
      }),
    );
    setFailedVoice(outcome === "network" ? voice : null);
  }

  async function sendText(event?: FormEvent) {
    event?.preventDefault();
    if (!canSend || draft.text.trim() === "") return;
    const outcome = await submit(() =>
      api.POST("/api/v1/sessions/{session_id}/turns", {
        params: {
          path: { session_id: sessionId },
          header: { "Idempotency-Key": draft.idempotencyKey },
        },
        body: { client_turn_id: draft.clientTurnId, text: draft.text },
      }),
    );
    if (outcome === "ok") setDraft({ text: "", ...newIds() });
  }

  async function retry(turn: Turn) {
    setSubmitError(null);
    const { data, error } = await api
      .POST("/api/v1/turns/{turn_id}/retry", { params: { path: { turn_id: turn.id } } })
      .catch(() => ({ data: undefined, error: undefined }));
    if (data) {
      applyEvents(data, { live: false });
      follow(data.turn.id, true);
    } else {
      setSubmitError(errorMessage(error, "Could not retry. Check your connection and try again."));
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter alone confirms Japanese IME conversion; send only on Ctrl/⌘+Enter outside composition.
    if (
      event.key === "Enter" &&
      (event.ctrlKey || event.metaKey) &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      void sendText();
    }
  }

  function switchMode(next: InputMode) {
    if (handsFree.on) void handsFree.stop();
    setMode(next);
    window.localStorage.setItem(MODE_KEY, next);
  }

  const pendingLearner = turns?.find(isPending);
  const busyText = !active
    ? sessionStatus === "ended"
      ? "This session has ended."
      : "Paused. Resume the session to continue."
    : sending
      ? "Sending…"
      : aiSpeaking
        ? "Speaking… the microphone reopens when the reply ends."
        : pendingLearner
          ? pendingLearner.stage === "transcribing"
            ? TRANSCRIBING_TEXT
            : THINKING_TEXT
          : "Preparing the spoken reply…";

  const disabledReason =
    sessionStatus === "ended"
      ? "This session has ended."
      : sessionStatus === "paused"
        ? "Paused. Resume the session to continue."
        : pending
          ? "Waiting for the reply…"
          : sending
            ? "Sending…"
            : null;

  return (
    <section
      ref={panel}
      className="panel conversation"
      aria-labelledby={`${id}-h`}
      // The learner's own click or key press lets the reply play (browser autoplay policy).
      onPointerDownCapture={() => player.unlock()}
      onKeyDownCapture={() => player.unlock()}
    >
      <div className="conversation-head">
        <h2 id={`${id}-h`}>Conversation</h2>
        <label className="inline-field">
          <input
            type="checkbox"
            checked={furigana}
            onChange={(e) => setFurigana(e.target.checked)}
          />
          <span>Furigana</span>
        </label>
        <label className="inline-field">
          <input
            type="checkbox"
            checked={avatar}
            onChange={(e) => {
              setAvatar(e.target.checked);
              window.localStorage.setItem(AVATAR_KEY, e.target.checked ? "1" : "0");
            }}
          />
          <span>Robot</span>
        </label>
        {mode === "push-to-talk" && (
          <label className="inline-field">
            <input
              type="checkbox"
              checked={autoplay}
              onChange={(e) => {
                setAutoplay(e.target.checked);
                window.localStorage.setItem(AUTOPLAY_KEY, e.target.checked ? "1" : "0");
              }}
            />
            <span>Play replies automatically</span>
          </label>
        )}
      </div>
      {workspace?.scene}
      {loadError && <p role="alert">{loadError}</p>}
      {turns && turns.length === 0 && (
        <p className="muted">No turns yet. Say something in Japanese to start the conversation.</p>
      )}
      {turns && turns.length > 0 && (
        <ol className="turns" aria-label="Conversation turns">
          {turns.map((t) => (
            <Fragment key={t.id}>
              <TurnItem
                turn={t}
                autoPlay={(autoplay || handsFree.on) && autoplayId === t.id}
                onAutoplay={() => {
                  setPlayingAudioId(t.id);
                  setAutoplayId(null);
                }}
                onPlaying={onTurnPlaying}
                onRetry={() => void retry(t)}
                onTranscript={onTranscript}
                furigana={furigana}
                workspace={workspace}
              />
              {narrations
                .filter((n) => n.after_turn_id === t.id)
                .map((n) => (
                  <li key={n.after_turn_id} className="narration" lang="ja">
                    {n.text}
                  </li>
                ))}
            </Fragment>
          ))}
          {thinking && lastTurn?.speaker === "learner" && (
            <li className="turn turn-assistant turn-thinking">
              <span className="turn-speaker">AI</span>
              <ThinkingDots />
            </li>
          )}
        </ol>
      )}
      <div ref={listEnd} />
      <p role="status" className="visually-hidden">
        {announcement}
      </p>
      <p aria-live="polite" className="visually-hidden" lang="ja">
        {narrations.at(-1)?.text}
      </p>

      {workspace?.wrapUp && active && (
        <WrapUpBanner
          onEnd={workspace.wrapUp.onEnd}
          onKeepTalking={workspace.wrapUp.onKeepTalking}
          busy={workspace.wrapUp.busy}
        />
      )}
      <div className="compose" ref={compose}>
        <div className="compose-row">
          {avatar && <RobotAvatar mood={mood} />}
          <div className="stack">
            {mode === "hands-free" ? (
              <HandsFreeControls
                handsFree={handsFree}
                disabled={!active}
                busyText={busyText}
                maxSeconds={MAX_SECONDS}
                onStart={() => setAutoplayId(null)}
                thinkingSound={thinkingSound}
                onThinkingSoundChange={(on) => {
                  setThinkingSound(on);
                  window.localStorage.setItem(THINKING_SOUND_KEY, on ? "1" : "0");
                }}
              />
            ) : (
              <>
                <AudioRecorder
                  disabled={!canSend}
                  maxSeconds={MAX_SECONDS}
                  onRecorded={(recording) => void sendVoice({ recording, ...newIds() })}
                  onRecordingChange={setPttRecording}
                />
                <p className="muted" aria-live="polite">
                  {disabledReason}
                </p>
              </>
            )}
            {failedVoice && (
              <button type="button" onClick={() => void sendVoice(failedVoice)} disabled={sending}>
                Retry sending the recording
              </button>
            )}
            {submitError && <p role="alert">{submitError}</p>}

            <div className="actions">
              <button
                type="button"
                className="link-button"
                onClick={() => switchMode(mode === "hands-free" ? "push-to-talk" : "hands-free")}
              >
                {mode === "hands-free" ? "Use push-to-talk instead" : "Use hands-free instead"}
              </button>
              <button
                type="button"
                className="link-button"
                aria-expanded={typing}
                aria-controls={`${id}-typed`}
                onClick={() => setTyping((v) => !v)}
              >
                {typing ? "Hide typing" : "Type instead"}
              </button>
            </div>
            {typing && (
              <form id={`${id}-typed`} onSubmit={sendText} className="stack">
                <label className="field" htmlFor={`${id}-input`}>
                  <span>Typed reply (text mode)</span>
                </label>
                <textarea
                  id={`${id}-input`}
                  lang="ja"
                  rows={3}
                  maxLength={MAX_CHARS}
                  value={draft.text}
                  disabled={!active}
                  aria-describedby={`${id}-hint`}
                  onChange={(e) => setDraft({ ...draft, text: e.target.value })}
                  onKeyDown={onKeyDown}
                />
                <div className="actions compose-actions">
                  <span id={`${id}-hint`} className="muted">
                    Ctrl+Enter (⌘+Enter) to send
                  </span>
                  <button
                    type="submit"
                    className="primary"
                    disabled={!canSend || draft.text.trim() === ""}
                  >
                    {sending ? "Sending…" : "Send"}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

function TurnItem({
  turn,
  autoPlay,
  onAutoplay,
  onPlaying,
  onRetry,
  onTranscript,
  furigana,
  workspace,
}: {
  turn: Turn;
  autoPlay: boolean;
  onAutoplay: () => void;
  onPlaying: (turnId: string, playing: boolean) => void;
  onRetry: () => void;
  onTranscript: (transcript: Transcript) => void;
  furigana: boolean;
  workspace?: WorkspaceLink;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const learner = turn.speaker === "learner";
  const selected = learner && workspace?.selectedTurnId === turn.id;
  const who = learner ? "You" : "AI";
  // Barge-in: the part of the reply the learner heard, and the rest they cut off.
  const cut = !learner ? turn.interruption : null;
  const heard = cut ? cut.heard_text : turn.text;
  const unheard =
    cut && turn.text?.startsWith(cut.heard_text) ? turn.text.slice(cut.heard_text.length) : "";

  useEffect(() => {
    if (!autoPlay) return;
    onAutoplay();
    const audio = audioRef.current;
    if (!audio) {
      onPlaying(turn.id, false);
      return;
    }
    // Browsers may block autoplay; the controls stay available either way.
    void audio.play()?.catch(() => onPlaying(turn.id, false));
  }, [autoPlay, onAutoplay, onPlaying, turn.id]);

  return (
    <li
      className={`turn turn-${turn.speaker} turn-${turn.status}${selected ? " turn-selected" : ""}`}
      aria-current={selected ? "true" : undefined}
    >
      <span className="turn-speaker">
        {who}
        {transcriptLabel(turn) && <span className="muted"> · {transcriptLabel(turn)}</span>}
      </span>
      {learner && turn.text ? (
        <TranscriptEditor
          turn={turn}
          onChange={onTranscript}
          display={
            <AnnotatedJapaneseText
              turnId={turn.id}
              text={turn.text}
              revisionNo={turn.revision_no}
              furigana={furigana}
            />
          }
        />
      ) : turn.text && !cut && turn.status === "completed" ? (
        // A finished reply: annotated. Streaming or interrupted replies stay plain text.
        <AnnotatedJapaneseText
          turnId={turn.id}
          text={turn.text}
          revisionNo={null}
          furigana={furigana}
        />
      ) : turn.text ? (
        <p className="turn-text" lang="ja">
          {heard}
          {unheard && (
            <span className="unheard">
              <span className="visually-hidden"> (not heard: </span>
              {unheard}
              <span className="visually-hidden">)</span>
            </span>
          )}
        </p>
      ) : (
        isPending(turn) &&
        turn.stage === "transcribing" && <p className="muted turn-state">{TRANSCRIBING_TEXT}</p>
      )}
      {cut && (
        <span className="muted turn-state">
          {unheard ? "You interrupted here; the faded part was not heard." : "You interrupted."}
        </span>
      )}
      {!learner &&
        !cut &&
        turn.status === "processing" &&
        (turn.text ? <span className="muted turn-state">Still replying…</span> : <ThinkingDots />)}

      {turn.audio?.status === "ready" && turn.audio.url && (
        <div className="turn-audio">
          <audio
            ref={audioRef}
            controls
            preload="none"
            src={turn.audio.url}
            onPlay={() => onPlaying(turn.id, true)}
            onPause={() => onPlaying(turn.id, false)}
            onEnded={() => onPlaying(turn.id, false)}
            aria-label={
              learner
                ? `Your recording, turn ${turn.sequence_no}`
                : `AI reply audio, turn ${turn.sequence_no}`
            }
          />
          {turn.audio.credit && <span className="muted credit">Voice: {turn.audio.credit}</span>}
        </div>
      )}
      {!learner && turn.status !== "processing" && turn.audio?.status === "pending" && (
        <span className="muted turn-state">Generating speech…</span>
      )}
      {!learner && turn.audio?.status === "failed" && (
        <span className="turn-state turn-error">
          {turn.audio.error?.message ?? "Speech could not be generated."}{" "}
          {turn.retryable && (
            <button type="button" onClick={onRetry}>
              Retry speech
            </button>
          )}
        </span>
      )}

      {turn.status === "failed" && (
        <span className="turn-state turn-error">
          Not answered: {turn.error?.message ?? "the reply failed."}{" "}
          {turn.retryable ? (
            <button type="button" onClick={onRetry}>
              Retry
            </button>
          ) : (
            "You can send another reply."
          )}
        </span>
      )}
      {learner &&
        turn.text &&
        turn.revision_no !== null &&
        (workspace ? (
          <button
            type="button"
            className="link-button feedback-link"
            aria-pressed={selected}
            onClick={() => workspace.onOpenFeedback(turn.id)}
          >
            {workspace.feedbackLabel(turn)}
            {selected ? " (shown)" : ""}
          </button>
        ) : (
          <ReplyAnalysis turnId={turn.id} revisionNo={turn.revision_no} text={turn.text} />
        ))}
    </li>
  );
}

/** Animated dots in the AI's place while it thinks. The text equivalent is the label (the
 * status line above the controls also says it). */
function ThinkingDots() {
  return (
    <span className="thinking-dots" role="img" aria-label={THINKING_TEXT}>
      <span />
      <span />
      <span />
    </span>
  );
}
