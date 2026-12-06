"use client";

import type { Session, Turn, TurnAnalysis } from "@/lib/api/client";
import { CATEGORY_LABELS } from "@/features/analysis/ReplyAnalysis";
import { REGISTER_LABELS } from "@/lib/labels";
import { duration, overview, type Finding, type Reply } from "./aggregate";
import type { Target } from "./AnalysisPanel";

/**
 * Conversation Analysis (M7; PRD §3.2, FR-041–043). Facts and counts only: every count is the
 * list of verified findings it is made from, each opening its reply with the finding selected.
 * The written conversation summary is generated when the session ends (M8) and is not shown or
 * imitated here.
 */
export function ConversationTab({
  session,
  turns,
  replies,
  analyses,
  onOpen,
}: {
  session: Session;
  turns: Turn[];
  replies: Reply[];
  analyses: Map<string, TurnAnalysis>;
  onOpen: (target: Target) => void;
}) {
  const o = overview(replies, analyses);
  const last = turns.at(-1)?.created_at;
  const end = session.ended_at ?? last;

  return (
    <div className="conversation-tab">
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
        Counts include only verified feedback on the current text of each reply. A written summary
        of the conversation is not available yet.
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
