"use client";

import { useState } from "react";
import type {
  Session,
  SessionObjectives,
  SessionSummary,
  Turn,
  TurnAnalysis,
} from "@/lib/api/client";
import { ObjectivesCard } from "@/features/scene/ObjectivesCard";
import { StudySuggestions } from "@/features/study/StudySuggestions";
import { StoryReview } from "./StoryReview";
import { CATEGORY_LABELS } from "@/features/analysis/ReplyAnalysis";
import { REGISTER_LABELS } from "@/lib/labels";
import { duration, overview, type Finding, type Reply } from "./aggregate";
import type { Target } from "./AnalysisPanel";

export type SummaryView = {
  summary: SessionSummary | null;
  error: boolean;
  retry: () => Promise<void>;
  /** The session's objectives and which were reached (ADR 011), if the learner asked for them. */
  objectives?: SessionObjectives | null;
};

/**
 * Conversation Analysis (M7, M8; PRD §3.2, FR-040–043). The written summary appears once the
 * session has ended, and only for the replies as they are now. Facts and counts are computed
 * here from the current analyses: every count is the list of verified findings it is made from,
 * each opening its reply with the finding selected.
 */
export function ConversationTab({
  session,
  turns,
  replies,
  analyses,
  summary,
  furigana = true,
  onOpen,
}: {
  session: Session;
  turns: Turn[];
  replies: Reply[];
  analyses: Map<string, TurnAnalysis>;
  summary: SummaryView;
  furigana?: boolean;
  onOpen: (target: Target) => void;
}) {
  const o = overview(replies, analyses);
  const last = turns.at(-1)?.created_at;
  const end = session.ended_at ?? last;
  const done = summary.summary?.state === "completed" ? summary.summary : null;

  return (
    <div className="conversation-tab">
      <SummarySection
        ended={session.status === "ended"}
        view={summary}
        replies={replies}
        onOpen={onOpen}
      />

      {session.scenario === "storytelling" && (
        <StoryReview sessionId={session.id} ended={session.status === "ended"} />
      )}

      <ObjectivesCard objectives={summary.objectives} heading="Objectives" />

      <StudySuggestions
        sessionId={session.id}
        ended={session.status === "ended"}
        furigana={furigana}
      />

      <h3>Session facts</h3>
      <dl className="facts">
        <div>
          <dt>Politeness level</dt>
          <dd>{REGISTER_LABELS[session.register]}</dd>
        </div>
        <div>
          <dt>Your replies</dt>
          <dd>{o.replies}</dd>
        </div>
        <div>
          <dt>Feedback ready</dt>
          <dd>
            {o.analyzed} of {o.replies}
            {o.waiting > 0 && ` (${o.waiting} still being checked)`}
            {o.failed > 0 && ` (${o.failed} could not be analyzed)`}
          </dd>
        </div>
        {done && done.topics.length > 0 && (
          <div>
            <dt>Topics</dt>
            <dd>{done.topics.join(", ")}</dd>
          </div>
        )}
        {end && (
          <div>
            <dt>Duration</dt>
            <dd>
              {duration(session.created_at, end)}
              {!session.ended_at && " so far"}
            </dd>
          </div>
        )}
      </dl>
      <p className="muted source-note">
        Counts include only verified feedback on the current text of each reply.
      </p>

      {o.replies === 0 ? (
        <p className="muted">Say something to start: your replies are analyzed as you go.</p>
      ) : o.analyzed === 0 ? (
        <p className="muted">No reply has been analyzed yet.</p>
      ) : (
        <>
          <h3>Practice next</h3>
          {o.practice.length === 0 ? (
            <p>No corrections or suggestions in the analyzed replies.</p>
          ) : (
            <ol className="practice">
              {o.practice.map((c) => (
                <li key={c.category}>
                  <strong>{CATEGORY_LABELS[c.category]}</strong>:{" "}
                  {counts(c.corrections.length, c.suggestions.length)}
                  <FindingLinks findings={[...c.corrections, ...c.suggestions]} onOpen={onOpen} />
                </li>
              ))}
            </ol>
          )}

          <h3>By category</h3>
          <table className="category-table">
            <caption className="visually-hidden">Verified feedback by category</caption>
            <thead>
              <tr>
                <th scope="col">Category</th>
                <th scope="col">Corrections</th>
                <th scope="col">Suggestions</th>
                <th scope="col">Unsure</th>
                <th scope="col">Nothing to point out</th>
              </tr>
            </thead>
            <tbody>
              {o.categories.map((c) => (
                <tr key={c.category}>
                  <th scope="row">{CATEGORY_LABELS[c.category]}</th>
                  <td>{c.corrections.length}</td>
                  <td>{c.suggestions.length}</td>
                  <td>{c.uncertain.length}</td>
                  <td>
                    {c.clearReplies} of {o.analyzed} replies
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {o.categories.some((c) => c.uncertain.length > 0) && (
            <>
              <h3>Unsure points</h3>
              <p className="muted">The analyzer was not sure; these are not counted as mistakes.</p>
              <FindingLinks findings={o.categories.flatMap((c) => c.uncertain)} onOpen={onOpen} />
            </>
          )}

          {o.clear.length > 0 && (
            <>
              <h3>Nothing pointed out</h3>
              <ul>
                {o.clear.map((c) => (
                  <li key={c}>
                    {CATEGORY_LABELS[c]}: in all {o.analyzed} analyzed{" "}
                    {o.analyzed === 1 ? "reply" : "replies"}
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </div>
  );
}

function counts(corrections: number, suggestions: number): string {
  const parts = [];
  if (corrections) parts.push(`${corrections} correction${corrections === 1 ? "" : "s"}`);
  if (suggestions) parts.push(`${suggestions} suggestion${suggestions === 1 ? "" : "s"}`);
  return parts.join(", ");
}

/** Each finding as a link to its reply with that finding selected. */
function FindingLinks({
  findings,
  onOpen,
}: {
  findings: Finding[];
  onOpen: (target: Target) => void;
}) {
  return (
    <ul className="finding-links">
      {findings.map(({ reply, item }) => (
        <li key={item.id}>
          <button
            type="button"
            className="link-button"
            onClick={() => onOpen({ turnId: reply.turn.id, itemId: item.id })}
          >
            Reply {reply.number}:{" "}
            <span lang="ja">
              {item.original_text}
              {item.suggestion && ` → ${item.suggestion}`}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function replyList(numbers: number[]): string {
  if (numbers.length === 1) return `reply ${numbers[0]}`;
  return `replies ${numbers.slice(0, -1).join(", ")} and ${numbers.at(-1)}`;
}

/** FR-040, FR-120: the written summary, never one made for replies that have changed since. */
function SummarySection({
  ended,
  view,
  replies,
  onOpen,
}: {
  ended: boolean;
  view: SummaryView;
  replies: Reply[];
  onOpen: (target: Target) => void;
}) {
  const [retrying, setRetrying] = useState(false);
  const s = view.summary;
  const number = (turnId: string) => replies.find((r) => r.turn.id === turnId)?.number;

  let body;
  if (!ended) {
    body = <p className="muted">A written summary is made when you end the session.</p>;
  } else if (!s) {
    body = (
      <p className="muted" role="status">
        {view.error ? "The summary could not be loaded." : "Loading the summary…"}
      </p>
    );
  } else if (s.state === "pending" || s.state === "stale" || s.state === "not_ended") {
    body = (
      <p className="muted" role="status">
        {s.state === "stale"
          ? "Updating the summary for your changed replies…"
          : "Writing the summary…"}
      </p>
    );
  } else if (s.state === "failed") {
    body = (
      <>
        <p role="alert">The summary could not be made.</p>
        <button
          type="button"
          disabled={retrying}
          onClick={async () => {
            setRetrying(true);
            await view.retry();
            setRetrying(false);
          }}
        >
          Try again
        </button>
      </>
    );
  } else {
    const unanalyzed = s.unanalyzed_turn_ids
      .map(number)
      .filter((n): n is number => n !== undefined);
    body = (
      <>
        <p>{s.recap}</p>
        {s.strengths.length > 0 && (
          <>
            <h4>What went well</h4>
            <ul className="strengths">
              {s.strengths.map((point, i) => (
                <li key={i}>
                  {point.text}{" "}
                  <span className="cited-replies">
                    {point.turn_ids.map((turnId) => {
                      const n = number(turnId);
                      return n === undefined ? null : (
                        <button
                          key={turnId}
                          type="button"
                          className="link-button"
                          onClick={() => onOpen({ turnId })}
                        >
                          Reply {n}
                        </button>
                      );
                    })}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
        {unanalyzed.length > 0 && (
          <p className="muted">
            {`The analysis of ${replyList(unanalyzed)} was not ready, so the summary does not comment on ${unanalyzed.length === 1 ? "its" : "their"} accuracy.`}
          </p>
        )}
        <p className="muted source-note">
          {s.provenance?.is_fixture
            ? "Test summary from the built-in fixture analyzer, not a language model."
            : `Written by ${s.provenance?.model_id ?? "the analysis model"} from your replies and their verified feedback. It can be wrong; the counts below come from the feedback itself.`}
        </p>
      </>
    );
  }

  return (
    <section className="summary" aria-label="Conversation summary">
      <h3>Summary</h3>
      {body}
    </section>
  );
}
