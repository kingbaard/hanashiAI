"use client";

import { useEffect, useState } from "react";
import { api, type SpeakingStyle } from "@/lib/api/client";

/** Speaking styles of the AI partner and whether this server has their adapters (ADR 007). */
export function useSpeakingStyles() {
  const [styles, setStyles] = useState<SpeakingStyle[] | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/api/v1/speaking-styles")
      .then(({ data }) => {
        if (cancelled) return;
        if (data) setStyles(data.items);
        else setError(true);
      })
      .catch(() => !cancelled && setError(true));
    return () => {
      cancelled = true;
    };
  }, []);

  return { styles, error };
}
