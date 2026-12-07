import type { FeedbackItem, Turn, TurnAnalysis } from "@/lib/api/client";

export const CATEGORIES = [
  "grammar",
  "naturalness",
  "register",
  "loanword_usage",
  "responsiveness",
] as const;
export type Category = (typeof CATEGORIES)[number];

/** A learner reply in conversation order: "reply 3" is the third thing the learner said. */
export type Reply = { turn: Turn; number: number };

export function learnerReplies(turns: Turn[] | null): Reply[] {
  return (turns ?? [])
    .filter((t) => t.speaker === "learner" && t.text && t.revision_no !== null)
    .map((turn, i) => ({ turn, number: i + 1 }));
}

/** The analysis applies to exactly the reply's current text (else it is ignored: never stale). */
export function isCurrent(
  analysis: TurnAnalysis | undefined,
  turn: Turn,
): analysis is TurnAnalysis {
  return (
    !!analysis &&
    analysis.turn_id === turn.id &&
    analysis.revision_no === turn.revision_no &&
    analysis.text === turn.text
  );
}

export type Finding = { reply: Reply; item: FeedbackItem };

export type CategorySummary = {
  category: Category;
  corrections: Finding[];
  suggestions: Finding[];
  uncertain: Finding[];
  /** Replies analyzed where this category had nothing to point out. */
  clearReplies: number;
};

export type Overview = {
  replies: number;
  analyzed: number;
  waiting: number;
  failed: number;
  categories: CategorySummary[];
  /** At most three: the categories with the most verified corrections, then suggestions. */
  practice: CategorySummary[];
  /** Categories with no points at all in any analyzed reply. */
  clear: Category[];
};

/**
 * Counts for the conversation overview (M7; FR-042, FR-043). Only verified findings
 * (``items``; withheld points are not mistakes) of completed analyses of the current text are
 * counted, and every count keeps the findings it was made from, so each links to its reply.
 */
export function overview(replies: Reply[], analyses: Map<string, TurnAnalysis>): Overview {
  const categories: CategorySummary[] = CATEGORIES.map((category) => ({
    category,
    corrections: [],
    suggestions: [],
    uncertain: [],
    clearReplies: 0,
  }));
  let analyzed = 0;
  let waiting = 0;
  let failed = 0;
  for (const reply of replies) {
    const a = analyses.get(reply.turn.id);
    if (!isCurrent(a, reply.turn) || a.state === "pending" || a.state === "stale") {
      waiting += 1;
      continue;
    }
    if (a.state !== "completed") {
      failed += a.state === "failed" ? 1 : 0;
      continue;
    }
    analyzed += 1;
    for (const summary of categories) {
      const items = a.items.filter((i) => i.category === summary.category);
      if (!items.some((i) => i.disposition !== "correct")) summary.clearReplies += 1;
      for (const item of items) {
        const finding = { reply, item };
        if (item.disposition === "correction") summary.corrections.push(finding);
        else if (item.disposition === "suggestion") summary.suggestions.push(finding);
        else if (item.disposition === "uncertain") summary.uncertain.push(finding);
      }
    }
  }
  const practice = categories
    .filter((c) => c.corrections.length + c.suggestions.length > 0)
    .sort(
      (a, b) =>
        b.corrections.length - a.corrections.length ||
        b.suggestions.length - a.suggestions.length ||
        CATEGORIES.indexOf(a.category) - CATEGORIES.indexOf(b.category),
    )
    .slice(0, 3);
  const clear =
    analyzed === 0
      ? []
      : categories.filter((c) => c.clearReplies === analyzed).map((c) => c.category);
  return { replies: replies.length, analyzed, waiting, failed, categories, practice, clear };
}

/** "12 min" between the first turn and the end (or the latest turn while it continues). */
export function duration(startIso: string, endIso: string): string {
  const minutes = Math.max(0, Math.round((Date.parse(endIso) - Date.parse(startIso)) / 60000));
  if (minutes < 1) return "under a minute";
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}
