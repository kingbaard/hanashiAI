"use client";

import { useEffect, useState } from "react";
import { api, errorMessage, type Scenario } from "@/lib/api/client";

export function useScenarios() {
  const [scenarios, setScenarios] = useState<Scenario[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.GET("/api/v1/scenarios").then(({ data, error }) => {
      if (cancelled) return;
      if (data) setScenarios(data.items);
      else setError(errorMessage(error, "Could not load scenarios."));
    });
    return () => {
      cancelled = true;
    };
  }, []);

  return { scenarios, error };
}
