"use client";

import { useEffect, useId, useRef, useState } from "react";
import { api, type FeedbackItem, type TurnAnalysis } from "@/lib/api/client";
import { cpSlice } from "@/features/dictionary/AnnotatedJapaneseText";

const POLL_MS = 1500;
const MAX_POLLS = 80; // about two minutes, then the learner can check again

export const CATEGORY_LABELS = {
  grammar: "Grammar",
  naturalness: "Naturalness",
  register: "Politeness level",
  loanword_usage: "English-derived words",
  responsiveness: "Answering your partner",
} as const;

const STATUS_LABELS = {
  ok: "OK",
  issues_found: "Points below",
  uncertain: "Unsure",
  not_assessed: "Not assessed",
} as const;

export const DISPOSITION_LABELS = {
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

export type AnalysisState = {
  /** The response for this turn and revision, if any (it may describe other text: see matches). */
  data?: TurnAnalysis;
  /** The data is an analysis of exactly the displayed text and revision. */
  matches: boolean;
  /** Completed analysis of exactly the displayed text: the only one whose findings are shown. */
  completed: TurnAnalysis | null;
  failed: boolean;
  gaveUp: boolean;
  retry: () => void;
  /** Asks the server to analyse the reply again after its analysis failed for good. */
  reanalyze: () => Promise<boolean>;
};

/**
 * Loads (and polls) the analysis of one learner reply (M6; FR-032–034). Findings count only for
 * exactly the displayed text and revision: after an edit the old findings disappear until the
 * new revision is analyzed (never stale feedback).
 */
export function useTurnAnalysis(
  turnId: string,
  revisionNo: number | null,
  text: string,
  pollMs = POLL_MS,
): AnalysisState {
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
  const matches = !!data && data.text === text && data.revision_no === revisionNo;
  return {
    data,
    matches,
    completed: matches && data.state === "completed" ? data : null,
    failed: !!current?.failed,
    gaveUp: !!current?.gaveUp,
    retry: () => setAttempt((n) => n + 1),
    reanalyze: async () => {
      const { data: again } = await api
        .POST("/api/v1/turns/{turn_id}/analysis/retry", { params: { path: { turn_id: turnId } } })
        .catch(() => ({ data: undefined }));
      // Polling resumes either way: on a 409 someone else already asked, and it shows that.
      setAttempt((n) => n + 1);
      return !!again;
    },
  };
}

/** One line saying where the feedback on a reply stands. */
export function analysisSummary(state: AnalysisState): string {
  const { data, matches } = state;
  if (state.failed) return "Feedback could not be loaded.";
  if (!data || !matches || data.state === "pending")
    return state.gaveUp ? "Feedback is taking a while." : "Checking your Japanese…";
  if (data.state === "stale") return "Updating feedback for your edit…";
  if (data.state === "failed")
    return "Feedback is not available for this reply. The conversation is not affected.";
  return summarize(data);
}

type Selection = {
  /** The finding selected in the transcript (M7, FR-034), if any. */
  selectedItemId?: string | null;
  onSelectItem?: (itemId: string | null) => void;
};

/**
 * Feedback on one learner reply (M6; FR-032–034, FR-039, FR-066): a one-line summary that opens
 * to the assessments and findings. It runs in the background, so a slow or failed analysis
 * never holds up the conversation.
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
  const state = useTurnAnalysis(turnId, revisionNo, text, pollMs);
  return <ReplyAnalysisView state={state} />;
}

/** The feedback for a loaded analysis state; ``expanded`` shows it open (Reply Analysis tab). */
export function ReplyAnalysisView({
  state,
  expanded = false,
  selectedItemId = null,
  onSelectItem,
}: { state: AnalysisState; expanded?: boolean } & Selection) {
  const id = useId();
  if (state.data?.state === "not_applicable") return null;
  const summary = analysisSummary(state);
  const completed = state.completed;
  const waiting = !state.failed && !completed && state.data?.state !== "failed";
  const body = completed && (
    <AnalysisBody
      analysis={completed}
      selectedItemId={selectedItemId}
      onSelectItem={onSelectItem}
    />
  );
  return (
    <div className="reply-analysis" aria-labelledby={`${id}-s`}>
      {completed && expanded ? (
        <>
          <p id={`${id}-s`} className="analysis-summary">
            {summary}
          </p>
          {body}
        </>
      ) : completed ? (
        <details>
          <summary id={`${id}-s`}>{summary}</summary>
          {body}
        </details>
      ) : (
        <p id={`${id}-s`} className="muted turn-state" role={waiting ? "status" : undefined}>
          {summary}{" "}
          {(state.gaveUp || state.failed) && (
            <button type="button" className="link-button" onClick={state.retry}>
              Check again
            </button>
          )}
          {!state.failed && state.matches && state.data?.state === "failed" && (
            <TryAgain onTry={state.reanalyze} />
          )}
        </p>
      )}
    </div>
  );
}

/** Asks for the reply to be analysed again; disabled while the request is on its way. */
function TryAgain({ onTry }: { onTry: () => Promise<boolean> }) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="link-button"
      disabled={busy}
      onClick={() => {
        setBusy(true);
        void onTry().finally(() => setBusy(false));
      }}
    >
      Try again
    </button>
  );
}

export function summarize(analysis: TurnAnalysis): string {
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

function AnalysisBody({
  analysis,
  selectedItemId,
  onSelectItem,
}: { analysis: TurnAnalysis } & Selection) {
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
          {analysis.items.map((item, index) => (
            <Finding
              key={item.id}
              item={item}
              number={index + 1}
              text={text}
              selected={item.id === selectedItemId}
              onSelect={onSelectItem}
            />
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

function Finding({
  item,
  number,
  text,
  selected,
  onSelect,
}: {
  item: FeedbackItem;
  number: number;
  text: string;
  selected: boolean;
  onSelect?: (itemId: string | null) => void;
}) {
  const { start_cp: start, end_cp: end } = item;
  const ref = useRef<HTMLLIElement>(null);
  // Selected from elsewhere (the transcript or the conversation overview): bring it into view.
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView?.({ block: "nearest" });
  }, [selected]);
  const head = (
    <>
      {onSelect && <span className="finding-number">{number}</span>}
      <span className="badge">{DISPOSITION_LABELS[item.disposition]}</span>{" "}
      <span className="muted">{CATEGORY_LABELS[item.category]}</span>
    </>
  );
  return (
    <li
      ref={ref}
      id={`finding-${item.id}`}
      className={`finding finding-${item.disposition}${selected ? " finding-selected" : ""}`}
    >
      <p className="finding-head">
        {onSelect ? (
          <button
            type="button"
            className="finding-select"
            aria-pressed={selected}
            aria-label={`Point ${number}: ${DISPOSITION_LABELS[item.disposition]}, ${CATEGORY_LABELS[item.category]}${selected ? "" : ". Show in the transcript"}`}
            onClick={() => onSelect(selected ? null : item.id)}
          >
            {head}
          </button>
        ) : (
          head
        )}
      </p>
      {item.partner_question && (
        <p className="finding-question">
          Your partner asked: <q lang="ja">{item.partner_question}</q>
        </p>
      )}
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
