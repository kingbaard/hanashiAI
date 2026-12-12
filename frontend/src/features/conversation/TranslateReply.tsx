"use client";

import { Languages } from "lucide-react";
import { useState } from "react";
import { api, errorMessage } from "@/lib/api/client";

/** An English translation of one AI reply, made when the learner asks (ADR 028). */
export function TranslateReply({ turnId }: { turnId: string }) {
  const [text, setText] = useState<string | null>(null);
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function toggle() {
    if (shown || text) {
      setShown(!shown);
      return;
    }
    setBusy(true);
    setError(null);
    const { data, error } = await api
      .POST("/api/v1/turns/{turn_id}/translation", { params: { path: { turn_id: turnId } } })
      .catch(() => ({ data: undefined, error: undefined }));
    setBusy(false);
    if (data) {
      setText(data.text);
      setShown(true);
    } else setError(errorMessage(error, "The translation could not be made. Try again."));
  }

  return (
    <>
      <button
        type="button"
        className="turn-action"
        aria-expanded={shown}
        disabled={busy}
        onClick={() => void toggle()}
      >
        <Languages aria-hidden="true" size={15} />
        {busy ? "Translating…" : shown ? "Hide English" : "English"}
      </button>
      {shown && text && (
        <p className="turn-translation" lang="en">
          {text}
        </p>
      )}
      {error && (
        <span role="alert" className="turn-state turn-error">
          {error}
        </span>
      )}
    </>
  );
}
