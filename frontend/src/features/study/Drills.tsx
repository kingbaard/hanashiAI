"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage, type Rating, type ReviewCard } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { interval, loaded, type Loaded } from "./useStudyLists";

type Drill = components["schemas"]["DrillOut"];
type ReviewQueue = components["schemas"]["ReviewQueue"];

const RESULT: Record<"correct" | "incorrect" | "unsure", { label: string; rating: Rating }> = {
  correct: { label: "Right", rating: "good" },
  incorrect: { label: "Not quite", rating: "again" },
  unsure: { label: "Not sure", rating: "hard" },
};

function getQueue(listId: string | null): Promise<Loaded<ReviewQueue>> {
  return loaded(
    api.GET("/api/v1/study/review", {
      params: { query: { kind: "grammar", ...(listId ? { list_id: listId } : {}) } },
    }),
    (d) => d,
    "the grammar points",
  );
}

/**
 * Grammar drills (ADR 033): for each grammar point due, the analysis model writes an exercise
 * (fill the blank, or say something with the point). An answer matching a model answer is right
 * at once; others are judged by the AI, which accepts valid alternatives and can be wrong, so the
 * learner may overrule it. The outcome schedules the point like a flashcard (right → Good, not
 * quite → Again, not sure → Hard).
 */
export function Drills({ listId, onDone }: { listId: string | null; onDone: () => void }) {
  const [queue, setQueue] = useState<ReviewCard[] | null>(null);
  const [left, setLeft] = useState(0);
  const [done, setDone] = useState(0);
  const [drill, setDrill] = useState<Drill | null>(null);
  const [answer, setAnswer] = useState("");
  const [hint, setHint] = useState(false);
  const [busy, setBusy] = useState<"writing" | "checking" | "saving" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reviewId = useRef<string>(crypto.randomUUID());
  const input = useRef<HTMLInputElement>(null);
  const next = useRef<HTMLButtonElement>(null);
  const card = queue?.[0] ?? null;

  const apply = useCallback((got: Loaded<ReviewQueue>) => {
    if ("data" in got) {
      setQueue(got.data.items);
      setLeft(got.data.due_total);
    } else setError(got.error);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void getQueue(listId).then((got) => !cancelled && apply(got));
    return () => {
      cancelled = true;
    };
  }, [apply, listId]);

  const write = useCallback(async (itemId: string) => {
    setBusy("writing");
    setError(null);
    try {
      const { data, error: failure } = await api.POST("/api/v1/study/items/{item_id}/drills", {
        params: { path: { item_id: itemId } },
      });
      if (data) {
        setDrill(data);
        setAnswer("");
        setHint(false);
      } else setError(errorMessage(failure, "No exercise could be written."));
    } catch {
      setError("No exercise could be written: network error.");
    } finally {
      setBusy(null);
    }
  }, []);

  // A new exercise for each point as it comes up.
  const cardId = card?.item.id;
  useEffect(() => {
    if (!cardId) return;
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (!cancelled) void write(cardId);
    });
    return () => {
      cancelled = true;
    };
  }, [cardId, write]);

  useEffect(() => {
    if (drill && !drill.verdict) input.current?.focus();
    else if (drill?.verdict) next.current?.focus();
  }, [drill]);

  async function check() {
    if (!drill || !answer.trim() || busy) return;
    setBusy("checking");
    setError(null);
    try {
      const { data, error: failure } = await api.POST("/api/v1/study/drills/{drill_id}/answer", {
        params: { path: { drill_id: drill.id } },
        body: { answer: answer.trim() },
      });
      if (data) setDrill(data);
      else setError(errorMessage(failure, "The answer could not be checked. Try again."));
    } catch {
      setError("The answer could not be checked: network error. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function overrule(verdict: "correct" | "incorrect" | null) {
    if (!drill) return;
    const { data, error: failure } = await api.PUT("/api/v1/study/drills/{drill_id}/overrule", {
      params: { path: { drill_id: drill.id } },
      body: { verdict },
    });
    if (data) setDrill(data);
    else setError(errorMessage(failure, "Not changed."));
  }

  const outcome = drill?.verdict ? (drill.learner_verdict ?? drill.verdict) : null;

  async function proceed() {
    if (!card || !outcome || busy) return;
    setBusy("saving");
    setError(null);
    try {
      const { data, error: failure } = await api.POST("/api/v1/study/items/{item_id}/review", {
        params: { path: { item_id: card.item.id } },
        body: { rating: RESULT[outcome].rating, client_review_id: reviewId.current },
      });
      if (!data) {
        setError(errorMessage(failure, "Not saved. Try again."));
        return;
      }
      reviewId.current = crypto.randomUUID();
      setDone((n) => n + 1);
      setDrill(null);
      const rest = queue!.slice(1);
      if (rest.length === 0) {
        apply(await getQueue(listId));
      } else {
        setQueue(rest);
        setLeft((n) => n - 1);
      }
    } catch {
      setError("Not saved: network error. Try again.");
    } finally {
      setBusy(null);
    }
  }

  function skip() {
    setDrill(null);
    setQueue((q) => (q && q.length > 1 ? [...q.slice(1), q[0]!] : q));
  }

  if (!queue)
    return error ? (
      <p className="error" role="alert">
        {error}
      </p>
    ) : (
      <p className="muted">Loading…</p>
    );
  if (!card)
    return (
      <div className="flashcard-done">
        <p role="status">
          {done > 0 ? `Done: ${done} ${done === 1 ? "exercise" : "exercises"}. ` : ""}
          No grammar is due now.
        </p>
        <button type="button" className="button" onClick={onDone}>
          Back to lists
        </button>
      </div>
    );

  return (
    <section className="drills" aria-label="Grammar drill">
      <p className="muted flashcard-count" role="status">
        {left} due · {done} done
      </p>
      <div className="flashcard drill">
        <p className="drill-point">
          <strong lang="ja">{card.item.expression}</strong>{" "}
          <span className="muted">{card.item.meaning}</span>
        </p>
        {!drill ? (
          busy === "writing" ? (
            <p className="muted" role="status">
              Writing an exercise…
            </p>
          ) : (
            error && (
              <button type="button" className="button" onClick={() => void write(card.item.id)}>
                Try again
              </button>
            )
          )
        ) : (
          <>
            <p className="drill-task">
              {drill.kind === "fill_blank"
                ? "Fill in the blank:"
                : `Say this using ${drill.point.label_ja}:`}
              {drill.is_fixture && <span className="muted"> (test exercise)</span>}
            </p>
            <p lang={drill.kind === "fill_blank" ? "ja" : undefined} className="drill-prompt">
              {drill.prompt}
            </p>
            {drill.translation && <p className="muted">{drill.translation}</p>}
            {drill.hint &&
              (hint ? (
                <p className="muted">Hint: {drill.hint}</p>
              ) : (
                <button type="button" className="link-button" onClick={() => setHint(true)}>
                  Show a hint
                </button>
              ))}
            {!drill.verdict ? (
              <form
                className="drill-answer"
                onSubmit={(e) => {
                  e.preventDefault();
                  void check();
                }}
              >
                <label className="visually-hidden" htmlFor={`answer-${drill.id}`}>
                  Your answer
                </label>
                <input
                  id={`answer-${drill.id}`}
                  ref={input}
                  type="text"
                  lang="ja"
                  autoComplete="off"
                  value={answer}
                  maxLength={200}
                  onChange={(e) => setAnswer(e.target.value)}
                />
                <button type="submit" className="primary" disabled={!answer.trim() || !!busy}>
                  {busy === "checking" ? "Checking…" : "Check"}
                </button>
              </form>
            ) : (
              <Result drill={drill} onOverrule={(v) => void overrule(v)} />
            )}
          </>
        )}
      </div>
      {error && drill && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {error && !drill && busy !== "writing" && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="flashcard-actions">
        {outcome && (
          <button
            ref={next}
            type="button"
            className="primary"
            disabled={!!busy}
            onClick={() => void proceed()}
          >
            Next{" "}
            <span className="rating-interval">
              (again in {interval(card.intervals[RESULT[outcome].rating])})
            </span>
          </button>
        )}
        {!outcome && queue.length > 1 && (
          <button type="button" className="link-button" onClick={skip}>
            Skip for now
          </button>
        )}
      </div>
      <button type="button" className="link-button" onClick={onDone}>
        Stop practising
      </button>
    </section>
  );
}

function Result({
  drill,
  onOverrule,
}: {
  drill: Drill;
  onOverrule: (verdict: "correct" | "incorrect" | null) => void;
}) {
  const verdict = drill.verdict!;
  const mine = drill.learner_verdict;
  const shown = drill.corrected;
  return (
    <div className={`drill-result verdict-${mine ?? verdict}`} role="status">
      <p className="drill-verdict">
        <strong>{RESULT[verdict].label}</strong>{" "}
        <span className="muted">
          {drill.verdict_source === "exact"
            ? "· matches a model answer"
            : `· checked by the AI (${drill.model_id}); it can be wrong`}
        </span>
      </p>
      {drill.feedback && <p>{drill.feedback}</p>}
      {shown && verdict !== "correct" && (
        <p>
          Corrected: <span lang="ja">{shown}</span>
        </p>
      )}
      {drill.answers && (
        <p className="muted">
          Model {drill.answers.length === 1 ? "answer" : "answers"}:{" "}
          <span lang="ja">{drill.answers.join(" / ")}</span>
        </p>
      )}
      <p className="drill-overrule">
        {mine ? (
          <>
            You counted this as {mine === "correct" ? "right" : "wrong"}.{" "}
            <button type="button" className="link-button" onClick={() => onOverrule(null)}>
              Undo
            </button>
          </>
        ) : (
          <>
            {verdict !== "correct" && (
              <button type="button" className="link-button" onClick={() => onOverrule("correct")}>
                I was right
              </button>
            )}{" "}
            {verdict !== "incorrect" && (
              <button type="button" className="link-button" onClick={() => onOverrule("incorrect")}>
                Count it as wrong
              </button>
            )}
          </>
        )}
      </p>
    </div>
  );
}
