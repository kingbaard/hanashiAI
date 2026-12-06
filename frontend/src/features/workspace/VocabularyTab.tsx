"use client";

import Link from "next/link";
import type { Occurrence, TurnAnalysis } from "@/lib/api/client";
import type { Reply } from "./aggregate";
import type { Target } from "./AnalysisPanel";
import { useSessionView } from "./useSessionInsights";

export const POS_LABELS: Record<string, string> = {
  名詞: "noun",
  動詞: "verb",
  形容詞: "い-adjective",
  形状詞: "な-adjective",
  副詞: "adverb",
  連体詞: "pre-noun adjectival",
  接続詞: "conjunction",
  感動詞: "interjection",
};

/**
 * Keeps only spans of the replies in scope, and only for their current revision, so a link
 * can never point into an outdated transcript (or into another reply when one is selected).
 */
export function inScope(
  occurrences: Occurrence[],
  replies: Reply[],
  scopeReply: Reply | null,
): { occurrence: Occurrence; reply: Reply }[] {
  const byId = new Map(replies.map((r) => [r.turn.id, r]));
  return occurrences.flatMap((occurrence) => {
    const reply = byId.get(occurrence.turn_id);
    if (!reply || reply.turn.revision_no !== occurrence.revision_no) return [];
    if (scopeReply && scopeReply.turn.id !== reply.turn.id) return [];
    return [{ occurrence, reply }];
  });
}

/** Vocabulary (M7; FR-050–052): the words of the learner's replies with dictionary data. */
export function VocabularyTab({
  sessionId,
  replies,
  scopeReply,
  onOpen,
}: {
  sessionId: string;
  replies: Reply[];
  scopeReply: Reply | null;
  analyses: Map<string, TurnAnalysis>;
  onOpen: (target: Target) => void;
}) {
  const { data, loading, error } = useSessionView("vocabulary", sessionId, replies, true);
  if (!data) {
    return error ? (
      <p role="alert">The vocabulary could not be loaded.</p>
    ) : (
      <p className="muted" role="status">
        Loading vocabulary…
      </p>
    );
  }
  const rows = data.items
    .map((item) => ({ item, uses: inScope(item.occurrences, replies, scopeReply) }))
    .filter((row) => row.uses.length > 0);
  const prov = data.provenance;

  return (
    <div className="vocabulary-tab">
      <p className="muted" role="status">
        {loading
          ? "Updating…"
          : `${rows.length} word${rows.length === 1 ? "" : "s"} ${
              scopeReply ? `in reply ${scopeReply.number}` : "in your replies"
            }`}
      </p>
      {rows.length > 0 && (
        <table className="vocab-table">
          <caption className="visually-hidden">Words you used</caption>
          <thead>
            <tr>
              <th scope="col">Word</th>
              <th scope="col">Meaning</th>
              <th scope="col">Type</th>
              <th scope="col">Used in</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ item, uses }) => {
              const sense = item.entry?.senses[0];
              return (
                <tr key={`${item.lemma}:${item.pos[0]}`}>
                  <th scope="row">
                    <span lang="ja" className="vocab-word">
                      {item.lemma}
                    </span>
                    {item.reading && item.reading !== item.lemma && (
                      <span lang="ja" className="muted vocab-reading">
                        {" "}
                        {item.reading}
                      </span>
                    )}
                  </th>
                  <td>
                    {sense ? (
                      <>
                        {sense.glosses.slice(0, 3).join("; ")}
                        {item.other_candidates > 0 && (
                          <span className="muted">
                            {" "}
                            (one of {item.other_candidates + 1} dictionary entries; open the word
                            for the others)
                          </span>
                        )}
                      </>
                    ) : (
                      <span className="muted">No dictionary entry found</span>
                    )}
                  </td>
                  <td>{POS_LABELS[item.pos[0] ?? ""] ?? item.pos[0]}</td>
                  <td>
                    <ul className="use-links">
                      {uses.map(({ occurrence, reply }) => (
                        <li key={`${occurrence.turn_id}:${occurrence.start_cp}`}>
                          <button
                            type="button"
                            className="link-button"
                            onClick={() =>
                              onOpen({
                                turnId: reply.turn.id,
                                span: {
                                  start_cp: occurrence.start_cp,
                                  end_cp: occurrence.end_cp,
                                  revision_no: occurrence.revision_no,
                                },
                              })
                            }
                          >
                            Reply {reply.number}: <span lang="ja">{occurrence.surface}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <p className="muted source-note">
        {prov.is_fixture ? "Test dictionary (fixture data, not JMdict)" : prov.name}, release{" "}
        {prov.dataset_version}. Meanings are the first dictionary sense and may not be the one you
        meant. <Link href="/dictionary">Search the dictionary</Link> ·{" "}
        <Link href="/sources">Sources</Link>
      </p>
    </div>
  );
}
