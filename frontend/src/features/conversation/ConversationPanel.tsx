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
import { ArrowDown, Keyboard, MessageSquareText, RefreshCw, SlidersHorizontal } from "lucide-react";
import { DeleteLine, ReplyActions } from "./ReplyActions";
import Link from "next/link";
import { Popover } from "@/components/ui/Popover";
import { RubyText } from "@/components/ui/RubyText";
import { TranslateReply } from "./TranslateReply";
import { ActionsMenu } from "./ActionsMenu";
import { CommandResult, type CommandOutcome } from "./CommandResult";
import { matchingCommands, NEEDS_TEXT, parseCommand, pokeTarget } from "./commands";
import { MoveOffer, type Offer } from "@/features/scene/MoveOffer";
import { WrapUpBanner } from "@/features/scene/SceneCard";
import {
  api,
  errorMessage,
  type Narration,
  type SessionScene,
  type SessionStatus,
  type Transcript,
  type Turn,
  type TurnEvents,
} from "@/lib/api/client";
import { AudioRecorder } from "@/features/voice/AudioRecorder";
import { HandsFreeControls, HandsFreeOptions } from "@/features/voice/HandsFreeControls";
import { useHandsFree } from "@/features/voice/useHandsFree";
import type { Recording } from "@/features/voice/useRecorder";
import { DUCKED_VOLUME, ReplyPlayer } from "./replyPlayer";
import { ReplyAnalysis } from "@/features/analysis/ReplyAnalysis";
import { AnnotatedJapaneseText } from "@/features/dictionary/AnnotatedJapaneseText";
import { PlaceArt } from "@/components/ui/PlaceArt";
import { PartnerStage, type SessionPartner } from "./PartnerStage";
import { RobotAvatar, type RobotFeeling, type RobotMood } from "./RobotAvatar";
import type { Piece } from "./starters";
import { TurnAudio } from "./TurnAudio";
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
const SCENE_ENGLISH_KEY = "hanashi.scene-english";
/** In hands-free, a soft sound plays if the reply has not started this long after the turn. */
const THINKING_CUE_MS = 1500;
/** Closer than this to the end of the transcript, new turns keep it scrolled to the end. */
const NEAR_END_PX = 96;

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

/** The partner's first line, before the learner has said anything (ADR 018). */
function isOpening(t: Turn) {
  return t.speaker === "assistant" && t.in_reply_to_turn_id === null && t.sequence_no === 1;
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

/** The latest learner turn if its text is no longer what the partner's finished reply answered. */
function outdatedTurn(turns: Turn[] | null): Turn | null {
  const reply = turns?.at(-1);
  if (reply?.speaker !== "assistant" || reply.status !== "completed" || !reply.answered_text) {
    return null;
  }
  const learner = turns?.find((t) => t.id === reply.in_reply_to_turn_id);
  return learner?.text && learner.text !== reply.answered_text ? learner : null;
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

export type FeedbackTone = "waiting" | "points" | "suggestions" | "clear";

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
  /** What the feedback found, for the button's colour (the label says it too). */
  feedbackTone?: (turn: Turn) => FeedbackTone;
  /** Where the conversation takes place: the partner's setting. */
  scenario?: string;
  /** A first line the learner could try, shown while there are no turns. */
  starter?: readonly Piece[];
  /** Objectives and the scene card (ADR 009, 011), shown beside the conversation. */
  scene?: ReactNode;
  partner?: SessionPartner;
  /** The second partner in a group scene (ADR 027, 048). */
  companion?: SessionPartner | null;
  setting?: SessionScene["setting"];
  situation?: string | null;
  /** Lines the scene manager narrated (ADR 014), each shown after the reply it followed. */
  narrations?: Narration[];
  /** How the partner feels after their latest reply (ADR 030). */
  feeling?: RobotFeeling;
  /** Slash commands (ADR 029): the scene after a /scene direction, and ending the session. */
  onScene?: (scene: SessionScene) => void;
  onEndSession?: () => void;
  /** A group scene (ADR 027): replies hold the lines of the partner and the learner's friend. */
  group?: boolean;
  /** Beginners may show narrated lines in English (ADR 025). */
  beginner?: boolean;
  /** Set while the learner is asked whether to go somewhere. They can also just talk on. */
  move?: { offer: Offer; onAnswer: (go: boolean) => void; busy: boolean } | null;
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
  // Scene lines in English (ADR 025): beginners only, off unless they choose it.
  const [sceneEnglishOn, setSceneEnglish] = useState(
    () => typeof window !== "undefined" && window.localStorage.getItem(SCENE_ENGLISH_KEY) === "1",
  );
  const beginner = workspace?.beginner ?? false;
  const sceneEnglish = beginner && sceneEnglishOn;
  const [outcome, setOutcome] = useState<CommandOutcome | null>(null);
  const [pttRecording, setPttRecording] = useState(false);
  const [thinkingSound, setThinkingSound] = useState(
    () => typeof window === "undefined" || window.localStorage.getItem(THINKING_SOUND_KEY) !== "0",
  );
  // Barge-in (ADR 005 slice 3): replies the learner cut off here, and whether the learner is
  // speaking over the AI right now (the mic stays open until that utterance is sent).
  const [interrupted, setInterrupted] = useState<Set<string>>(() => new Set());
  const interruptedRef = useRef(new Set<string>());
  const [bargingIn, setBargingIn] = useState(false);
  // The corrected turn (and revision) whose answer the learner chose to keep.
  const [keptReply, setKeptReply] = useState<string | null>(null);
  // The learner's last saved edit ("turn:revision"): an earlier turn may then go on from there
  // (ADR 044), until the learner keeps the conversation as it is.
  const [edited, setEdited] = useState<string | null>(null);
  const interruptSent = useRef<Promise<void> | null>(null);
  const panel = useRef<HTMLElement>(null);
  // Streamed reply sentences playing or about to play (Web Audio, ADR 005).
  const [speaking, setSpeaking] = useState(false);
  const [laughing, setLaughing] = useState(false);
  const [player] = useState(() => new ReplyPlayer(setSpeaking, undefined, undefined, setLaughing));
  const mounted = useRef(true);
  const scroller = useRef<HTMLDivElement>(null);
  // Follow the conversation unless the learner has scrolled up to read (design.md §7.3).
  const following = useRef(true);
  const lastTop = useRef(0);
  const [away, setAway] = useState(false);
  const announced = useRef(new Set<string>());
  const streams = useRef(new Set<() => void>());
  const playLive = useRef(false);
  // Two partners (ADR 049): lines whose answer from the other partner is being watched for.
  const watched = useRef(new Set<string>());
  const twoPartners = useRef(false);
  const hasCompanion = !!workspace?.companion?.name;
  useEffect(() => {
    twoPartners.current = hasCompanion;
  }, [hasCompanion]);
  const aiSpeakingRef = useRef(false);
  const watchNextRef = useRef<(lineId: string) => void>(() => {});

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
    (transcript: Transcript) => {
      setTurns((turns) => applyTranscript(turns, transcript));
      setEdited(`${transcript.turn_id}:${transcript.current_revision_no}`);
    },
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
      // The other partner may answer this line (ADR 049).
      if (live && data.done && reply?.status === "completed" && twoPartners.current) {
        watchNextRef.current(reply.id);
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

  /** Two partners (ADR 049): after a partner's line, whether the other answers it. Their line is
   * followed like a reaction once the line before has been heard, and may be answered in turn.
   * It ends by itself when the learner speaks first: the server then says ``none``. */
  const watchNext = useCallback(
    async (lineId: string) => {
      if (watched.current.has(lineId)) return;
      watched.current.add(lineId);
      for (let tries = 0; mounted.current && tries < 120; tries++) {
        const { data } = await api
          .GET("/api/v1/turns/{turn_id}/next", { params: { path: { turn_id: lineId } } })
          .catch(() => ({ data: undefined }));
        if (!mounted.current || data?.state === "none") return;
        if (data?.state === "turn" && data.turn_id) {
          // Let the line before finish playing first (bounded, in case audio is stuck).
          for (let w = 0; mounted.current && aiSpeakingRef.current && w < 300; w++)
            await sleep(200);
          follow(data.turn_id, true);
          return;
        }
        await sleep(data?.poll_after_ms ?? 2000);
      }
    },
    [follow],
  );
  useEffect(() => {
    watchNextRef.current = (lineId) => void watchNext(lineId);
  }, [watchNext]);

  const live = sessionStatus !== "ended";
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
        data.items.forEach(
          (t) =>
            t.speaker === "assistant" &&
            (t.status === "completed" || !isOpening(t)) &&
            announced.current.add(t.id),
        );
        upsert(data.items);
        const pendingLearner = data.items.find(isPending);
        const pendingAudio = data.items.find(
          (t) => t.speaker === "assistant" && t.audio?.status === "pending",
        );
        const only = data.items.length === 1 ? data.items[0] : undefined;
        if (only && isOpening(only)) {
          // The partner spoke first and the learner has not answered: let them hear it.
          if (only.audio?.status === "ready") setAutoplayId(only.id);
          else if (only.audio?.status === "pending") follow(only.id, true);
          return;
        }
        const resume = pendingLearner?.id ?? pendingAudio?.in_reply_to_turn_id ?? pendingAudio?.id;
        if (resume) follow(resume, false);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId, follow, upsert]);

  const toEnd = useCallback(() => {
    const box = scroller.current;
    if (box) box.scrollTop = box.scrollHeight;
    following.current = true;
    setAway(false);
  }, []);

  // Keep the newest turn in view, also when it grows (streaming, furigana loading). An ended
  // conversation is read from the beginning instead.
  useEffect(() => {
    const box = scroller.current;
    if (!box || !live || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (following.current) box.scrollTop = box.scrollHeight;
    });
    observer.observe(box);
    observer.observe(box.firstElementChild!);
    return () => observer.disconnect();
  }, [live]);

  function onScroll() {
    const box = scroller.current;
    if (!box) return;
    const movedUp = box.scrollTop < lastTop.current;
    lastTop.current = box.scrollTop;
    // Text that grows moves the end away too; only scrolling up means "let me read".
    if (box.scrollHeight - box.scrollTop - box.clientHeight < NEAR_END_PX) following.current = true;
    else if (movedUp) following.current = false;
    setAway(!following.current);
  }

  const pending = turns?.some(isPending) || turns?.some((t) => isLiveReply(t, interrupted));
  const active = sessionStatus === "active";
  const isCommand = parseCommand(draft.text) !== null;
  const menu = matchingCommands(draft.text);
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
  useEffect(() => {
    aiSpeakingRef.current = aiSpeaking;
  }, [aiSpeaking]);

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
  // The learner corrected their latest turn after the partner had answered it (ADR 016).
  const answered = active ? outdatedTurn(turns) : null;
  const outdated =
    answered && keptReply !== `${answered.id}:${answered.revision_no}` ? answered : null;
  // After an edit to an earlier turn, the talk may go on from there instead (ADR 044).
  const latestLearner = turns?.findLast((t) => t.speaker === "learner");
  const editedTurn =
    active && !pending && edited
      ? turns?.find((t) => `${t.id}:${t.revision_no}` === edited && t.speaker === "learner")
      : undefined;
  const editedReply = editedTurn
    ? turns?.find((t) => t.in_reply_to_turn_id === editedTurn.id)
    : undefined;
  const rewindable =
    editedTurn &&
    editedTurn.id !== latestLearner?.id &&
    editedReply?.answered_text !== editedTurn.text
      ? editedTurn
      : null;
  const laterCount = rewindable
    ? (turns?.filter((t) => t.sequence_no > rewindable.sequence_no).length ?? 0)
    : 0;
  // The partner's latest finished reply can be deleted or tried again (ADR 043).
  const lastReplyTurn =
    active &&
    !pending &&
    lastTurn?.speaker === "assistant" &&
    lastTurn.status === "completed" &&
    lastTurn.in_reply_to_turn_id &&
    lastTurn.audio?.status !== "pending"
      ? lastTurn
      : null;
  // The partner's reaction to an action (ADR 035): a partner turn that answers no line of the
  // learner's and is not the opening line. It can be deleted, not answered again (ADR 045).
  const lastReaction =
    active &&
    !pending &&
    lastTurn?.speaker === "assistant" &&
    lastTurn.status === "completed" &&
    !lastTurn.in_reply_to_turn_id &&
    lastTurn.sequence_no > 1 &&
    lastTurn.audio?.status !== "pending"
      ? lastTurn
      : null;
  const repliedTo = lastReplyTurn
    ? turns?.find((t) => t.id === lastReplyTurn.in_reply_to_turn_id)
    : undefined;
  // The robot avatar mirrors the conversation; the same states are given as text elsewhere.
  const mood: RobotMood = !active
    ? "sleeping"
    : aiSpeaking
      ? laughing
        ? "laughing"
        : "speaking"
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
    toEnd(); // the learner spoke: show their turn and the reply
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

  /** A slash command typed in the box (ADR 029). Nothing of it reaches the partner. */
  async function runCommand(text: string, typed = true) {
    const command = parseCommand(text);
    if (!command) return;
    const clear = () => typed && setDraft({ text: "", ...newIds() });
    if (!command.known) {
      setOutcome({
        kind: "error",
        text: `Unknown command /${command.name}. Type /help for the list.`,
      });
      return;
    }
    if (NEEDS_TEXT.has(command.name as "say") && !command.arg) {
      setOutcome({
        kind: "error",
        text:
          command.name === "say"
            ? "Say what? For example: /say Can I pay by card?"
            : "What should happen? For example: /scene it starts to rain",
      });
      return;
    }
    clear();
    const failed = (error: unknown, fallback: string) =>
      setOutcome({ kind: "error", text: errorMessage(error, fallback) });
    switch (command.name) {
      case "help":
        setOutcome({ kind: "help" });
        return;
      case "end":
        setOutcome(null);
        workspace?.onEndSession?.();
        return;
      case "replay": {
        const replies = panel.current?.querySelectorAll<HTMLAudioElement>(
          'audio[aria-label^="AI reply audio"]',
        );
        const last = replies?.[replies.length - 1];
        if (!last) setOutcome({ kind: "error", text: "There is no reply to play yet." });
        else {
          setOutcome(null);
          last.currentTime = 0;
          void last.play()?.catch(() => undefined);
        }
        return;
      }
      case "english": {
        const reply = [...(turns ?? [])]
          .reverse()
          .find((t) => t.speaker === "assistant" && t.status === "completed" && t.text);
        if (!reply) {
          setOutcome({ kind: "error", text: "Your partner has not said anything yet." });
          return;
        }
        setOutcome({ kind: "busy", label: "Translating…" });
        const { data, error } = await api
          .POST("/api/v1/turns/{turn_id}/translation", { params: { path: { turn_id: reply.id } } })
          .catch(() => ({ data: undefined, error: undefined }));
        if (data) setOutcome({ kind: "text", title: "Your partner said", text: data.text });
        else failed(error, "The translation could not be made. Try again.");
        return;
      }
      case "suggest":
      case "say": {
        setOutcome({ kind: "busy", label: "Thinking of something to say…" });
        const { data, error } = await api
          .POST("/api/v1/sessions/{session_id}/suggestions", {
            params: { path: { session_id: sessionId } },
            body: { want_to_say: command.name === "say" ? command.arg : null },
          })
          .catch(() => ({ data: undefined, error: undefined }));
        if (data)
          setOutcome({
            kind: "suggestions",
            title: command.name === "say" ? `Ways to say “${command.arg}”` : "You could say",
            items: data.items,
          });
        else failed(error, "No suggestions could be made. Try again.");
        return;
      }
      case "scene": {
        setOutcome({ kind: "busy", label: "Changing the scene…" });
        const { data, error } = await api
          .POST("/api/v1/sessions/{session_id}/scene/direct", {
            params: { path: { session_id: sessionId } },
            body: { wish: command.arg },
          })
          .catch(() => ({ data: undefined, error: undefined }));
        if (data) {
          workspace?.onScene?.(data);
          setOutcome(null);
          toEnd();
        } else failed(error, "The scene could not be changed. Try again.");
        return;
      }
      case "do": {
        setOutcome({ kind: "busy", label: "Seeing what happens…" });
        const { data, error } = await api
          .POST("/api/v1/sessions/{session_id}/scene/act", {
            params: { path: { session_id: sessionId } },
            body: { action: command.arg },
          })
          .catch(() => ({ data: undefined, error: undefined }));
        if (data) {
          workspace?.onScene?.(data.scene);
          setOutcome(null);
          toEnd();
          // The partner chose to react at once (ADR 034): show and play their line.
          if (data.reaction_turn_id) follow(data.reaction_turn_id, true);
        } else failed(error, "Nothing could be decided. Try again.");
        return;
      }
      case "poke": {
        // In a group scene /poke may name who acts (ADR 048).
        const who = pokeTarget(command.arg, workspace?.partner?.name, workspace?.companion?.name);
        if (who === null) {
          setOutcome({
            kind: "text",
            title: "/poke",
            text: `Nobody here is called ${command.arg}.`,
          });
          return;
        }
        setOutcome({ kind: "busy", label: "Your partner is thinking what to do…" });
        const { data, error } = await api
          .POST("/api/v1/sessions/{session_id}/scene/poke", {
            params: { path: { session_id: sessionId }, query: who ? { who } : {} },
          })
          .catch(() => ({ data: undefined, error: undefined }));
        if (data) {
          workspace?.onScene?.(data.scene);
          setOutcome(null);
          toEnd();
          // What they say with it (ADR 037), unless they let the action speak for itself.
          if (data.reaction_turn_id) follow(data.reaction_turn_id, true);
        } else failed(error, "Your partner could not decide what to do. Try again.");
        return;
      }
    }
  }

  async function sendText(event?: FormEvent) {
    event?.preventDefault();
    if (parseCommand(draft.text)) {
      if (active) await runCommand(draft.text);
      return;
    }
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

  /** Replaces the partner's answer: to a turn the learner has corrected since (ADR 016), or,
   * with `replyId`, another try at the same words (ADR 043). */
  async function regenerate(turn: Turn, replyId?: string, discardLater = false) {
    if (turn.revision_no === null) return;
    setSending(true);
    setSubmitError(null);
    const { data, error } = await api
      .POST("/api/v1/turns/{turn_id}/regenerate", {
        params: { path: { turn_id: turn.id } },
        body: {
          expected_revision_no: turn.revision_no,
          ...(replyId && { reply_id: replyId }),
          discard_later: discardLater,
        },
      })
      .catch(() => ({ data: undefined, error: undefined }));
    setSending(false);
    if (data) {
      player.stop(); // the old answer may still be playing
      setAutoplayId(null);
      // Going on from an earlier turn (ADR 044): what was said after it is gone.
      if (discardLater) {
        setTurns((current) => current?.filter((t) => t.sequence_no <= turn.sequence_no) ?? null);
        setEdited(null);
      }
      toEnd();
      applyEvents(data, { live: false });
      follow(data.turn.id, true);
    } else {
      setSubmitError(
        errorMessage(error, "Could not get a new reply. Check your connection and try again."),
      );
    }
  }

  /** Deletes one narrated line: an action, an event, a move or how the learner's action went (ADR 045). */
  async function deleteLine(line: Narration) {
    setSubmitError(null);
    const { data, error } = await api
      .DELETE("/api/v1/sessions/{session_id}/scene/narrations", {
        params: {
          path: { session_id: sessionId },
          query: { after_turn_id: line.after_turn_id, kind: line.kind, text: line.text },
        },
      })
      .catch(() => ({ data: undefined, error: undefined }));
    if (data) {
      workspace?.onScene?.(data);
      setAnnouncement("The line was deleted.");
    } else {
      setSubmitError(errorMessage(error, "Could not delete the line. Try again."));
    }
  }

  /** A new reaction instead of the latest, made the same way (ADR 046). The partner may choose to
   * wait this time; then there is none, and the learner goes on. */
  async function regenerateReaction(reaction: Turn) {
    setSending(true);
    setSubmitError(null);
    const { data, error } = await api
      .POST("/api/v1/turns/{turn_id}/reaction/regenerate", {
        params: { path: { turn_id: reaction.id } },
      })
      .catch(() => ({ data: undefined, error: undefined }));
    setSending(false);
    if (data) {
      if (player.currentReply === reaction.id) player.stop();
      setAutoplayId(null);
      setTurns((current) => current?.filter((t) => t.id !== reaction.id) ?? null);
      workspace?.onScene?.(data.scene);
      toEnd();
      if (data.reaction_turn_id) follow(data.reaction_turn_id, true);
      else {
        setAnnouncement("Your partner chose to wait for you this time.");
        setOutcome({ kind: "text", title: "Your partner", text: "Waits for you this time." });
      }
    } else {
      setSubmitError(errorMessage(error, "Could not get a new reaction. Try again."));
    }
  }

  /** Deletes the partner's latest reaction to an action (ADR 045). Already gone counts as done. */
  async function deleteReaction(reaction: Turn) {
    setSending(true);
    setSubmitError(null);
    const { response, error } = await api
      .DELETE("/api/v1/turns/{turn_id}", { params: { path: { turn_id: reaction.id } } })
      .catch(() => ({ response: undefined, error: undefined }));
    setSending(false);
    if (response?.ok || response?.status === 404) {
      if (player.currentReply === reaction.id) player.stop();
      setAutoplayId(null);
      setTurns((current) => current?.filter((t) => t.id !== reaction.id) ?? null);
      setAnnouncement("Your partner's reaction was deleted.");
    } else {
      setSubmitError(errorMessage(error, "Could not delete the reaction. Try again."));
    }
  }

  /** Deletes the partner's latest reply; the learner's turn stays, unanswered (ADR 043). */
  async function deleteReply(reply: Turn) {
    if (!reply.in_reply_to_turn_id) return;
    setSending(true);
    setSubmitError(null);
    const { data, error } = await api
      .DELETE("/api/v1/turns/{turn_id}/reply", {
        params: { path: { turn_id: reply.in_reply_to_turn_id }, query: { reply_id: reply.id } },
      })
      .catch(() => ({ data: undefined, error: undefined }));
    setSending(false);
    if (data) {
      if (player.currentReply === reply.id) player.stop();
      setAutoplayId(null);
      upsert([data.turn], { learnerId: data.turn.id, id: data.reply?.id ?? null });
      setAnnouncement("Your partner's reply was deleted.");
    } else {
      setSubmitError(
        errorMessage(error, "Could not delete the reply. Check your connection and try again."),
      );
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return;
    // A command runs on Enter; Tab completes its name.
    const suggestions = matchingCommands(draft.text);
    const first = suggestions[0];
    if (event.key === "Tab" && first) {
      event.preventDefault();
      setDraft({ ...draft, text: `/${first.name} ` });
      return;
    }
    if (event.key === "Enter" && !event.shiftKey && parseCommand(draft.text)) {
      event.preventDefault();
      void sendText();
      return;
    }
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
  const opening = turns?.length === 1 && turns.every(isOpening);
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
          : opening
            ? "Your partner is about to speak…"
            : "Preparing the spoken reply…";

  const disabledReason =
    sessionStatus === "ended"
      ? "This session has ended."
      : sessionStatus === "paused"
        ? "Paused. Resume the session to continue."
        : pending
          ? opening
            ? "Your partner is about to speak…"
            : "Waiting for the reply…"
          : sending
            ? "Sending…"
            : null;

  const credit = turns?.findLast((t) => t.audio?.credit)?.audio?.credit;
  const scene = workspace?.scene;

  return (
    <section
      ref={panel}
      className={live ? "conversation" : "conversation conversation-ended"}
      aria-labelledby={`${id}-h`}
      // The learner's own click or key press lets the reply play (browser autoplay policy).
      onPointerDownCapture={() => player.unlock()}
      onKeyDownCapture={() => player.unlock()}
    >
      {live && (
        <PartnerStage
          scenario={workspace?.scenario}
          mood={mood}
          feeling={workspace?.feeling}
          avatar={avatar}
          partner={workspace?.partner}
          companion={workspace?.companion}
          setting={workspace?.setting}
          situation={workspace?.situation}
          furigana={furigana}
        >
          {scene}
        </PartnerStage>
      )}

      <div className="transcript">
        {/* Where the conversation is, faintly behind the turns (decorative, hidden from AT). */}
        <div className="transcript-backdrop" data-scenario={workspace?.scenario} aria-hidden="true">
          {workspace?.scenario && (
            <PlaceArt place={workspace.setting?.partner} scenario={workspace.scenario} />
          )}
        </div>
        <div className="transcript-head">
          <h2 id={`${id}-h`}>Conversation</h2>
          {credit && <span className="muted credit">Voice: {credit}</span>}
          <label className="inline-field">
            <input
              type="checkbox"
              checked={furigana}
              onChange={(e) => setFurigana(e.target.checked)}
            />
            <span>Furigana</span>
          </label>
          {beginner && narrations.length > 0 && (
            <label className="inline-field">
              <input
                type="checkbox"
                checked={sceneEnglishOn}
                onChange={(e) => {
                  setSceneEnglish(e.target.checked);
                  window.localStorage.setItem(SCENE_ENGLISH_KEY, e.target.checked ? "1" : "0");
                }}
              />
              <span>Scene in English</span>
            </label>
          )}
        </div>
        {/* Focusable so that the keyboard can scroll it. */}
        <div
          className="transcript-scroll"
          ref={scroller}
          onScroll={onScroll}
          tabIndex={0}
          role="group"
          aria-label="Transcript"
        >
          <div className="transcript-body">
            {!live && scene}
            {loadError && <p role="alert">{loadError}</p>}
            {!turns && !loadError && <p className="muted">Loading the conversation…</p>}
            {turns && turns.length === 0 && (
              <div className="empty-talk">
                <p>No turns yet. Say something in Japanese to start the conversation.</p>
                {live && workspace?.starter && (
                  <>
                    <p className="muted">You could begin with</p>
                    <p className="starter" lang="ja">
                      {workspace.starter.map((piece, i) =>
                        typeof piece === "string" ? (
                          piece
                        ) : furigana ? (
                          <ruby key={i}>
                            {piece[0]}
                            <rt>{piece[1]}</rt>
                          </ruby>
                        ) : (
                          piece[0]
                        ),
                      )}
                    </p>
                  </>
                )}
              </div>
            )}
            {turns && turns.length > 0 && (
              <ol className="turns" aria-label="Conversation turns">
                {turns.map((t) => (
                  <Fragment key={t.id}>
                    <TurnItem
                      turn={t}
                      autoPlay={live && (autoplay || handsFree.on) && autoplayId === t.id}
                      onAutoplay={() => {
                        setPlayingAudioId(t.id);
                        setAutoplayId(null);
                      }}
                      onPlaying={onTurnPlaying}
                      onRetry={() => void retry(t)}
                      notice={
                        (outdated?.id === t.id && (
                          <NewReplyOffer
                            busy={!!pending || sending || handsFree.state === "hearing"}
                            onAccept={() => void regenerate(t)}
                            onKeep={() => setKeptReply(`${t.id}:${t.revision_no}`)}
                          />
                        )) ||
                        (rewindable?.id === t.id && (
                          <RewindOffer
                            later={laterCount}
                            busy={sending || handsFree.state === "hearing"}
                            onAccept={() => void regenerate(t, editedReply?.id, true)}
                            onKeep={() => setEdited(null)}
                          />
                        ))
                      }
                      onTranscript={onTranscript}
                      replyActions={
                        (lastReplyTurn?.id === t.id && repliedTo && (
                          <ReplyActions
                            busy={sending || handsFree.state === "hearing"}
                            onNewReply={() => void regenerate(repliedTo, t.id)}
                            onDelete={() => void deleteReply(t)}
                          />
                        )) ||
                        (lastReaction?.id === t.id && (
                          <ReplyActions
                            what="reaction"
                            busy={sending || handsFree.state === "hearing"}
                            onNewReply={() => void regenerateReaction(t)}
                            onDelete={() => void deleteReaction(t)}
                          />
                        ))
                      }
                      furigana={furigana}
                      workspace={workspace}
                    />
                    {narrations
                      .filter((n) => n.after_turn_id === t.id)
                      .map((n, i) => (
                        <li
                          key={`${n.after_turn_id}-${i}`}
                          className="narration"
                          lang={sceneEnglish && n.en ? "en" : "ja"}
                        >
                          <span>
                            {sceneEnglish && n.en ? (
                              n.en
                            ) : (
                              <RubyText ruby={n.ruby} furigana={furigana} />
                            )}
                          </span>
                          <DeleteLine onDelete={() => void deleteLine(n)} />
                        </li>
                      ))}
                  </Fragment>
                ))}
                {thinking && lastTurn?.speaker === "learner" && (
                  <li className="turn turn-assistant turn-thinking">
                    <span className="turn-speaker">
                      <PartnerName partner={workspace?.partner} />
                      {/* Either may answer (ADR 049). */}
                      {workspace?.companion?.name && (
                        <>
                          {" · "}
                          <PartnerName partner={workspace.companion} />
                        </>
                      )}
                    </span>
                    <ThinkingDots />
                  </li>
                )}
              </ol>
            )}
          </div>
        </div>
        {away && live && (
          <button type="button" className="jump" onClick={toEnd}>
            <ArrowDown aria-hidden="true" size={16} />
            Latest
          </button>
        )}
      </div>
      <p role="status" className="visually-hidden">
        {announcement}
      </p>
      <p
        aria-live="polite"
        className="visually-hidden"
        lang={sceneEnglish && narrations.at(-1)?.en ? "en" : "ja"}
      >
        {(sceneEnglish && narrations.at(-1)?.en) || narrations.at(-1)?.text}
      </p>

      {live ? (
        <div className="dock">
          {workspace?.wrapUp && active && (
            <WrapUpBanner
              onEnd={workspace.wrapUp.onEnd}
              onKeepTalking={workspace.wrapUp.onKeepTalking}
              busy={workspace.wrapUp.busy}
            />
          )}
          {workspace?.move && active && (
            <MoveOffer
              offer={workspace.move.offer}
              onAnswer={workspace.move.onAnswer}
              busy={workspace.move.busy}
              furigana={workspace.furigana}
            />
          )}
          {submitError && <p role="alert">{submitError}</p>}
          {failedVoice && (
            <button type="button" onClick={() => void sendVoice(failedVoice)} disabled={sending}>
              Retry sending the recording
            </button>
          )}
          {outcome && (
            <CommandResult
              outcome={outcome}
              furigana={furigana}
              onUse={(text) => {
                setDraft({ text, ...newIds() });
                setTyping(true);
                setOutcome(null);
              }}
              onClose={() => setOutcome(null)}
            />
          )}
          {typing && menu.length > 0 && (
            <ul className="command-menu" aria-label="Commands">
              {menu.map((c) => (
                <li key={c.name}>
                  <button type="button" onClick={() => setDraft({ ...draft, text: `/${c.name} ` })}>
                    <code>{c.usage}</code> <span className="muted">{c.description}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {typing && (
            <form id={`${id}-typed`} onSubmit={sendText} className="typed">
              <label htmlFor={`${id}-input`} className="visually-hidden">
                Typed reply (text mode)
              </label>
              <textarea
                id={`${id}-input`}
                lang="ja"
                rows={2}
                autoFocus
                maxLength={MAX_CHARS}
                value={draft.text}
                disabled={!active}
                placeholder="日本語で入力 (/ for commands)"
                aria-describedby={`${id}-hint`}
                onChange={(e) => setDraft({ ...draft, text: e.target.value })}
                onKeyDown={onKeyDown}
              />
              <div className="typed-send">
                <button
                  type="submit"
                  className="primary"
                  disabled={
                    !(isCommand ? active && outcome?.kind !== "busy" : canSend) ||
                    draft.text.trim() === ""
                  }
                >
                  {isCommand ? "Run" : sending ? "Sending…" : "Send"}
                </button>
                <span id={`${id}-hint`} className="muted">
                  {isCommand ? "Enter to run" : "Ctrl+Enter (⌘+Enter) to send"}
                </span>
              </div>
            </form>
          )}
          <div className="dock-row">
            <div className="dock-start">
              <button
                type="button"
                className="quiet"
                aria-expanded={typing}
                aria-controls={typing ? `${id}-typed` : undefined}
                onClick={() => setTyping((v) => !v)}
              >
                <Keyboard aria-hidden="true" size={20} />
                <span>{typing ? "Hide typing" : "Type instead"}</span>
              </button>
            </div>
            {mode === "hands-free" ? (
              <HandsFreeControls
                handsFree={handsFree}
                disabled={!active}
                busyText={busyText}
                maxSeconds={MAX_SECONDS}
                onStart={() => setAutoplayId(null)}
              />
            ) : (
              <AudioRecorder
                disabled={!canSend}
                waiting={disabledReason}
                maxSeconds={MAX_SECONDS}
                onRecorded={(recording) => void sendVoice({ recording, ...newIds() })}
                onRecordingChange={setPttRecording}
              />
            )}
            <div className="dock-end">
              {active && (
                <ActionsMenu
                  side="up"
                  onRun={(name, arg) => void runCommand(`/${name} ${arg}`, false)}
                />
              )}
              <Popover
                label="Options"
                side="up"
                icon={<SlidersHorizontal aria-hidden="true" size={20} />}
              >
                {mode === "hands-free" ? (
                  <HandsFreeOptions
                    handsFree={handsFree}
                    thinkingSound={thinkingSound}
                    onThinkingSoundChange={(on) => {
                      setThinkingSound(on);
                      window.localStorage.setItem(THINKING_SOUND_KEY, on ? "1" : "0");
                    }}
                  />
                ) : (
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
                <button
                  type="button"
                  onClick={() => switchMode(mode === "hands-free" ? "push-to-talk" : "hands-free")}
                >
                  {mode === "hands-free" ? "Use push-to-talk instead" : "Use hands-free instead"}
                </button>
              </Popover>
            </div>
          </div>
        </div>
      ) : (
        <div className="dock dock-ended">
          {avatar && <RobotAvatar mood={mood} />}
          <p className="live-state">{busyText}</p>
          <Link href="/practice" className="button primary">
            Start another conversation
          </Link>
        </div>
      )}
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
  notice,
  replyActions,
  furigana,
  workspace,
}: {
  turn: Turn;
  autoPlay: boolean;
  onAutoplay: () => void;
  onPlaying: (turnId: string, playing: boolean) => void;
  onRetry: () => void;
  onTranscript: (transcript: Transcript) => void;
  /** Shown at the end of the turn (the offer of a new reply). */
  notice?: ReactNode;
  /** The latest reply's delete and new-reply buttons (ADR 043). */
  replyActions?: ReactNode;
  furigana: boolean;
  workspace?: WorkspaceLink;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const learner = turn.speaker === "learner";
  const selected = learner && workspace?.selectedTurnId === turn.id;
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

  const audio = turn.audio?.status === "ready" && turn.audio.url && (
    <TurnAudio
      audioRef={audioRef}
      src={turn.audio.url}
      label={
        learner
          ? `Your recording, turn ${turn.sequence_no}`
          : `AI reply audio, turn ${turn.sequence_no}`
      }
      onPlaying={(playing) => onPlaying(turn.id, playing)}
    />
  );

  return (
    <li
      className={`turn turn-${turn.speaker} turn-${turn.status}${turn.by_second ? " turn-second" : ""}${selected ? " turn-selected" : ""}`}
      aria-current={selected ? "true" : undefined}
    >
      <span className="turn-speaker">
        {learner ? (
          "You"
        ) : turn.by_second && workspace?.companion ? (
          <PartnerName partner={workspace.companion} />
        ) : workspace?.group && !workspace.companion ? (
          "Group"
        ) : (
          <PartnerName partner={workspace?.partner} />
        )}
        {transcriptLabel(turn) && <span className="muted"> · {transcriptLabel(turn)}</span>}
      </span>
      {learner && turn.text ? (
        <TranscriptEditor
          turn={turn}
          onChange={onTranscript}
          leading={audio}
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
        (turn.status === "processing" || turn.status === "queued") &&
        (turn.text ? <span className="muted turn-state">Still replying…</span> : <ThinkingDots />)}

      {!(learner && turn.text) && audio}
      {!learner && turn.status === "completed" && turn.text && <TranslateReply turnId={turn.id} />}
      {!learner && replyActions}
      {!learner && turn.status === "completed" && turn.audio?.status === "pending" && (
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
          {learner ? "Not answered" : "Your partner could not begin"}:{" "}
          {turn.error?.message ?? "the reply failed."}{" "}
          {turn.retryable ? (
            <button type="button" onClick={onRetry}>
              Retry
            </button>
          ) : learner ? (
            "You can send another reply."
          ) : (
            "You can begin instead."
          )}
        </span>
      )}
      {learner &&
        turn.text &&
        turn.revision_no !== null &&
        (workspace ? (
          <button
            type="button"
            className={`turn-action feedback-link feedback-${workspace.feedbackTone?.(turn) ?? "waiting"}`}
            aria-pressed={selected}
            onClick={() => workspace.onOpenFeedback(turn.id)}
          >
            <MessageSquareText aria-hidden="true" size={15} />
            {workspace.feedbackLabel(turn)}
          </button>
        ) : (
          <ReplyAnalysis turnId={turn.id} revisionNo={turn.revision_no} text={turn.text} />
        ))}
      {notice}
    </li>
  );
}

/** The partner by name once the learner knows it. */
function PartnerName({ partner }: { partner?: SessionPartner }) {
  return partner?.name ? <span lang="ja">{partner.name}</span> : <>Partner</>;
}

/** Offers a new reply after a correction; the old one stays unless the learner asks. */
function NewReplyOffer({
  busy,
  onAccept,
  onKeep,
}: {
  busy: boolean;
  onAccept: () => void;
  onKeep: () => void;
}) {
  return (
    <div className="new-reply">
      <p role="status">Your partner answered what was here before. Get a new reply?</p>
      <div className="actions">
        <button type="button" className="primary" disabled={busy} onClick={onAccept}>
          <RefreshCw aria-hidden="true" size={15} />
          Get a new reply
        </button>
        <button type="button" onClick={onKeep}>
          Keep this one
        </button>
      </div>
    </div>
  );
}

/** After an edit to an earlier turn: go on from there, deleting what came after (ADR 044). */
function RewindOffer({
  later,
  busy,
  onAccept,
  onKeep,
}: {
  later: number;
  busy: boolean;
  onAccept: () => void;
  onKeep: () => void;
}) {
  return (
    <div className="new-reply">
      <p role="status">
        The conversation went on from what was here before. Go on from your corrected words instead?
        The {later === 1 ? "turn" : `${later} turns`} after this one will be deleted.
      </p>
      <div className="actions">
        <button type="button" className="danger" disabled={busy} onClick={onAccept}>
          <RefreshCw aria-hidden="true" size={15} />
          Go on from here
        </button>
        <button type="button" onClick={onKeep}>
          Keep the conversation
        </button>
      </div>
    </div>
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
