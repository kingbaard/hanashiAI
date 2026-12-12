"use client";

import { useCallback, useEffect, useState } from "react";
import { api, errorMessage, type StudyList } from "@/lib/api/client";

export type Loaded<T> = { data: T } | { error: string };

/** A GET's data, or a message saying why there is none; never throws. */
export async function loaded<T, R>(
  request: Promise<{ data?: R; error?: unknown }>,
  pick: (data: R) => T,
  what: string,
): Promise<Loaded<T>> {
  try {
    const { data, error } = await request;
    return data !== undefined
      ? { data: pick(data) }
      : { error: errorMessage(error, `Could not load ${what}.`) };
  } catch {
    return { error: `Could not load ${what}. Check the connection.` };
  }
}

function getLists(): Promise<Loaded<StudyList[]>> {
  return loaded(api.GET("/api/v1/study/lists"), (d) => d.items, "your lists");
}

/** The learner's study lists with their counts (ADR 032). */
export function useStudyLists() {
  const [lists, setLists] = useState<StudyList[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const apply = useCallback((got: Loaded<StudyList[]>) => {
    if ("data" in got) {
      setLists(got.data);
      setError(null);
    } else setError(got.error);
  }, []);
  const reload = useCallback(() => getLists().then(apply), [apply]);

  useEffect(() => {
    let cancelled = false;
    void getLists().then((got) => !cancelled && apply(got));
    return () => {
      cancelled = true;
    };
  }, [apply]);

  return { lists, error, reload };
}

/** Plain words for a wait: "1 min", "10 min", "2 days". */
export function interval(seconds: number): string {
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h`;
  const days = Math.round(hours / 24);
  if (days < 31) return days === 1 ? "1 day" : `${days} days`;
  const months = Math.round(days / 30);
  if (months < 12) return months === 1 ? "1 month" : `${months} months`;
  const years = Math.round(days / 365);
  return years === 1 ? "1 year" : `${years} years`;
}

/** Where Save puts a word or a grammar point: the first list of that kind ("My words",
 * "My grammar", made on first use). */
export function useMyList(kind: StudyList["kind"]): { id: string; name: string } | null {
  const { lists } = useStudyLists();
  const first = lists?.find((l) => l.kind === kind);
  return first ? { id: first.id, name: first.name } : null;
}

export function useMyWords(): { id: string; name: string } | null {
  return useMyList("vocabulary");
}
