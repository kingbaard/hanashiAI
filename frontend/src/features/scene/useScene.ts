"use client";

import { useEffect, useState } from "react";
import { api, type SessionScene, type Turn } from "@/lib/api/client";

const POLL_MS = 1000;
const MAX_POLLS = 20; // the manager takes about a second; give up quietly after this

/** The AI reply the scene should catch up with: the last completed one. */
export function lastReplyId(turns: Turn[] | null): string | null {
  const reply = (turns ?? [])
    .filter((t) => t.speaker === "assistant" && t.status === "completed")
    .at(-1);
  return reply?.id ?? null;
}

/**
 * The session's scene (ADR 009). Fetched when the page opens and after each AI reply, then
 * polled until the scene manager has recorded that reply (or gives up), and while the session's
 * objectives are still being written (ADR 011). A failed manager only leaves the previous scene
 * in place.
 */
export function useScene(sessionId: string, turns: Turn[] | null, active: boolean) {
  const [scene, setScene] = useState<SessionScene | null>(null);
  const target = lastReplyId(turns);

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
        (!target || data?.source_turn_id === target) && data?.objectives?.state !== "pending";
      if (active && !caughtUp && ++polls < MAX_POLLS) timer = setTimeout(load, POLL_MS);
    }
    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [sessionId, target, active]);

  return scene;
}
