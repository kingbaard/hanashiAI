"use client";

import type { FeedbackItem, Occurrence, TurnAnalysis } from "@/lib/api/client";
import { DISPOSITION_LABELS } from "@/features/analysis/ReplyAnalysis";
import { isCurrent, type Reply } from "./aggregate";
import type { Target } from "./AnalysisPanel";
import { SaveSense } from "@/features/study/SaveSense";
import { useMyList } from "@/features/study/useStudyLists";
import { useSessionView } from "./useSessionInsights";
import { inScope } from "./VocabularyTab";

type Check = "flagged" | "clear" | "unchecked";

/** What the reply analysis says about the place a construction was used. */
function check(
  occurrence: Occurrence,
  reply: Reply,
  analyses: Map<string, TurnAnalysis>,
): { status: Check; item?: FeedbackItem } {
  const analysis = analyses.get(reply.turn.id);
  if (!isCurrent(analysis, reply.turn) || analysis.state !== "completed") {
    return { status: "unchecked" };
  }
  const item = analysis.items.find(
    (i) =>
      i.category === "grammar" &&
      i.disposition !== "correct" &&
      i.start_cp !== null &&
      i.end_cp !== null &&
      i.start_cp < occurrence.end_cp &&
      i.end_cp > occurrence.start_cp,
  );
  return item ? { status: "flagged", item } : { status: "clear" };
}

const CHECK_LABELS: Record<Check, string> = {
  flagged: "grammar point here",
  clear: "no grammar point found",
  unchecked: "not checked yet",
};

/**
 * Grammar (M7; FR-060, FR-061): points to improve from the reply analyses, and constructions
 * found in the replies by fixed tokenizer rules. Every claim links to a reply. Using a
 * construction is not called correct: each use shows what the analysis found at that place.
 */
export function GrammarTab({
  sessionId,
  replies,
  scopeReply,
  analyses,
  onOpen,
}: {
  sessionId: string;
  replies: Reply[];
  scopeReply: Reply | null;
  analyses: Map<string, TurnAnalysis>;
  onOpen: (target: Target) => void;
}) {
  const { data, loading, error } = useSessionView("grammar", sessionId, replies, true);
  const myGrammar = useMyList("grammar");

  const points = (scopeReply ? [scopeReply] : replies).flatMap((reply) => {
    const analysis = analyses.get(reply.turn.id);
    if (!isCurrent(analysis, reply.turn) || analysis.state !== "completed") return [];
    return analysis.items
      .filter((i) => i.category === "grammar" && i.disposition !== "correct")
      .map((item) => ({ reply, item }));
  });
  const patterns = (data?.patterns ?? [])
    .map((p) => ({ pattern: p, uses: inScope(p.occurrences, replies, scopeReply) }))
    .filter((p) => p.uses.length > 0);

  return (
    <div className="grammar-tab">
      <h3>Points to improve</h3>
      {points.length === 0 ? (
        <p className="muted">No grammar points in the analyzed replies{scopeReply && " here"}.</p>
      ) : (
        <ul className="finding-links">
          {points.map(({ reply, item }) => (
            <li key={item.id}>
              <span className="badge">{DISPOSITION_LABELS[item.disposition]}</span>{" "}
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
              </button>{" "}
              <span className="muted">{item.explanation}</span>
            </li>
          ))}
        </ul>
      )}

      <h3>Patterns you used</h3>
      {!data ? (
        error ? (
          <p role="alert">The grammar patterns could not be loaded.</p>
        ) : (
          <p className="muted" role="status">
            Loading…
          </p>
        )
      ) : patterns.length === 0 ? (
        <p className="muted">{loading ? "Updating…" : "None of the listed patterns found yet."}</p>
      ) : (
        <ul className="patterns">
          {patterns.map(({ pattern, uses }) => (
            <li key={pattern.id} className="pattern">
              <p className="pattern-head">
                <strong lang="ja">{pattern.label_ja}</strong> {pattern.label}{" "}
                <span className="muted">
                  · used {uses.length} time{uses.length === 1 ? "" : "s"}
                </span>
                {myGrammar && (
                  <>
                    {" "}
                    <SaveSense
                      listId={myGrammar.id}
                      listName={myGrammar.name}
                      entryId={pattern.id}
                      senseIndex={1}
                      sourceTurnId={uses[0]?.occurrence.turn_id}
                      label={pattern.label_ja}
                    />
                  </>
                )}
              </p>
              <p className="muted">{pattern.explanation}</p>
              <ul className="use-links">
                {uses.map(({ occurrence, reply }) => {
                  const result = check(occurrence, reply, analyses);
                  return (
                    <li key={`${occurrence.turn_id}:${occurrence.start_cp}`}>
                      <button
                        type="button"
                        className="link-button"
                        onClick={() =>
                          onOpen(
                            result.item
                              ? { turnId: reply.turn.id, itemId: result.item.id }
                              : {
                                  turnId: reply.turn.id,
                                  span: {
                                    start_cp: occurrence.start_cp,
                                    end_cp: occurrence.end_cp,
                                    revision_no: occurrence.revision_no,
                                  },
                                },
                          )
                        }
                      >
                        Reply {reply.number}: <span lang="ja">{occurrence.surface}</span>
                      </button>{" "}
                      <span className={`muted check-${result.status}`}>
                        ({CHECK_LABELS[result.status]})
                      </span>
                    </li>
                  );
                })}
              </ul>
            </li>
          ))}
        </ul>
      )}
      <p className="muted source-note">
        Patterns are found by fixed rules over the tokenizer&apos;s analysis{" "}
        {data && `(${data.detector})`}; this list covers common patterns only. “No grammar point
        found” means the analyzer did not flag that place, not a guarantee that it is correct.
      </p>
    </div>
  );
}
