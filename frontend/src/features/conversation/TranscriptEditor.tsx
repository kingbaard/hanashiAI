"use client";

import { Check, Pencil, Undo2 } from "lucide-react";
import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api, errorMessage, type Transcript, type Turn } from "@/lib/api/client";

const MAX_CHARS = 500;

type Body =
  | { action: "edit"; expected_revision_no: number; text: string }
  | { action: "confirm"; expected_revision_no: number }
  | { action: "revert"; expected_revision_no: number; revert_to_revision_no: number };

/** What the transcript label says about where the current text came from. */
export function transcriptLabel(turn: Turn): string | null {
  if (turn.speaker !== "learner" || !turn.text) return null;
  if (turn.input_mode !== "voice") return null; // typed: the learner's own words
  if (!turn.confirmed) return "transcript (speech recognition, unconfirmed)";
  return (turn.revision_no ?? 1) > 1 ? "transcript (corrected by you)" : "transcript (confirmed)";
}

/**
 * A learner turn's text with "I said this" corrections (M4; FR-020–022): edit, confirm and
 * revert to the original speech recognition. Corrections fix what was misheard; they are not
 * grammar fixes, which come from the analysis. Every change names the revision it was based on;
 * if the transcript changed elsewhere, the latest version is loaded and the draft is kept.
 */
export function TranscriptEditor({
  turn,
  onChange,
  display,
  leading,
}: {
  turn: Turn;
  onChange: (transcript: Transcript) => void;
  /** How the current text is shown when not editing (e.g. with furigana); plain by default. */
  display?: ReactNode;
  /** Shown first in the row of actions (e.g. replay). */
  leading?: ReactNode;
}) {
  const id = useId();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const text = turn.text ?? "";
  const revision = turn.revision_no ?? 1;
  const original = turn.original_text;
  const changed = original !== null && original !== text;

  async function send(body: Body): Promise<boolean> {
    setSaving(true);
    setError(null);
    try {
      const {
        data,
        error: failure,
        response,
      } = await api.PATCH("/api/v1/turns/{turn_id}/transcript", {
        params: { path: { turn_id: turn.id } },
        body,
      });
      if (data) {
        onChange(data);
        return true;
      }
      if (response.status === 409 && errorCode(failure) === "revision_conflict") {
        const latest = await api
          .GET("/api/v1/turns/{turn_id}/transcript", { params: { path: { turn_id: turn.id } } })
          .catch(() => ({ data: undefined }));
        if (latest.data) onChange(latest.data);
        setError(
          "This transcript was changed in another tab or window. The latest version is shown; your text is kept so you can save it again.",
        );
      } else {
        setError(errorMessage(failure, "Could not save the transcript."));
      }
      return false;
    } catch {
      setError("Network error: the transcript was not saved. Try again.");
      return false;
    } finally {
      setSaving(false);
    }
  }

  function startEditing() {
    setDraft(text);
    setError(null);
    setEditing(true);
  }

  function stopEditing() {
    setEditing(false);
    // Keep focus predictable after saving or cancelling (TDD §8).
    requestAnimationFrame(() => editButton.current?.focus());
  }

  async function save() {
    const value = draft.trim();
    if (!value || saving) return;
    if (await send({ action: "edit", expected_revision_no: revision, text: value })) stopEditing();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return; // Enter/Esc belong to the Japanese IME
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation(); // Esc here cancels the edit; it must not end the conversation
      stopEditing();
    } else if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      void save();
    }
  }

  if (editing) {
    return (
      <div className="transcript-editor stack">
        <label className="field" htmlFor={`${id}-text`}>
          <span>What you actually said</span>
        </label>
        <textarea
          id={`${id}-text`}
          lang="ja"
          rows={2}
          maxLength={MAX_CHARS}
          value={draft}
          autoFocus
          aria-describedby={`${id}-hint`}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
        />
        <span id={`${id}-hint`} className="muted turn-state">
          Fix words speech recognition misheard; don&apos;t fix your grammar here, feedback handles
          that. Ctrl+Enter (⌘+Enter) saves, Esc cancels.
        </span>
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button
            type="button"
            className="primary"
            disabled={saving || draft.trim() === ""}
            onClick={() => void save()}
          >
            {saving ? "Saving…" : "Save"}
          </button>
          <button type="button" onClick={stopEditing} disabled={saving}>
            Cancel
          </button>
        </div>
      </div>
    );
  }

  return (
    <>
      {display ?? (
        <p className="turn-text" lang="ja">
          {text}
        </p>
      )}
      {changed && (
        <p className="muted turn-state">
          Speech recognition heard: <span lang="ja">{original}</span>
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="transcript-actions">
        {leading}
        <button
          type="button"
          className="turn-action"
          aria-label="Edit transcript"
          ref={editButton}
          onClick={startEditing}
        >
          <Pencil aria-hidden="true" size={14} />
          Edit
        </button>
        {turn.input_mode === "voice" && !turn.confirmed && (
          <button
            type="button"
            className="turn-action"
            aria-label="Confirm transcript"
            title="This is what I said"
            disabled={saving}
            onClick={() => void send({ action: "confirm", expected_revision_no: revision })}
          >
            <Check aria-hidden="true" size={15} />
            Confirm
          </button>
        )}
        {changed && (
          <button
            type="button"
            className="turn-action"
            disabled={saving}
            onClick={() =>
              void send({
                action: "revert",
                expected_revision_no: revision,
                revert_to_revision_no: 1,
              })
            }
          >
            <Undo2 aria-hidden="true" size={15} />
            Revert to what was heard
          </button>
        )}
      </div>
    </>
  );
}

function errorCode(error: unknown): string | undefined {
  return (error as { error?: { code?: string } } | undefined)?.error?.code;
}
