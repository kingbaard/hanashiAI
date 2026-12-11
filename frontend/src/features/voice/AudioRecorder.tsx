"use client";

import { useEffect, useId, useState } from "react";
import { MicButton } from "./MicButton";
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
  waiting,
  maxSeconds,
  onRecorded,
  onRecordingChange,
}: {
  disabled: boolean;
  /** Why recording is not possible right now, if it is not. */
  waiting?: string | null;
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
      // Already used by something open on the page (a menu, the dictionary, an edit). React listens
      // on the document too, so its stopPropagation cannot keep the event from here.
      if (event.key === "Escape" && !event.defaultPrevented) {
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
    <div className="recorder" aria-labelledby={`${id}-label`} role="group">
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
      {failure && <p role="alert">{failure}</p>}
      <p id={`${id}-hint`} className="live-state">
        {recording
          ? "Recording… speak in Japanese. Esc cancels."
          : (waiting ?? `Record your reply, up to ${maxSeconds} seconds.`)}
      </p>
      <div className="mic-row">
        <MicButton
          look={recording ? "hearing" : "ready"}
          icon={recording ? "send" : "mic"}
          aria-pressed={recording}
          aria-describedby={`${id}-hint`}
          disabled={(disabled && !recording) || recorder.status === "requesting"}
          onClick={() => void toggle()}
        >
          {recording
            ? "Stop and send"
            : recorder.status === "requesting"
              ? "Waiting for microphone…"
              : "Record"}
        </MicButton>
        {recording && (
          <span className="mic-side">
            <span className="record-time" aria-hidden="true">
              {clock(recorder.elapsedMs)} / {clock(maxSeconds * 1000)}
            </span>
            <button
              type="button"
              className="quiet"
              onClick={() => {
                recorder.stop(false);
                setAnnouncement("Recording cancelled.");
              }}
            >
              Cancel
            </button>
          </span>
        )}
      </div>
      {!recording && <MicrophoneSelect mic={recorder.mic} />}
      <p role="status" className="visually-hidden">
        {recording ? "Recording. Speak now; press the button again to send." : announcement}
      </p>
    </div>
  );
}
