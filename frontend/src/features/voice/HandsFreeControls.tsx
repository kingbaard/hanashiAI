"use client";

import { useEffect, useId, useState } from "react";
import { PhoneOff } from "lucide-react";
import { MicButton, type MicLook } from "./MicButton";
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
 * in text (not colour alone) in a polite live region. Esc stops it.
 */
export function HandsFreeControls({
  handsFree,
  disabled,
  busyText,
  maxSeconds,
  onStart,
}: {
  handsFree: HandsFree;
  /** The session is not active. */
  disabled: boolean;
  /** Why the microphone is released while suspended ("Thinking…", "Speaking…"), or why the
   * conversation cannot start (session paused or ended). */
  busyText: string;
  maxSeconds: number;
  onStart: () => void;
}) {
  const id = useId();
  const [showNotice, setShowNotice] = useState(false);
  const { on, state, failure, stop } = handsFree;

  useEffect(() => {
    if (!on) return;
    function onKey(event: KeyboardEvent) {
      // Already used by something open on the page (a menu, the dictionary, an edit). React listens
      // on the document too, so its stopPropagation cannot keep the event from here.
      if (event.key === "Escape" && !event.defaultPrevented) {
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
    off: disabled ? busyText : "Press start, then just speak. Your turn is sent when you pause.",
    starting: "Starting the microphone…",
    muted: "Microphone muted. Unmute to keep talking.",
    suspended: busyText,
    hearing: "Hearing you…",
    listening: "Listening — speak when you're ready.",
    interruptible: "Speaking… talk to interrupt.",
  }[state];
  const look: MicLook =
    state === "off"
      ? "ready"
      : state === "muted"
        ? "muted"
        : state === "hearing"
          ? "hearing"
          : state === "listening" || state === "interruptible"
            ? "live"
            : "waiting";

  return (
    <div className="recorder" role="group" aria-labelledby={`${id}-label`}>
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
      {failure && <p role="alert">{failureText(failure, maxSeconds)}</p>}
      <p className={`live-state live-${state}`} role="status">
        {statusText}
      </p>
      <div className="mic-row">
        {on ? (
          <>
            <MicButton
              look={look}
              icon={handsFree.muted ? "mic-off" : "mic"}
              aria-pressed={handsFree.muted}
              onClick={handsFree.toggleMute}
            >
              {handsFree.muted ? "Unmute" : "Mute"}
            </MicButton>
            <button
              type="button"
              className="quiet mic-side"
              aria-label="Stop conversation"
              onClick={() => void stop()}
            >
              <PhoneOff aria-hidden="true" size={18} />
              Stop
            </button>
          </>
        ) : (
          <MicButton
            look="ready"
            disabled={disabled}
            onClick={() => (noticeAcknowledged() ? begin() : setShowNotice(true))}
          >
            Start conversation
          </MicButton>
        )}
      </div>
    </div>
  );
}

/** Choices that rarely change, kept out of the way under "Options". */
export function HandsFreeOptions({
  handsFree,
  thinkingSound,
  onThinkingSoundChange,
}: {
  handsFree: HandsFree;
  /** Play a soft sound when a reply is slow to start. */
  thinkingSound: boolean;
  onThinkingSoundChange: (on: boolean) => void;
}) {
  const id = useId();
  return (
    <>
      <label className="option-field">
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
      {!handsFree.on && <MicrophoneSelect mic={handsFree.mic} />}
      <div>
        <label className="inline-field">
          <input
            type="checkbox"
            checked={handsFree.interruptible}
            onChange={(e) => handsFree.setInterruptible(e.target.checked)}
            aria-describedby={`${id}-interrupt-hint`}
          />
          <span>Let me interrupt the AI by speaking</span>
        </label>
        <span id={`${id}-interrupt-hint`} className="option-note">
          Headphones work best: with speakers the AI may hear itself.
        </span>
      </div>
      <label className="inline-field">
        <input
          type="checkbox"
          checked={thinkingSound}
          onChange={(e) => onThinkingSoundChange(e.target.checked)}
        />
        <span>Play a soft sound while the AI is thinking</span>
      </label>
    </>
  );
}
