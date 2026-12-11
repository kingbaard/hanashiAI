"use client";

import { useEffect, useState } from "react";
import { api, type SessionScene, type Turn } from "@/lib/api/client";

const POLL_MS = 1000;
const MAX_POLLS = 20; // the manager takes about a second; give up quietly after this

/** The AI reply the scene should catch up with: the last completed one. */
export function lastReplyId(turns: Turn[] | null): string | null {
  return lastReply(turns)?.id ?? null;
}

function lastReply(turns: Turn[] | null): Turn | undefined {
  return turns?.findLast((t) => t.speaker === "assistant" && t.status === "completed");
}

/**
 * The session's scene (ADR 009). Fetched when the page opens and after each AI reply, then
 * polled until the scene manager has recorded that reply (or gives up), and while the starting
 * place or the session's objectives are still being worked out (ADR 022, 011). A failed manager only leaves the previous scene
 * in place.
 */
export function useScene(sessionId: string, turns: Turn[] | null, active: boolean) {
  const [scene, setScene] = useState<SessionScene | null>(null);
  const target = lastReplyId(turns);
  // The partner's opening line (ADR 018) is not recorded: nothing to wait for after it.
  const recorded = lastReply(turns)?.sequence_no !== 1;

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let polls = 0;
    async function load() {
      const { data } = await api.GET("/api/v1/sessions/{session_id}/scene", {
        params: { path: { session_id: sessionId } },
      });
      if (cancelled) return;
      if (data) setScene(data);
      const caughtUp =
        (!target || !recorded || data?.source_turn_id === target) &&
        // At the start, the place may still be being read from the learner's own scene (ADR 022).
        (target || !data || data.version === null || data.setting) &&
        data?.objectives?.state !== "pending";
      if (active && !caughtUp && ++polls < MAX_POLLS) timer = setTimeout(load, POLL_MS);
    }
    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [sessionId, target, recorded, active]);

  return [scene, setScene] as const;
}
