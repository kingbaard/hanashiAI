"use client";

import { RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";

/** Buttons on the partner's latest reply: try again, or delete it (ADR 043). Deleting asks once,
 * because the reply cannot be brought back. */
export function ReplyActions({
  busy,
  onNewReply,
  onDelete,
}: {
  busy: boolean;
  onNewReply: () => void;
  onDelete: () => void;
}) {
  const [confirming, setConfirming] = useState(false);

  if (confirming) {
    return (
      <span className="reply-confirm" role="group" aria-label="Delete this reply?">
        <span>Delete this reply? It cannot be brought back.</span>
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
      <button
        type="button"
        className="turn-action"
        disabled={busy}
        onClick={onNewReply}
        title="Your partner answers your last turn again"
      >
        <RefreshCw aria-hidden="true" size={15} />
        New reply
      </button>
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
