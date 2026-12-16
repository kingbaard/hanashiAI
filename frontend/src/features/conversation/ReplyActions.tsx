"use client";

import { RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";

/** Buttons on the partner's latest reply: try again, or delete it (ADR 043). Deleting asks once,
 * because the reply cannot be brought back. */
/** A delete button for one narrated line (what the partner did, or an event; ADR 045), asking once. */
export function DeleteLine({ onDelete }: { onDelete: () => void }) {
  const [confirming, setConfirming] = useState(false);
  if (confirming) {
    return (
      <span className="reply-confirm" role="group" aria-label="Delete this line?">
        <button
          type="button"
          className="turn-action danger"
          onClick={() => {
            setConfirming(false);
            onDelete();
          }}
        >
          <Trash2 aria-hidden="true" size={15} />
          Delete
        </button>
        <button
          type="button"
          className="turn-action"
          autoFocus
          onClick={() => setConfirming(false)}
        >
          Keep it
        </button>
      </span>
    );
  }
  return (
    <button
      type="button"
      className="turn-action narration-delete"
      aria-label="Delete this line"
      title="Delete this line"
      onClick={() => setConfirming(true)}
    >
      <Trash2 aria-hidden="true" size={14} />
    </button>
  );
}

export function ReplyActions({
  busy,
  onNewReply,
  onDelete,
  what = "reply",
}: {
  busy: boolean;
  /** Omitted: no new reply is offered. */
  onNewReply?: () => void;
  onDelete: () => void;
  /** What is deleted, as the question names it. */
  what?: string;
}) {
  const [confirming, setConfirming] = useState(false);

  if (confirming) {
    return (
      <span className="reply-confirm" role="group" aria-label={`Delete this ${what}?`}>
        <span>Delete this {what}? It cannot be brought back.</span>
        <button
          type="button"
          className="turn-action danger"
          disabled={busy}
          onClick={() => {
            setConfirming(false);
            onDelete();
          }}
        >
          <Trash2 aria-hidden="true" size={15} />
          Delete
        </button>
        {/* Focus lands on the safe choice. */}
        <button
          type="button"
          className="turn-action"
          autoFocus
          onClick={() => setConfirming(false)}
        >
          Keep it
        </button>
      </span>
    );
  }
  return (
    <>
      {onNewReply && (
        <button
          type="button"
          className="turn-action"
          disabled={busy}
          onClick={onNewReply}
          title={
            what === "reaction"
              ? "Your partner reacts again to what happened"
              : "Your partner answers your last turn again"
          }
        >
          <RefreshCw aria-hidden="true" size={15} />
          New reply
        </button>
      )}
      <button
        type="button"
        className="turn-action"
        disabled={busy}
        onClick={() => setConfirming(true)}
      >
        <Trash2 aria-hidden="true" size={15} />
        Delete
      </button>
    </>
  );
}
