"use client";

import { useEffect, useId, useState } from "react";
import { MicrophoneSelect } from "./MicrophoneSelect";
import { noticeAcknowledged, RecordingNotice } from "./RecordingNotice";
import { failureMessage, useRecorder, type Recording } from "./useRecorder";

function clock(ms: number) {
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/**
 * Record → stop & send. Keyboard: the record button works with Space/Enter; Esc cancels a
 * recording in progress. Mic state is conveyed by the button label, aria-pressed and a
 * polite status message, not by colour alone.
 */
export function AudioRecorder({
  disabled,
  maxSeconds,
  onRecorded,
  onRecordingChange,
}: {
  disabled: boolean;
  maxSeconds: number;
  onRecorded: (recording: Recording) => void;
  /** Told when recording starts and stops (the avatar listens). */
  onRecordingChange?: (recording: boolean) => void;
}) {
  const id = useId();
  const [announcement, setAnnouncement] = useState("");
  const [showNotice, setShowNotice] = useState(false);
  const recorder = useRecorder({
    maxMs: maxSeconds * 1000,
    onRecorded: (recording) => {
      setAnnouncement("Recording stopped. Sending…");
      onRecorded(recording);
    },
  });
  const recording = recorder.status === "recording";
  const failure = failureMessage(recorder.status);

  useEffect(() => {
    onRecordingChange?.(recording);
  }, [recording, onRecordingChange]);

  useEffect(() => {
    if (!recording) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        recorder.stop(false);
        setAnnouncement("Recording cancelled.");
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [recording, recorder]);

  async function begin() {
    setShowNotice(false);
    await recorder.start();
  }

  async function toggle() {
    if (recording) {
      recorder.stop(true);
      return;
    }
    if (!noticeAcknowledged()) {
      setShowNotice(true);
      return;
    }
    setAnnouncement("");
    await begin();
  }

  return (
    <div className="recorder stack" aria-labelledby={`${id}-label`} role="group">
      <span id={`${id}-label`} className="visually-hidden">
        Voice reply
      </span>

      {showNotice && (
        <RecordingNotice
          continueLabel="Continue and record"
          onContinue={() => void begin()}
          onCancel={() => setShowNotice(false)}
        />
      )}

      <div className="actions recorder-controls">
        <button
          type="button"
          className={recording ? "record recording" : "record primary"}
          aria-pressed={recording}
          aria-describedby={`${id}-hint`}
          disabled={(disabled && !recording) || recorder.status === "requesting"}
          onClick={() => void toggle()}
        >
          <span aria-hidden="true" className="record-dot" />
          {recording
            ? "Stop and send"
            : recorder.status === "requesting"
              ? "Waiting for microphone…"
              : "Record"}
        </button>
        {recording && (
          <>
            <button
              type="button"
              onClick={() => {
                recorder.stop(false);
                setAnnouncement("Recording cancelled.");
              }}
            >
              Cancel
            </button>
            <span className="record-time" aria-hidden="true">
              {clock(recorder.elapsedMs)} / {clock(maxSeconds * 1000)}
            </span>
          </>
        )}
        {!recording && <MicrophoneSelect mic={recorder.mic} />}
      </div>
      <p id={`${id}-hint`} className="muted">
        Speak in Japanese for up to {maxSeconds} seconds. Esc cancels a recording.
      </p>
      {failure && <p role="alert">{failure}</p>}
      <p role="status" className="visually-hidden">
        {recording ? "Recording. Speak now; press the button again to send." : announcement}
      </p>
    </div>
  );
}
