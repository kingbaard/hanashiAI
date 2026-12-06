"use client";

import { useEffect, useId, useRef } from "react";
import type { Transcript } from "@/lib/api/client";
import {
  CATEGORY_LABELS,
  DISPOSITION_LABELS,
  ReplyAnalysisView,
  useTurnAnalysis,
} from "@/features/analysis/ReplyAnalysis";
import { TranscriptEditor, transcriptLabel } from "@/features/conversation/TranscriptEditor";
import { AnnotatedJapaneseText, type Highlight } from "@/features/dictionary/AnnotatedJapaneseText";
import type { Reply } from "./aggregate";
import type { Target } from "./AnalysisPanel";

/**
 * Reply Analysis (M7; PRD §3.1, FR-031–035, FR-039): the learner's recording, the editable
 * transcript with furigana and the word inspector, and the feedback. Each located finding is
 * numbered in the transcript; selecting a number selects the finding and the reverse (FR-034).
 */
export function ReplyTab({
  reply,
  total,
  furigana,
  itemId,
  span,
  focusPending,
  onFocused,
  onItem,
  onTranscript,
  pollMs,
}: {
  reply: Reply;
  total: number;
  furigana: boolean;
  itemId: string | null;
  span: Target["span"];
  focusPending: boolean;
  onFocused: () => void;
  onItem: (itemId: string | null) => void;
  onTranscript: (transcript: Transcript) => void;
  pollMs?: number;
}) {
  const id = useId();
  const { turn, number } = reply;
  const text = turn.text ?? "";
  const state = useTurnAnalysis(turn.id, turn.revision_no, text, pollMs);
  const items = state.completed?.items ?? [];
  const heading = useRef<HTMLHeadingElement>(null);

  const highlights: Highlight[] = items.flatMap((item, index) =>
    item.start_cp !== null && item.end_cp !== null
      ? [
          {
            id: item.id,
            start_cp: item.start_cp,
            end_cp: item.end_cp,
            number: index + 1,
            label: `Point ${index + 1} in the transcript: ${DISPOSITION_LABELS[item.disposition]}, ${CATEGORY_LABELS[item.category]}`,
            kind: item.disposition,
            selected: item.id === itemId,
          },
        ]
      : [],
  );
  // A word or construction linked from Vocabulary or Grammar, if it is in this exact revision.
  if (span && span.revision_no === turn.revision_no) {
    highlights.push({
      id: "linked-span",
      start_cp: span.start_cp,
      end_cp: span.end_cp,
      number: null,
      label: "",
      kind: "linked",
      selected: true,
    });
  }

  // Wait for the analysis before focusing a finding that is about to appear.
  const selectedReady = !itemId || !!state.data || state.failed;
  // After following a link from another tab, focus the selected finding (or the heading) once.
  useEffect(() => {
    if (!focusPending || !selectedReady) return;
    (findingButton(itemId) ?? heading.current)?.focus();
    onFocused();
  }, [focusPending, itemId, selectedReady, onFocused]);

  function selectFromText(selectedId: string) {
    onItem(selectedId);
    findingButton(selectedId)?.focus();
  }

  const recording = turn.audio?.status === "ready" && turn.audio.url;
  return (
    <div className="reply-tab" aria-labelledby={`${id}-h`}>
      <h3 id={`${id}-h`} ref={heading} tabIndex={-1}>
        Reply {number} of {total}
        {transcriptLabel(turn) && <span className="muted"> · {transcriptLabel(turn)}</span>}
      </h3>
      {recording ? (
        <div className="turn-audio">
          <audio
            controls
            preload="none"
            src={turn.audio!.url!}
            aria-label={`Your recording, reply ${number}`}
          />
        </div>
      ) : (
        <p className="muted">
          {turn.input_mode === "text" ? "Typed reply: no recording." : "No recording available."}
        </p>
      )}
      <div className="reply-transcript">
        <TranscriptEditor
          turn={turn}
          onChange={onTranscript}
          display={
            <AnnotatedJapaneseText
              turnId={turn.id}
              text={text}
              revisionNo={turn.revision_no}
              furigana={furigana}
              highlights={highlights}
              onSelectHighlight={selectFromText}
            />
          }
        />
      </div>
      <p className="muted hint">
        Select a word for its dictionary entry
        {highlights.some((h) => h.number !== null) && "; a number selects that feedback point"}.
      </p>
      <h4>Feedback</h4>
      <ReplyAnalysisView state={state} expanded selectedItemId={itemId} onSelectItem={onItem} />
    </div>
  );
}

function findingButton(itemId: string | null): HTMLButtonElement | null {
  if (!itemId) return null;
  return (
    document
      .getElementById(`finding-${itemId}`)
      ?.querySelector<HTMLButtonElement>(".finding-select") ?? null
  );
}
