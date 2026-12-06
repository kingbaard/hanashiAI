"use client";

import { useEffect, useId, useState } from "react";
import { MicrophoneSelect } from "./MicrophoneSelect";
import { noticeAcknowledged, RecordingNotice } from "./RecordingNotice";
import { PAUSE_OPTIONS, type HandsFree, type HandsFreeFailure } from "./useHandsFree";
import { failureMessage } from "./useRecorder";

function failureText(failure: HandsFreeFailure, maxSeconds: number) {
  return failure === "too_long"
    ? `That turn was longer than ${maxSeconds} seconds and was not sent. Please say it in shorter parts.`
    : failureMessage(failure);
}

/**
 * Start / mute / end controls for hands-free conversation. The microphone state is always shown
 * in text (not colour alone) in a polite live region. Esc ends the conversation.
 */
export function HandsFreeControls({
  handsFree,
  disabled,
  busyText,
  maxSeconds,
  onStart,
  thinkingSound,
  onThinkingSoundChange,
}: {
  handsFree: HandsFree;
  /** The session is not active. */
  disabled: boolean;
  /** Why the microphone is released while suspended ("Thinking…", "Speaking…"), or why the
   * conversation cannot start (session paused or ended). */
  busyText: string;
  maxSeconds: number;
  onStart: () => void;
  /** Play a soft sound when a reply is slow to start. */
  thinkingSound: boolean;
  onThinkingSoundChange: (on: boolean) => void;
}) {
  const id = useId();
  const [showNotice, setShowNotice] = useState(false);
  const { on, state, failure, stop } = handsFree;

  useEffect(() => {
    if (!on) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        void stop();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [on, stop]);

  function begin() {
    setShowNotice(false);
    onStart();
    void handsFree.start();
  }

  const statusText = {
    off: disabled
      ? busyText
      : "Start the conversation, then just speak. Your turn is sent when you pause. Esc ends it.",
    starting: "Starting the microphone…",
    muted: "Microphone muted. Unmute to keep talking.",
    suspended: busyText,
    hearing: "Hearing you…",
    listening: "Listening — speak when you're ready.",
    interruptible: "Speaking… talk to interrupt.",
  }[state];
  const micOpen = state === "listening" || state === "hearing" || state === "interruptible";

  return (
    <div className="recorder stack" role="group" aria-labelledby={`${id}-label`}>
      <span id={`${id}-label`} className="visually-hidden">
        Hands-free conversation
      </span>
      {showNotice && (
        <RecordingNotice
          continueLabel="Continue and start"
          onContinue={begin}
          onCancel={() => setShowNotice(false)}
        />
      )}

      <p className={`live-state live-${state}`} role="status">
        <span aria-hidden="true" className={micOpen ? "mic-dot mic-open" : "mic-dot"} />
        {statusText}
      </p>
      <div className="actions recorder-controls">
        {on ? (
          <>
            <button type="button" aria-pressed={handsFree.muted} onClick={handsFree.toggleMute}>
              {handsFree.muted ? "Unmute" : "Mute"}
            </button>
            <button type="button" onClick={() => void stop()}>
              End conversation
            </button>
          </>
        ) : (
          <button
            type="button"
            className="record primary"
            disabled={disabled}
            onClick={() => (noticeAcknowledged() ? begin() : setShowNotice(true))}
          >
            <span aria-hidden="true" className="record-dot" />
            Start conversation
          </button>
        )}
        <label className="inline-field">
          <span>End my turn after a pause of</span>
          <select
            value={handsFree.pauseMs}
            onChange={(e) => handsFree.setPauseMs(Number(e.target.value))}
          >
            {PAUSE_OPTIONS.map((o) => (
              <option key={o.ms} value={o.ms}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
        {!on && <MicrophoneSelect mic={handsFree.mic} />}
        <label className="inline-field">
          <input
            type="checkbox"
            checked={handsFree.interruptible}
            onChange={(e) => handsFree.setInterruptible(e.target.checked)}
            aria-describedby={`${id}-interrupt-hint`}
          />
          <span>Let me interrupt the AI by speaking</span>
        </label>
        <span id={`${id}-interrupt-hint`} className="muted">
          Headphones work best: with speakers the AI may hear itself.
        </span>
        <label className="inline-field">
          <input
            type="checkbox"
            checked={thinkingSound}
            onChange={(e) => onThinkingSoundChange(e.target.checked)}
          />
          <span>Play a soft sound while the AI is thinking</span>
        </label>
      </div>

      {failure && <p role="alert">{failureText(failure, maxSeconds)}</p>}
    </div>
  );
}
