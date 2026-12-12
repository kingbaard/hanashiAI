"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { api, errorMessage, type DictionaryLookup, type Word } from "@/lib/api/client";
import { CandidateList, SourceNote } from "./CandidateList";
import { useMyWords } from "@/features/study/useStudyLists";

type Query = { surface: string; lemma: string | null; reading: string | null };

/**
 * Dictionary entries for a clicked word (FR-031, FR-051; AT-03, AT-04). Opens with focus inside;
 * Esc or Close returns focus to the word. Several matches are shown as several, with a note that
 * the meaning depends on context; nothing is picked for the learner.
 */
export function WordLookup({ word, onClose }: { word: Word; onClose: () => void }) {
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const myWords = useMyWords();
  const [query, setQuery] = useState<Query>({
    surface: word.surface,
    lemma: word.lemma !== word.surface ? word.lemma : null,
    reading: word.reading || null,
  });
  // Results are keyed by their query: a result for an earlier query is never shown.
  const [answer, setAnswer] = useState<{
    key: string;
    result?: DictionaryLookup;
    error?: string;
  } | null>(null);
  const key = JSON.stringify(query);
  const result = answer?.key === key ? (answer.result ?? null) : null;
  const error = answer?.key === key ? (answer.error ?? null) : null;

  useEffect(() => {
    box.current?.focus();
  }, []);

  useEffect(() => {
    let cancelled = false;
    const requested = JSON.stringify(query);
    const params: Record<string, string> = { surface: query.surface };
    if (query.lemma) params.lemma = query.lemma;
    if (query.reading) params.reading = query.reading;
    api
      .GET("/api/v1/dictionary/lookup", {
        params: { query: params as Query & { surface: string } },
      })
      .then(({ data, error: failure }) => {
        if (cancelled) return;
        if (data) setAnswer({ key: requested, result: data });
        else
          setAnswer({
            key: requested,
            error: errorMessage(failure, "The dictionary could not be searched."),
          });
      })
      .catch(() => {
        if (!cancelled)
          setAnswer({
            key: requested,
            error: "Network error: the dictionary could not be searched.",
          });
      });
    return () => {
      cancelled = true;
    };
  }, [query]);

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation(); // must not end a hands-free conversation
      onClose();
    }
  }

  const isWord = query.surface === word.surface;
  return (
    <div
      ref={box}
      className="word-lookup"
      role="dialog"
      aria-labelledby={`${id}-h`}
      tabIndex={-1}
      onKeyDown={onKeyDown}
    >
      <div className="word-lookup-head">
        <h3 id={`${id}-h`}>
          <span lang="ja">{query.surface}</span>
          {query.lemma && (
            <span className="muted">
              {" "}
              · dictionary form <span lang="ja">{query.lemma}</span>
            </span>
          )}
        </h3>
        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
      {!isWord && (
        <button type="button" className="link-button" onClick={() => setQuery(initial(word))}>
          Back to <span lang="ja">{word.surface}</span>
        </button>
      )}
      {error && <p role="alert">{error}</p>}
      {!result && !error && <p className="muted">Looking up…</p>}
      {result && (
        <>
          {result.candidates.length === 0 ? (
            <p>
              No dictionary entry for <span lang="ja">{query.surface}</span>
              {query.lemma && (
                <>
                  {" "}
                  or <span lang="ja">{query.lemma}</span>
                </>
              )}
              . That does not mean it is wrong Japanese.
            </p>
          ) : (
            <>
              {result.ambiguous && (
                <p className="muted">
                  {result.candidates.length} dictionary words match. Which one is meant depends on
                  the context; the order is not a judgement.
                </p>
              )}
              <CandidateList candidates={result.candidates} saveTo={myWords} />
            </>
          )}
          {isWord && word.components.length > 0 && (
            <p className="components">
              Parts:{" "}
              {word.components.map((c, i) => (
                <button
                  key={`${c.surface}-${i}`}
                  type="button"
                  className="link-button"
                  lang="ja"
                  onClick={() =>
                    setQuery({
                      surface: c.surface,
                      lemma: c.lemma !== c.surface ? c.lemma : null,
                      reading: c.reading || null,
                    })
                  }
                >
                  {c.surface}
                </button>
              ))}
            </p>
          )}
          <SourceNote provenance={result.provenance} />
        </>
      )}
    </div>
  );
}

function initial(word: Word): Query {
  return {
    surface: word.surface,
    lemma: word.lemma !== word.surface ? word.lemma : null,
    reading: word.reading || null,
  };
}
