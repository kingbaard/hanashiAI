"use client";

import { useState } from "react";
import { api, errorMessage } from "@/lib/api/client";

/** Saves one dictionary sense to a study list (ADR 032); says so, or why it could not. */
export function SaveSense({
  listId,
  listName,
  entryId,
  senseIndex,
  sourceTurnId,
  label,
}: {
  /** What is saved, for screen readers; a dictionary sense by default. */
  label?: string;
  listId: string;
  listName: string;
  entryId: string;
  senseIndex: number;
  sourceTurnId?: string | null;
}) {
  const [state, setState] = useState<"idle" | "saving" | "saved" | string>("idle");
  if (state === "saved")
    return (
      <span className="save-sense saved" role="status">
        Saved to {listName}
      </span>
    );
  return (
    <span className="save-sense">
      <button
        type="button"
        className="link-button"
        disabled={state === "saving"}
        aria-label={`Save ${label ?? `sense ${senseIndex}`} to ${listName}`}
        onClick={async () => {
          setState("saving");
          try {
            const { data, error } = await api.POST("/api/v1/study/items", {
              body: {
                list_id: listId,
                entry_id: entryId,
                sense_index: senseIndex,
                source_turn_id: sourceTurnId ?? null,
              },
            });
            if (data) setState("saved");
            else {
              const code = (error as { error?: { code?: string } } | undefined)?.error?.code;
              setState(code === "already_in_list" ? "saved" : errorMessage(error, "Not saved."));
            }
          } catch {
            setState("Not saved: network error.");
          }
        }}
      >
        Save
      </button>
      {state !== "idle" && state !== "saving" && (
        <span className="error" role="alert">
          {" "}
          {state}
        </span>
      )}
    </span>
  );
}
