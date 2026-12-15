"use client";

import { useCallback, useEffect, useState } from "react";
import { api, errorMessage, type StoryReview as Review, type StoryTip } from "@/lib/api/client";
import { loaded, type Loaded } from "@/features/study/useStudyLists";

const POLL_MS = 3000;

const TIP_LABELS: Record<StoryTip["kind"], string> = {
  connecting: "Connecting the parts",
  tense: "Tense",
  order: "Order of events",
  detail: "Details",
  ending: "Ending",
  other: "Telling it",
};

function getReview(sessionId: string): Promise<Loaded<Review>> {
  return loaded(
    api.GET("/api/v1/sessions/{session_id}/story", { params: { path: { session_id: sessionId } } }),
    (d) => d,
    "your story",
  );
}

/**
 * After a storytelling session (ADR 036): the learner's story as they told it, the same story told
 * again naturally by the analysis model, and tips whose quotes are the learner's own words.
 */
export function StoryReview({ sessionId, ended }: { sessionId: string; ended: boolean }) {
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const apply = useCallback((got: Loaded<Review>) => {
    if ("data" in got) {
      setReview(got.data);
      setError(null);
    } else setError(got.error);
  }, []);
  const load = useCallback(() => getReview(sessionId).then(apply), [apply, sessionId]);

  useEffect(() => {
    let cancelled = false;
    void getReview(sessionId).then((got) => {
      if (!cancelled) apply(got);
    });
    return () => {
      cancelled = true;
    };
  }, [apply, sessionId, ended]);

  useEffect(() => {
    if (review?.state !== "pending") return;
    const timer = setTimeout(() => void load(), POLL_MS);
    return () => clearTimeout(timer);
  }, [review, load]);

  async function again() {
    setBusy(true);
    const { data, error: failed } = await api
      .POST("/api/v1/sessions/{session_id}/story/again", {
        params: { path: { session_id: sessionId } },
      })
      .catch(() => ({ data: undefined, error: undefined }));
    setBusy(false);
    if (data) setReview(data);
    else setError(errorMessage(failed, "The story could not be reviewed again."));
  }

  let body;
  if (!review)
    body = error ? <p role="alert">{error}</p> : <p className="muted">Loading your story…</p>;
  else if (review.state === "waiting")
    body = <p className="muted">When you end the session, your story is told again with tips.</p>;
  else if (review.state === "pending")
    body = (
      <p className="muted" aria-live="polite">
        Writing your story again…
      </p>
    );
  else if (review.state === "too_short")
    body = (
      <p className="muted">There was too little story to review. Next time, tell a bit more.</p>
    );
  else if (review.state === "failed")
    body = (
      <p role="alert">
        Your story could not be reviewed.{" "}
        <button type="button" onClick={() => void again()} disabled={busy}>
          Try again
        </button>
      </p>
    );
  else
    body = (
      <>
        {review.stale && (
          <p className="notice" role="status">
            You have edited your story since this was written.{" "}
            <button type="button" onClick={() => void again()} disabled={busy}>
              Review it again
            </button>
          </p>
        )}
        <div className="story-columns">
          <section aria-label="As you told it">
            <h4>As you told it</h4>
            {review.story.map((line, i) => (
              <p key={i} lang="ja">
                {line}
              </p>
            ))}
          </section>
          <section aria-label="Told again">
            <h4>Told again</h4>
            <p lang="ja" className="story-polished">
              {review.polished}
            </p>
          </section>
        </div>
        {review.tips.length > 0 && (
          <>
            <h4>Tips for telling it</h4>
            <ul className="story-tips">
              {review.tips.map((tip, i) => (
                <li key={i}>
                  <span className="story-tip-kind">{TIP_LABELS[tip.kind]}</span>
                  <p>{tip.tip}</p>
                  {(tip.quote || tip.better) && (
                    <p className="story-tip-example" lang="ja">
                      {tip.quote && <q>{tip.quote}</q>}
                      {tip.quote && tip.better && " → "}
                      {tip.better}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
        <p className="muted source-note">
          {review.is_fixture
            ? "Test review from the built-in fixture, not a language model."
            : `Written by ${review.model_id ?? "a language model"}.`}{" "}
          “Told again” is one natural way to tell it, not the only right one, and it can be wrong.
          {review.dropped > 0 &&
            ` ${review.dropped} tip${review.dropped === 1 ? " was" : "s were"} left out: it quoted words you did not say.`}
        </p>
      </>
    );

  return (
    <section className="story-review" aria-label="Your story">
      <h3>
        Your story
        {review?.topic && <span className="muted"> · {review.topic}</span>}
      </h3>
      {body}
    </section>
  );
}
