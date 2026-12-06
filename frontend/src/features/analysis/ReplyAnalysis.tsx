"use client";

import { useEffect, useId, useState } from "react";
import { api, type FeedbackItem, type TurnAnalysis } from "@/lib/api/client";
import { cpSlice } from "@/features/dictionary/AnnotatedJapaneseText";

const POLL_MS = 1500;
const MAX_POLLS = 80; // about two minutes, then the learner can check again

const CATEGORY_LABELS = {
  grammar: "Grammar",
  naturalness: "Naturalness",
  register: "Politeness level",
  loanword_usage: "English-derived words",
} as const;

const STATUS_LABELS = {
  ok: "OK",
  issues_found: "Points below",
  uncertain: "Unsure",
  not_assessed: "Not assessed",
} as const;

const DISPOSITION_LABELS = {
  correction: "Correction",
  suggestion: "Suggestion",
  uncertain: "Unsure",
  correct: "Looks right",
} as const;

const KIND_LABELS = {
  established_loanword: "established loanword",
  wasei_eigo: "Japanese-made English (和製英語)",
  false_friend: "possible false friend",
  code_switch: "English word",
  other: "English-derived",
} as const;

const USAGE_LABELS = {
  appropriate: "fits here",
  context_limited: "depends on the setting",
  meaning_mismatch: "means something different in Japanese",
  uncertain: "meaning unclear",
} as const;

type Answer = { key: string; data?: TurnAnalysis; failed?: boolean; gaveUp?: boolean };

/**
 * Feedback on one learner reply (M6; FR-032–034, FR-039, FR-066). Shows only an analysis of
 * exactly the displayed text: after an edit the old findings disappear and "updating" is shown
 * until the new revision is analyzed (never stale feedback). Polls while the analysis runs; it
 * runs in the background, so a slow or failed analysis never holds up the conversation.
 */
export function ReplyAnalysis({
  turnId,
  revisionNo,
  text,
  pollMs = POLL_MS,
}: {
  turnId: string;
  revisionNo: number | null;
  text: string;
  pollMs?: number;
}) {
  const id = useId();
  const key = `${turnId}:${revisionNo}`;
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let polls = 0;
    const requested = key;
    async function load() {
      try {
        const { data } = await api.GET("/api/v1/turns/{turn_id}/analysis", {
          params: { path: { turn_id: turnId } },
        });
        if (cancelled) return;
        if (!data) {
          setAnswer({ key: requested, failed: true });
          return;
        }
        polls += 1;
        const waiting = data.state === "pending" || data.state === "stale";
        const gaveUp = waiting && polls >= MAX_POLLS;
        setAnswer({ key: requested, data, gaveUp });
        if (waiting && !gaveUp) timer = setTimeout(() => void load(), pollMs);
      } catch {
        if (!cancelled) setAnswer({ key: requested, failed: true });
      }
    }
    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [turnId, key, attempt, pollMs]);

  const current = answer?.key === key ? answer : null;
  const data = current?.data;
  if (data?.state === "not_applicable") return null;
  // Findings count only for exactly this text and revision.
  const matches = data && data.text === text && data.revision_no === revisionNo;

  let summary: string;
  if (current?.failed) summary = "Feedback could not be loaded.";
  else if (!data || !matches || data.state === "pending")
    summary = current?.gaveUp ? "Feedback is taking a while." : "Checking your Japanese…";
  else if (data.state === "stale") summary = "Updating feedback for your edit…";
  else if (data.state === "failed")
    summary = "Feedback is not available for this reply. The conversation is not affected.";
  else summary = summarize(data);

  const completed = matches && data.state === "completed";
  const waiting = !current?.failed && !completed && data?.state !== "failed";
  return (
    <div className="reply-analysis" aria-labelledby={`${id}-s`}>
      {completed ? (
        <details>
          <summary id={`${id}-s`}>{summary}</summary>
          <AnalysisBody analysis={data} />
        </details>
      ) : (
        <p id={`${id}-s`} className="muted turn-state" role={waiting ? "status" : undefined}>
          {summary}{" "}
          {(current?.gaveUp || current?.failed) && (
            <button type="button" className="link-button" onClick={() => setAttempt((n) => n + 1)}>
              Check again
            </button>
          )}
        </p>
      )}
    </div>
  );
}

function summarize(analysis: TurnAnalysis): string {
  const count = (d: FeedbackItem["disposition"]) =>
    analysis.items.filter((i) => i.disposition === d).length;
  const parts = [
    plural(count("correction"), "correction"),
    plural(count("suggestion"), "suggestion"),
    plural(count("uncertain"), "unsure point"),
  ].filter(Boolean);
  return parts.length ? `Feedback: ${parts.join(" · ")}` : "Feedback: no problems found";
}

function plural(n: number, word: string): string {
  return n === 0 ? "" : `${n} ${word}${n === 1 ? "" : "s"}`;
}

function AnalysisBody({ analysis }: { analysis: TurnAnalysis }) {
  const text = analysis.text ?? "";
  const assessments = analysis.assessments;
  const prov = analysis.provenance;
  return (
    <div className="analysis-body">
      {assessments && (
        <dl className="assessments">
          {(Object.keys(CATEGORY_LABELS) as (keyof typeof CATEGORY_LABELS)[]).map((c) => (
            <div key={c} className={`assessment assessment-${assessments[c].status}`}>
              <dt>{CATEGORY_LABELS[c]}</dt>
              <dd>
                <strong>{STATUS_LABELS[assessments[c].status]}</strong>
                {assessments[c].rationale && <> — {assessments[c].rationale}</>}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {analysis.items.length > 0 && (
        <ul className="findings">
          {analysis.items.map((item) => (
            <Finding key={item.id} item={item} text={text} />
          ))}
        </ul>
      )}
      {analysis.withheld.length > 0 && (
        <details className="withheld">
          <summary>
            {plural(analysis.withheld.length, "point")} not shown: could not be checked (not counted
            as mistakes)
          </summary>
          <ul>
            {analysis.withheld.map((item) => (
              <li key={item.id}>
                <span lang="ja">{item.original_text}</span>: {item.verification_note}
              </li>
            ))}
          </ul>
        </details>
      )}
      {prov && (
        <p className="muted source-note">
          {prov.is_fixture
            ? "Test analyzer (fixtures), not a language model."
            : `AI feedback by ${prov.model_id} (${prov.prompt_version}); it can be wrong.`}{" "}
          Based on the written transcript only; pronunciation is not assessed.
        </p>
      )}
    </div>
  );
}

function Finding({ item, text }: { item: FeedbackItem; text: string }) {
  const { start_cp: start, end_cp: end } = item;
  return (
    <li className={`finding finding-${item.disposition}`}>
      <p className="finding-head">
        <span className="badge">{DISPOSITION_LABELS[item.disposition]}</span>{" "}
        <span className="muted">{CATEGORY_LABELS[item.category]}</span>
      </p>
      <p lang="ja" className="finding-text">
        {start !== null && end !== null ? (
          <>
            {start > 0 && "…"}
            {cpSlice(text, Math.max(0, start - 8), start)}
            <mark>{cpSlice(text, start, end)}</mark>
            {cpSlice(text, end, end + 8)}
            {end + 8 < Array.from(text).length && "…"}
          </>
        ) : (
          item.original_text
        )}
        {item.suggestion && (
          <>
            {" "}
            <span aria-hidden="true">→</span>
            <span className="visually-hidden">suggested:</span> <strong>{item.suggestion}</strong>
          </>
        )}
      </p>
      {item.lexical_kind && item.usage_status && (
        <p className="muted finding-kind">
          {KIND_LABELS[item.lexical_kind]}, {USAGE_LABELS[item.usage_status]}
        </p>
      )}
      <p className="finding-why">{item.explanation}</p>
      {item.dictionary_refs.length > 0 && (
        <p className="muted source-note">
          Dictionary:{" "}
          {item.dictionary_refs
            .map((r) => `${r.entry_id}, sense ${r.sense_index} (release ${r.dataset_version})`)
            .join("; ")}
        </p>
      )}
    </li>
  );
}
