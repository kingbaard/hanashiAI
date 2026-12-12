"use client";

import { useId, useState, type FormEvent } from "react";
import {
  api,
  errorMessage,
  type DictionaryCandidate,
  type DictionaryProvenance,
} from "@/lib/api/client";
import { CandidateList, SourceNote } from "./CandidateList";
import { useMyWords } from "@/features/study/useStudyLists";

type Result = {
  query: string;
  language: "ja" | "en";
  candidates: DictionaryCandidate[];
  provenance: DictionaryProvenance;
};

/** Search JMdict by kanji, kana or English (FR-052). */
export function DictionarySearch() {
  const id = useId();
  const [query, setQuery] = useState("");
  const myWords = useMyWords();
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const q = query.trim();
    if (!q) return;
    setSearching(true);
    setError(null);
    try {
      const { data, error: failure } = await api.GET("/api/v1/dictionary/search", {
        params: { query: { q } },
      });
      if (data) setResult(data);
      else setError(errorMessage(failure, "The dictionary could not be searched."));
    } catch {
      setError("Network error: the dictionary could not be searched.");
    } finally {
      setSearching(false);
    }
  }

  return (
    <section className="panel stack" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`} className="visually-hidden">
        Search
      </h2>
      <form role="search" onSubmit={onSubmit} className="actions search-form">
        <label htmlFor={`${id}-q`} className="visually-hidden">
          Word in Japanese or English
        </label>
        <input
          id={`${id}-q`}
          type="search"
          value={query}
          maxLength={100}
          placeholder="映画, えいが or movie"
          onChange={(e) => setQuery(e.target.value)}
        />
        <button type="submit" className="primary" disabled={searching || !query.trim()}>
          {searching ? "Searching…" : "Search"}
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      <div aria-live="polite">
        {result && (
          <>
            <p className="muted">
              {result.candidates.length === 0
                ? `No entries for “${result.query}”.`
                : `${result.candidates.length} ${result.candidates.length === 1 ? "entry" : "entries"} for “${result.query}” (${result.language === "ja" ? "Japanese" : "English"}).`}
            </p>
            <CandidateList candidates={result.candidates} saveTo={myWords} />
            <SourceNote provenance={result.provenance} />
          </>
        )}
      </div>
    </section>
  );
}
