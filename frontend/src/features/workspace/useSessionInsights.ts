"use client";

import { useEffect, useState } from "react";
import {
  api,
  type SessionGrammar,
  type SessionSummary,
  type SessionVocabulary,
  type TurnAnalysis,
} from "@/lib/api/client";
import type { Reply } from "./aggregate";

const POLL_MS = 3000;
const MAX_POLLS = 60;

export type Loaded<T> = { key: string; data: T | null; error: boolean };

/** A signature of the replies' current text: any new reply or edit changes it. */
export function repliesKey(replies: Reply[]): string {
  return replies.map((r) => `${r.turn.id}:${r.turn.revision_no}`).join(",");
}

/**
 * Every reply's analysis for the session (M7), polled while any is still being made. Results
 * are matched to the replies' current revisions by the caller (``isCurrent``).
 */
export function useSessionAnalyses(
  sessionId: string,
  replies: Reply[],
  pollMs = POLL_MS,
): Map<string, TurnAnalysis> {
  const key = repliesKey(replies);
  const [analyses, setAnalyses] = useState<Map<string, TurnAnalysis>>(() => new Map());

  useEffect(() => {
    if (!key) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let polls = 0;
    async function load() {
      const { data } = await api
        .GET("/api/v1/sessions/{session_id}/analyses", {
          params: { path: { session_id: sessionId } },
        })
        .catch(() => ({ data: undefined }));
      if (cancelled) return;
      polls += 1;
      if (data) setAnalyses(new Map(data.replies.map((a) => [a.turn_id, a])));
      const waiting =
        !data || data.replies.some((a) => a.state === "pending" || a.state === "stale");
      if (waiting && polls < MAX_POLLS) timer = setTimeout(() => void load(), pollMs);
    }
    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [sessionId, key, pollMs]);

  return analyses;
}

const VIEWS = {
  vocabulary: "/api/v1/sessions/{session_id}/vocabulary",
  grammar: "/api/v1/sessions/{session_id}/grammar",
} as const;

type ViewData = { vocabulary: SessionVocabulary; grammar: SessionGrammar };

/** Vocabulary or grammar of the session, loaded when first shown and again after any edit. */
export function useSessionView<V extends keyof ViewData>(
  view: V,
  sessionId: string,
  replies: Reply[],
  enabled: boolean,
): { data: ViewData[V] | null; loading: boolean; error: boolean } {
  const key = repliesKey(replies);
  const [loaded, setLoaded] = useState<Loaded<ViewData[V]> | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    const params = { params: { path: { session_id: sessionId } } };
    const request =
      view === "vocabulary" ? api.GET(VIEWS.vocabulary, params) : api.GET(VIEWS.grammar, params);
    request
      .then(({ data }) => {
        if (!cancelled)
          setLoaded({ key, data: (data as ViewData[V] | undefined) ?? null, error: !data });
      })
      .catch(() => !cancelled && setLoaded({ key, data: null, error: true }));
    return () => {
      cancelled = true;
    };
  }, [view, sessionId, key, enabled]);

  // Older results stay visible while the new ones load; spans are filtered by revision anyway.
  return {
    data: loaded?.data ?? null,
    loading: loaded?.key !== key,
    error: loaded?.key === key && loaded.error,
  };
}

/**
 * The conversation summary of an ended session (M8), polled while it is being made or updated.
 * Reloaded when a reply changes (``replies`` key). Never fetched before the session ends.
 */
export function useSessionSummary(
  sessionId: string,
  ended: boolean,
  replies: Reply[],
  pollMs = POLL_MS,
): { summary: SessionSummary | null; error: boolean; retry: () => Promise<void> } {
  const key = repliesKey(replies);
  const [loaded, setLoaded] = useState<Loaded<SessionSummary> | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!ended) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let polls = 0;
    async function load() {
      const { data } = await api
        .GET("/api/v1/sessions/{session_id}/summary", {
          params: { path: { session_id: sessionId } },
        })
        .catch(() => ({ data: undefined }));
      if (cancelled) return;
      polls += 1;
      setLoaded({ key, data: data ?? null, error: !data });
      const waiting = !data || data.state === "pending" || data.state === "stale";
      if (waiting && polls < MAX_POLLS) timer = setTimeout(() => void load(), pollMs);
    }
    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [sessionId, ended, key, pollMs, attempt]);

  async function retry() {
    await api
      .POST("/api/v1/sessions/{session_id}/summary/retry", {
        params: { path: { session_id: sessionId } },
      })
      .catch(() => undefined);
    setAttempt((n) => n + 1);
  }

  // A summary loaded for other reply text is never shown (it may describe replaced text).
  const current = ended && loaded?.key === key ? loaded : null;
  return { summary: current?.data ?? null, error: current?.error ?? false, retry };
}
