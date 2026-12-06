"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useMicDevices } from "./useMicDevices";

/** Preferred containers: Chrome/Edge record WebM/Opus, Firefox Ogg/Opus; MP4 as a fallback. */
export const MIME_CANDIDATES = [
  "audio/webm;codecs=opus",
  "audio/ogg;codecs=opus",
  "audio/webm",
  "audio/ogg",
  "audio/mp4",
] as const;

export function pickMimeType(): string | null {
  if (typeof MediaRecorder === "undefined") return null;
  return MIME_CANDIDATES.find((type) => MediaRecorder.isTypeSupported(type)) ?? null;
}

export type RecorderStatus =
  "idle" | "requesting" | "recording" | "denied" | "no_device" | "unsupported" | "error";

export type Recording = { blob: Blob; mimeType: string; durationMs: number };

export type MicFailure = Exclude<RecorderStatus, "idle" | "requesting" | "recording">;

const FAILURE_MESSAGES: Record<MicFailure, string> = {
  denied:
    "Microphone access was denied. Allow the microphone for this site in your browser's address-bar or site settings, then press the record button again.",
  no_device: "No microphone was found. Connect a microphone or headset and try again.",
  unsupported: "This browser cannot record audio. Use current Chrome, Firefox or Edge.",
  error: "The microphone could not be started. Close other apps using it and try again.",
};

export function failureMessage(status: RecorderStatus): string | null {
  return status in FAILURE_MESSAGES
    ? FAILURE_MESSAGES[status as keyof typeof FAILURE_MESSAGES]
    : null;
}

/** Maps a getUserMedia error to a failure the learner can act on. */
export function classifyMicError(error: unknown): MicFailure {
  const name = (error as { name?: string })?.name;
  if (name === "NotAllowedError" || name === "SecurityError") return "denied";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "no_device";
  return "error";
}

/**
 * Microphone capture with MediaRecorder. Nothing is requested until the learner presses
 * record; tracks are released as soon as recording stops so the browser's mic indicator
 * turns off.
 */
export function useRecorder({
  maxMs,
  onRecorded,
}: {
  maxMs: number;
  onRecorded: (recording: Recording) => void;
}) {
  const [status, setStatus] = useState<RecorderStatus>("idle");
  const [elapsedMs, setElapsedMs] = useState(0);
  const mic = useMicDevices();
  const { deviceId, refresh: refreshDevices } = mic;
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const sendRef = useRef(true);
  const onRecordedRef = useRef(onRecorded);
  useEffect(() => {
    onRecordedRef.current = onRecorded;
  }, [onRecorded]);

  const releaseStream = useCallback(() => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }, []);

  useEffect(() => releaseStream, [releaseStream]);

  const stop = useCallback((send = true) => {
    sendRef.current = send;
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
  }, []);

  const start = useCallback(async () => {
    const mimeType = pickMimeType();
    if (!navigator.mediaDevices?.getUserMedia || mimeType === null) {
      setStatus("unsupported");
      return;
    }
    setStatus("requesting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
          echoCancellation: true,
          noiseSuppression: true,
        },
      });
    } catch (error) {
      setStatus(classifyMicError(error));
      return;
    }
    streamRef.current = stream;
    void refreshDevices(); // labels become available once permission is granted

    const chunks: Blob[] = [];
    const recorder = new MediaRecorder(stream, { mimeType });
    recorderRef.current = recorder;
    const startedAt = Date.now();
    sendRef.current = true;
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    recorder.onstop = () => {
      const durationMs = Date.now() - startedAt;
      releaseStream();
      recorderRef.current = null;
      setStatus("idle");
      setElapsedMs(0);
      if (sendRef.current && chunks.length > 0) {
        const type = recorder.mimeType || mimeType;
        onRecordedRef.current({ blob: new Blob(chunks, { type }), mimeType: type, durationMs });
      }
    };
    recorder.onerror = () => {
      releaseStream();
      recorderRef.current = null;
      setStatus("error");
    };
    recorder.start(250);
    setElapsedMs(0);
    setStatus("recording");
    timerRef.current = setInterval(() => {
      const elapsed = Date.now() - startedAt;
      setElapsedMs(elapsed);
      if (elapsed >= maxMs) stop(true); // hard limit, matches the server's MAX_TURN_SECONDS
    }, 200);
  }, [deviceId, maxMs, refreshDevices, releaseStream, stop]);

  return { status, elapsedMs, mic, start, stop };
}
