"use client";

import { useId } from "react";

export const NOTICE_KEY = "hanashi.recording-notice-v1";

export function noticeAcknowledged() {
  return window.localStorage.getItem(NOTICE_KEY) === "1";
}

/** FR-101: shown once before the first recording, whichever mode starts it. */
export function RecordingNotice({
  continueLabel,
  onContinue,
  onCancel,
}: {
  continueLabel: string;
  onContinue: () => void;
  onCancel: () => void;
}) {
  const id = useId();
  return (
    <div className="notice" role="note" aria-labelledby={id}>
      <p id={id}>
        <strong>Before your first recording:</strong> your browser will ask for microphone access.
        Recordings are stored on this hanashiAI server and sent to its configured speech-recognition
        service to produce a transcript; the reply is spoken by its text-to-speech service. Nothing
        is assessed for pronunciation.
      </p>
      <div className="actions">
        <button
          type="button"
          className="primary"
          onClick={() => {
            window.localStorage.setItem(NOTICE_KEY, "1");
            onContinue();
          }}
        >
          {continueLabel}
        </button>
        <button type="button" onClick={onCancel}>
          Not now
        </button>
      </div>
    </div>
  );
}
