"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMicDevices } from "./useMicDevices";
import { classifyMicError, type MicFailure, type Recording } from "./useRecorder";
import { createMicVad, type Vad } from "./vad";
import { encodeWav, VAD_SAMPLE_RATE } from "./wav";

/** Silence that ends a learner's turn. Learners pause mid-sentence, so the default is patient. */
export const PAUSE_OPTIONS = [
  { ms: 800, label: "Short (0.8 s)" },
  { ms: 1200, label: "Normal (1.2 s)" },
  { ms: 2000, label: "Long (2 s)" },
] as const;
export const DEFAULT_PAUSE_MS = 1200;
const PAUSE_KEY = "hanashi.pause-ms";
const BARGE_IN_KEY = "hanashi.barge-in";

export type HandsFreeState =
  | "off"
  | "starting"
  | "muted"
  | "suspended"
  | "hearing"
  | "listening"
  /** The AI is speaking and the learner may talk over it (barge-in, ADR 005 slice 3). */
  | "interruptible";

/** While the AI speaks: speech may have started (duck it), is confirmed (stop it), or was not
 * speech after all / produced no utterance (restore it). */
export type BargeInHandlers = {
  onMaybe: () => void;
  onConfirmed: () => void;
  onCancelled: () => void;
};
export type HandsFreeFailure = MicFailure | "too_long";

function storedPauseMs() {
  const stored = Number(window.localStorage.getItem(PAUSE_KEY));
  return PAUSE_OPTIONS.some((o) => o.ms === stored) ? stored : DEFAULT_PAUSE_MS;
}

/**
 * Hands-free turn-taking (ADR 005, slices 1 and 3). While on, speech is detected only when the
 * learner may speak: not while muted or `suspended` (a turn is being sent or answered), and while
 * `aiSpeaking` only if barge-in is enabled; detection is then stricter and speech is reported
 * through `bargeIn` before it becomes the next utterance. The microphone device stays open between
 * turns (not listened to) and is released only when muted or turned off (ADR 005 amendment,
 * 2026-12-07: reopening it each turn made Bluetooth headsets drop the start of replies).
 * Each detected utterance is handed to `onUtterance` as a WAV recording.
 */
export function useHandsFree({
  suspended,
  aiSpeaking = false,
  maxMs,
  onUtterance,
  bargeIn,
}: {
  suspended: boolean;
  aiSpeaking?: boolean;
  maxMs: number;
  onUtterance: (recording: Recording) => void;
  bargeIn?: BargeInHandlers;
}) {
  const [on, setOn] = useState(false);
  const [starting, setStarting] = useState(false);
  const [muted, setMuted] = useState(false);
  const [hearing, setHearing] = useState(false);
  const [failure, setFailure] = useState<HandsFreeFailure | null>(null);
  const [pauseMs, setPauseMsState] = useState(() =>
    typeof window === "undefined" ? DEFAULT_PAUSE_MS : storedPauseMs(),
  );
  const [interruptible, setInterruptibleState] = useState(
    () => typeof window === "undefined" || window.localStorage.getItem(BARGE_IN_KEY) !== "0",
  );
  const mic = useMicDevices();
  const refreshDevices = mic.refresh;

  const vadRef = useRef<Vad | null>(null);
  const contextRef = useRef<AudioContext | null>(null);
  const queue = useRef<Promise<void>>(Promise.resolve());
  const listenRef = useRef(false);
  const mutedRef = useRef(false);
  const onUtteranceRef = useRef(onUtterance);
  const maxMsRef = useRef(maxMs);
  const bargeInRef = useRef<BargeInHandlers | undefined>(undefined);
  const speakingRef = useRef(false);
  // Speech over the AI that was confirmed as barge-in: its end becomes the next utterance.
  const bargingRef = useRef(false);
  const overAi = aiSpeaking && interruptible;
  useEffect(() => {
    onUtteranceRef.current = onUtterance;
    maxMsRef.current = maxMs;
    bargeInRef.current = bargeIn;
    speakingRef.current = overAi;
    vadRef.current?.setStrict(overAi);
  }, [onUtterance, maxMs, bargeIn, overAi]);

  const listen = on && !starting && !muted && !suspended && (!aiSpeaking || interruptible);

  const stop = useCallback(async () => {
    listenRef.current = false;
    const vad = vadRef.current;
    const context = contextRef.current;
    vadRef.current = null;
    contextRef.current = null;
    setOn(false);
    setStarting(false);
    setMuted(false);
    setHearing(false);
    await queue.current;
    await vad?.destroy();
    await context?.close().catch(() => undefined);
  }, []);

  // Open or release the microphone to match `listen`. Operations are serialized and always
  // apply the latest wanted state, so quick toggles cannot leave the microphone open.
  useEffect(() => {
    listenRef.current = listen;
    mutedRef.current = muted;
    const vad = vadRef.current;
    if (!vad) return;
    queue.current = queue.current
      .then(async () => {
        if (vadRef.current !== vad) return;
        if (listenRef.current) {
          await vad.start();
          void refreshDevices(); // device labels are available once permission is granted
        } else {
          // Speech in progress is discarded; the device is released only when muted.
          await vad.pause({ release: mutedRef.current });
          setHearing(false);
        }
      })
      .catch((error: unknown) => {
        setFailure(classifyMicError(error));
        void stop();
      });
  }, [listen, muted, refreshDevices, stop]);

  useEffect(
    () => () => {
      void stop();
    },
    [stop],
  );

  const start = useCallback(async () => {
    setFailure(null);
    if (
      !navigator.mediaDevices?.getUserMedia ||
      typeof AudioContext === "undefined" ||
      typeof AudioWorkletNode === "undefined"
    ) {
      setFailure("unsupported");
      return;
    }
    const context = new AudioContext(); // created during the click, so the browser lets it run
    contextRef.current = context;
    setOn(true);
    setStarting(true);
    setMuted(false);
    try {
      const vad = await createMicVad({
        audioContext: context,
        deviceId: mic.deviceId,
        pauseMs,
        onSpeechMaybe: () => {
          if (speakingRef.current) bargeInRef.current?.onMaybe();
        },
        onSpeechStart: () => {
          setHearing(true);
          if (speakingRef.current) {
            bargingRef.current = true;
            bargeInRef.current?.onConfirmed();
          }
        },
        onMisfire: () => {
          setHearing(false);
          if (speakingRef.current || bargingRef.current) bargeInRef.current?.onCancelled();
          bargingRef.current = false;
        },
        onSpeechEnd: (audio) => {
          setHearing(false);
          const barging = bargingRef.current;
          bargingRef.current = false;
          if (!listenRef.current) {
            if (barging) bargeInRef.current?.onCancelled();
            return; // arrived while being paused
          }
          const durationMs = Math.round((audio.length / VAD_SAMPLE_RATE) * 1000);
          if (durationMs > maxMsRef.current) {
            setFailure("too_long");
            if (barging) bargeInRef.current?.onCancelled();
            return;
          }
          setFailure(null);
          onUtteranceRef.current({ blob: encodeWav(audio), mimeType: "audio/wav", durationMs });
        },
      });
      if (contextRef.current !== context) {
        await vad.destroy(); // ended while loading
        return;
      }
      vadRef.current = vad;
      vad.setStrict(speakingRef.current);
      setStarting(false);
    } catch {
      setFailure("error");
      await stop();
    }
  }, [mic.deviceId, pauseMs, stop]);

  const setInterruptible = useCallback((value: boolean) => {
    setInterruptibleState(value);
    window.localStorage.setItem(BARGE_IN_KEY, value ? "1" : "0");
  }, []);

  const setPauseMs = useCallback((ms: number) => {
    setPauseMsState(ms);
    window.localStorage.setItem(PAUSE_KEY, String(ms));
    vadRef.current?.setPauseMs(ms);
  }, []);

  const state: HandsFreeState = !on
    ? "off"
    : starting
      ? "starting"
      : muted
        ? "muted"
        : suspended || (aiSpeaking && !interruptible)
          ? "suspended"
          : hearing
            ? "hearing"
            : aiSpeaking
              ? "interruptible"
              : "listening";

  return {
    on,
    state,
    failure,
    muted,
    pauseMs,
    interruptible,
    mic,
    start,
    stop,
    setPauseMs,
    setInterruptible,
    toggleMute: () => setMuted((m) => !m),
  };
}

export type HandsFree = ReturnType<typeof useHandsFree>;
