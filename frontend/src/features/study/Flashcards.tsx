"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RubyText } from "@/components/ui/RubyText";
import { api, errorMessage, type Rating, type ReviewCard } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { interval, loaded, type Loaded } from "./useStudyLists";

type ReviewQueue = components["schemas"]["ReviewQueue"];

function getQueue(listId: string | null): Promise<Loaded<ReviewQueue>> {
  return loaded(
    api.GET("/api/v1/study/review", { params: { query: listId ? { list_id: listId } : {} } }),
    (d) => d,
    "the cards",
  );
}

/** Furigana on the front of the card, before the answer (kept in the browser). Off by default,
 * so the card asks for the reading too; the answer side follows the furigana preference. */
const FRONT_FURIGANA_KEY = "hanashi.flashcards.front-furigana";

const RATINGS: { rating: Rating; label: string; key: string }[] = [
  { rating: "again", label: "Again", key: "1" },
  { rating: "hard", label: "Hard", key: "2" },
  { rating: "good", label: "Good", key: "3" },
  { rating: "easy", label: "Easy", key: "4" },
];

/**
 * Flashcard review (ADR 032): the word, then on Show (Space) its reading, meaning and where it
 * came from; the learner rates how well they knew it (1–4) and FSRS schedules the next review.
 * Each answer carries its own ID, so a retried request never counts twice.
 */
export function Flashcards({
  listId,
  furigana,
  onDone,
}: {
  listId: string | null;
  furigana: boolean;
  onDone: () => void;
}) {
  const [queue, setQueue] = useState<ReviewCard[] | null>(null);
  const [left, setLeft] = useState(0);
  const [shown, setShown] = useState(false);
  const [done, setDone] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [frontFurigana, setFrontFurigana] = useState(
    () => typeof window !== "undefined" && window.localStorage.getItem(FRONT_FURIGANA_KEY) === "1",
  );
  const answerId = useRef<string>(crypto.randomUUID());
  const card = queue?.[0] ?? null;

  const apply = useCallback((got: Loaded<ReviewQueue>) => {
    if ("data" in got) {
      setQueue(got.data.items);
      setLeft(got.data.due_total);
    } else setError(got.error);
  }, []);
  const load = useCallback(() => getQueue(listId).then(apply), [apply, listId]);

  useEffect(() => {
    let cancelled = false;
    void getQueue(listId).then((got) => !cancelled && apply(got));
    return () => {
      cancelled = true;
    };
  }, [apply, listId]);

  const rate = useCallback(
    async (rating: Rating) => {
      if (!card || busy) return;
      setBusy(true);
      setError(null);
      try {
        const { data, error: failure } = await api.POST("/api/v1/study/items/{item_id}/review", {
          params: { path: { item_id: card.item.id } },
          body: { rating, client_review_id: answerId.current },
        });
        if (!data) {
          setError(errorMessage(failure, "The answer was not saved. Try again."));
          return;
        }
        answerId.current = crypto.randomUUID();
        setDone((n) => n + 1);
        setShown(false);
        const rest = queue!.slice(1);
        // A card due again within the session comes back at the end of this round.
        const back = new Date(data.item.due_at).getTime() - Date.now() < 20 * 60 * 1000;
        if (rest.length === 0 && !back) await load();
        else {
          setQueue(back ? [...rest, data] : rest);
          setLeft((n) => (back ? n : n - 1));
        }
      } catch {
        setError("The answer was not saved: network error. Try again.");
      } finally {
        setBusy(false);
      }
    },
    [busy, card, load, queue],
  );

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const field = (e.target as HTMLElement | null)?.closest("input, textarea, select");
      if (field || e.ctrlKey || e.metaKey || e.altKey) return;
      if (!shown && (e.key === " " || e.key === "Enter")) {
        e.preventDefault();
        setShown(true);
      } else if (shown) {
        const r = RATINGS.find((x) => x.key === e.key);
        if (r) {
          e.preventDefault();
          void rate(r.rating);
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [rate, shown]);

  if (error && !queue)
    return (
      <p className="error" role="alert">
        {error}
      </p>
    );
  if (!queue) return <p className="muted">Loading…</p>;
  if (!card)
    return (
      <div className="flashcard-done">
        <p role="status">
          {done > 0 ? `Done: ${done} ${done === 1 ? "review" : "reviews"}. ` : ""}
          Nothing is due now.
        </p>
        <button type="button" className="button" onClick={onDone}>
          Back to lists
        </button>
      </div>
    );

  const item = card.item;
  return (
    <section className="flashcards" aria-label="Flashcard review">
      <p className="muted flashcard-count" role="status">
        {left} due · {done} reviewed
        {item.reviews === 0 && " · new word"}
      </p>
      <label className="flashcard-option">
        <input
          type="checkbox"
          checked={frontFurigana}
          onChange={(e) => {
            setFrontFurigana(e.target.checked);
            window.localStorage.setItem(FRONT_FURIGANA_KEY, e.target.checked ? "1" : "0");
          }}
        />{" "}
        Show furigana before the answer
      </label>
      <div className="flashcard">
        <p lang="ja" className="flashcard-front">
          {shown ? (
            <RubyText ruby={item.ruby} furigana={furigana} />
          ) : (
            <RubyText ruby={item.ruby} furigana={frontFurigana} />
          )}
        </p>
        {shown && (
          <div className="flashcard-back">
            {!furigana && (
              <p lang="ja" className="flashcard-reading">
                {item.reading}
              </p>
            )}
            <p className="flashcard-meaning">{item.meaning}</p>
            {item.source_sentence && (
              <p lang="ja" className="study-source">
                {item.source_sentence}
              </p>
            )}
            {item.note && <p className="muted">{item.note}</p>}
          </div>
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!shown ? (
        <div className="flashcard-actions">
          <button type="button" className="primary" autoFocus onClick={() => setShown(true)}>
            Show answer <kbd>Space</kbd>
          </button>
        </div>
      ) : (
        <div className="flashcard-actions" role="group" aria-label="How well did you know it?">
          {RATINGS.map(({ rating, label, key }) => (
            <button
              key={rating}
              type="button"
              className={`button rating-${rating}`}
              disabled={busy}
              onClick={() => void rate(rating)}
            >
              {label} <kbd>{key}</kbd>{" "}
              <span className="muted rating-interval">{interval(card.intervals[rating])}</span>
            </button>
          ))}
        </div>
      )}
      <button type="button" className="link-button" onClick={onDone}>
        Stop reviewing
      </button>
    </section>
  );
}
