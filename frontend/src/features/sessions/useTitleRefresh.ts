"use client";

import { useEffect } from "react";
import { api, type Session, type Turn } from "@/lib/api/client";

/** The server makes a title after this many AI replies, again after this many turns (learner and
 * AI), and when the session ends if the conversation grew since; it reads at most `TITLE_MAX_TURNS` turns. */
export const TITLE_AFTER_REPLIES = 2;
export const RETITLE_AFTER_TURNS = 10;
export const TITLE_MAX_TURNS = 30;
const POLL_MS = 3000;
const MAX_POLLS = 40; // two minutes: titles come from the analysis queue

/** Whether a (new) AI-written title is on its way for this session. */
export function titleExpected(session: Session | null, turns: Turn[] | null): boolean {
  if (!session || !turns) return false;
  const replies = turns.filter((t) => t.speaker === "assistant" && t.status === "completed").length;
  if (session.status === "ended") {
    const said = turns.some((t) => t.speaker === "learner" && t.status === "completed");
    // The turns the server titles: completed learner turns and AI replies (also cut-off ones).
    const titled = turns.filter(
      (t) => t.status === "completed" || (t.speaker === "assistant" && t.interruption !== null),
    ).length;
    const covered = session.title?.source_turns ?? 0;
    return said && covered < Math.min(titled, TITLE_MAX_TURNS);
  }
  if (session.title === null) return replies >= TITLE_AFTER_REPLIES;
  const completed = turns.filter((t) => t.status === "completed").length;
  return completed >= RETITLE_AFTER_TURNS && session.title.source_turns < RETITLE_AFTER_TURNS;
}

/** Re-reads the session while a title is expected, so it appears without a reload. */
export function useTitleRefresh(
  sessionId: string,
  expected: boolean,
  onSession: (session: Session) => void,
) {
  useEffect(() => {
    if (!expected) return;
    let polls = 0;
    let cancelled = false;
    const timer = window.setInterval(async () => {
      if (++polls > MAX_POLLS) {
        window.clearInterval(timer);
        return;
      }
      const { data } = await api
        .GET("/api/v1/sessions/{session_id}", { params: { path: { session_id: sessionId } } })
        .catch(() => ({ data: undefined }));
      if (!cancelled && data) onSession(data);
    }, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [sessionId, expected, onSession]);
}
