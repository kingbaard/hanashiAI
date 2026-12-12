"use client";

import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";
import type { Session, Transcript, Turn, TurnAnalysis } from "@/lib/api/client";
import type { Reply } from "./aggregate";
import { ConversationTab, type SummaryView } from "./ConversationTab";
import { GrammarTab } from "./GrammarTab";
import { ReplyTab } from "./ReplyTab";
import { VocabularyTab } from "./VocabularyTab";

export const TABS = [
  { id: "conversation", label: "Conversation Analysis" },
  { id: "reply", label: "Reply Analysis" },
  { id: "vocabulary", label: "Vocabulary" },
  { id: "grammar", label: "Grammar" },
] as const;
export type Tab = (typeof TABS)[number]["id"];
export type Scope = "session" | "reply";

/** Where a link in one tab leads: a reply, optionally a finding or a span in it. */
export type Target = {
  turnId: string;
  itemId?: string | null;
  span?: { start_cp: number; end_cp: number; revision_no: number } | null;
};

export type PanelState = {
  tab: Tab;
  scope: Scope;
  itemId: string | null;
  span: Target["span"];
  /** A link was followed: the opened reply takes focus once (not on load or Prev/Next). */
  focusPending: boolean;
};

/**
 * The right-hand analysis panel (M7; PRD §3, FR-018, FR-030): a reply selector shared by all
 * tabs and the four tabs. Every link between tabs goes through ``onOpen``, which selects the
 * reply and the finding or span, so the selection is the same everywhere.
 */
export function AnalysisPanel({
  session,
  turns,
  replies,
  selected,
  analyses,
  summary,
  state,
  furigana,
  onSelectReply,
  onState,
  onOpen,
  onTranscript,
  onClose,
}: {
  session: Session;
  turns: Turn[];
  replies: Reply[];
  selected: Reply | null;
  analyses: Map<string, TurnAnalysis>;
  summary: SummaryView;
  state: PanelState;
  furigana: boolean;
  onSelectReply: (turnId: string) => void;
  onState: (change: Partial<PanelState>) => void;
  onOpen: (target: Target) => void;
  onTranscript: (transcript: Transcript) => void;
  /** While talking, the panel can be closed; in a review it is always there. */
  onClose?: () => void;
}) {
  const id = useId();
  const tabs = useRef(new Map<Tab, HTMLButtonElement>());

  function onTabKey(event: KeyboardEvent<HTMLButtonElement>) {
    const index = TABS.findIndex((t) => t.id === state.tab);
    const next =
      event.key === "ArrowRight"
        ? (index + 1) % TABS.length
        : event.key === "ArrowLeft"
          ? (index - 1 + TABS.length) % TABS.length
          : event.key === "Home"
            ? 0
            : event.key === "End"
              ? TABS.length - 1
              : null;
    if (next === null) return;
    event.preventDefault();
    const tab = TABS[next]!.id;
    onState({ tab });
    tabs.current.get(tab)?.focus();
  }

  let panel: ReactNode;
  if (state.tab === "conversation") {
    panel = (
      <ConversationTab
        session={session}
        turns={turns}
        replies={replies}
        analyses={analyses}
        summary={summary}
        furigana={furigana}
        onOpen={onOpen}
      />
    );
  } else if (state.tab === "reply") {
    panel = selected ? (
      <ReplyTab
        key={selected.turn.id}
        reply={selected}
        total={replies.length}
        furigana={furigana}
        itemId={state.itemId}
        span={state.span}
        focusPending={state.focusPending}
        onFocused={() => onState({ focusPending: false })}
        onItem={(itemId) => onState({ itemId, span: null })}
        onTranscript={onTranscript}
      />
    ) : (
      <p className="muted">Your replies will appear here once you have said something.</p>
    );
  } else {
    const Tab = state.tab === "vocabulary" ? VocabularyTab : GrammarTab;
    panel = (
      <>
        <ScopeSwitch
          scope={state.scope}
          selected={selected}
          onScope={(scope) => onState({ scope })}
        />
        <Tab
          sessionId={session.id}
          replies={replies}
          scopeReply={state.scope === "reply" ? selected : null}
          analyses={analyses}
          onOpen={onOpen}
        />
      </>
    );
  }

  return (
    <section
      className="analysis-panel"
      aria-labelledby={`${id}-h`}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !onClose) return;
        event.preventDefault();
        event.stopPropagation(); // Esc here must not stop a hands-free conversation
        onClose();
      }}
    >
      <div className="analysis-head">
        <h2 id={`${id}-h`}>Analysis</h2>
        <ReplySelector replies={replies} selected={selected} onSelect={onSelectReply} />
        {onClose && (
          <button
            type="button"
            className="quiet icon-button"
            aria-label="Close analysis"
            title="Close"
            onClick={onClose}
          >
            <X aria-hidden="true" size={20} />
          </button>
        )}
      </div>
      <div role="tablist" aria-label="Analysis views" className="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            ref={(el) => {
              if (el) tabs.current.set(t.id, el);
              else tabs.current.delete(t.id);
            }}
            type="button"
            role="tab"
            id={`${id}-tab-${t.id}`}
            aria-selected={state.tab === t.id}
            aria-controls={`${id}-panel`}
            tabIndex={state.tab === t.id ? 0 : -1}
            onClick={() => onState({ tab: t.id })}
            onKeyDown={onTabKey}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`${id}-panel`}
        aria-labelledby={`${id}-tab-${state.tab}`}
        className="tabpanel"
      >
        {panel}
      </div>
    </section>
  );
}

function preview(text: string | null, length = 18): string {
  const chars = Array.from(text ?? "");
  return chars.length > length ? `${chars.slice(0, length).join("")}…` : chars.join("");
}

/** FR-030: chronological selector with previous/next. */
function ReplySelector({
  replies,
  selected,
  onSelect,
}: {
  replies: Reply[];
  selected: Reply | null;
  onSelect: (turnId: string) => void;
}) {
  const id = useId();
  if (replies.length === 0) return null;
  const index = selected ? selected.number - 1 : -1;
  return (
    <div className="reply-selector" role="group" aria-label="Selected reply">
      <button
        type="button"
        onClick={() => onSelect(replies[index - 1]!.turn.id)}
        disabled={index <= 0}
        aria-label="Previous reply"
      >
        <ChevronLeft aria-hidden="true" size={18} />
      </button>
      <label htmlFor={`${id}-select`} className="visually-hidden">
        Reply
      </label>
      <select
        id={`${id}-select`}
        value={selected?.turn.id ?? ""}
        onChange={(e) => onSelect(e.target.value)}
      >
        {replies.map((r) => (
          <option key={r.turn.id} value={r.turn.id}>
            {`Reply ${r.number} of ${replies.length}: ${preview(r.turn.text)}`}
          </option>
        ))}
      </select>
      <button
        type="button"
        onClick={() => onSelect(replies[index + 1]!.turn.id)}
        disabled={index < 0 || index >= replies.length - 1}
        aria-label="Next reply"
      >
        <ChevronRight aria-hidden="true" size={18} />
      </button>
    </div>
  );
}

function ScopeSwitch({
  scope,
  selected,
  onScope,
}: {
  scope: Scope;
  selected: Reply | null;
  onScope: (scope: Scope) => void;
}) {
  const name = useId();
  return (
    <fieldset className="scope-switch">
      <legend>Show</legend>
      <label className="inline-field">
        <input
          type="radio"
          name={name}
          checked={scope === "session"}
          onChange={() => onScope("session")}
        />
        <span>Whole session</span>
      </label>
      <label className="inline-field">
        <input
          type="radio"
          name={name}
          checked={scope === "reply"}
          disabled={!selected}
          onChange={() => onScope("reply")}
        />
        <span>{selected ? `Reply ${selected.number} only` : "Selected reply only"}</span>
      </label>
    </fieldset>
  );
}
