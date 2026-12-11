"use client";

import { useCallback, useEffect, useState } from "react";
import { api, errorMessage, type Session } from "@/lib/api/client";

/** The learner's sessions, newest first. */
export function useSessions() {
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/api/v1/sessions")
      .then(({ data, error }) => {
        if (cancelled) return;
        if (data) setSessions(data.items);
        else setError(errorMessage(error, "Could not load sessions."));
      })
      .catch(() => !cancelled && setError("Could not load sessions. Check the connection."));
    return () => {
      cancelled = true;
    };
  }, []);

  const forget = useCallback(
    (id: string) => setSessions((list) => list?.filter((s) => s.id !== id) ?? null),
    [],
  );
  return { sessions, error, forget };
}

export type Sessions = ReturnType<typeof useSessions>;
