"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { api, type TurnTokens, type Word } from "@/lib/api/client";
import { WordLookup } from "./WordLookup";

/** Code-point slice (API offsets are Unicode code points, not UTF-16 indices; TDD §4.2). */
export function cpSlice(text: string, start: number, end?: number): string {
  return Array.from(text).slice(start, end).join("");
}

/**
 * A span to mark in the text: a feedback point (numbered, with a button that selects it) or a
 * place linked from another tab (no number). Offsets are code points into exactly this text.
 */
export type Highlight = {
  id: string;
  start_cp: number;
  end_cp: number;
  /** Shown after the span as a button; null for an unnumbered mark. */
  number: number | null;
  /** Accessible name of the marker button. */
  label: string;
  kind: string;
  selected: boolean;
};

/**
 * Japanese text with optional furigana and clickable words (M5; FR-031, FR-075, AT-05).
 *
 * Annotations are fetched for this exact text (a transcript revision or a reply). They are shown
 * only if their text is identical to what is displayed; otherwise, while loading, or if the
 * tokenizer is unavailable, the plain text is shown, so a highlight can never point into an
 * outdated transcript.
 *
 * Highlights (M7) mark whole words: a word is marked when it overlaps a highlight (the exact
 * span is quoted in the finding itself). Without tokens they mark the exact characters.
 */
export function AnnotatedJapaneseText({
  turnId,
  text,
  revisionNo,
  furigana,
  highlights = [],
  onSelectHighlight,
}: {
  turnId: string;
  text: string;
  /** Learner turns: the transcript revision being displayed. */
  revisionNo: number | null;
  furigana: boolean;
  highlights?: Highlight[];
  onSelectHighlight?: (id: string) => void;
}) {
  const [tokens, setTokens] = useState<TurnTokens | null>(null);
  // The open word, for this exact text only: an edit closes it without an effect.
  const key = `${turnId}:${revisionNo}:${text}`;
  const [opened, setOpened] = useState<{ key: string; index: number } | null>(null);
  const open = opened?.key === key ? opened.index : null;
  const setOpen = (index: number | null) => setOpened(index === null ? null : { key, index });
  const buttons = useRef(new Map<number, HTMLButtonElement>());

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/api/v1/turns/{turn_id}/tokens", {
        params: {
          path: { turn_id: turnId },
          query: revisionNo !== null ? { revision_no: revisionNo } : {},
        },
      })
      .then(({ data }) => !cancelled && setTokens(data ?? null))
      .catch(() => !cancelled && setTokens(null));
    return () => {
      cancelled = true;
    };
  }, [turnId, revisionNo, text]);

  const marker = (h: Highlight) =>
    h.number !== null && (
      <button
        key={`m-${h.id}`}
        type="button"
        className={`hl-marker hl-marker-${h.kind}`}
        aria-pressed={h.selected}
        aria-label={h.label}
        onClick={() => onSelectHighlight?.(h.id)}
      >
        {h.number}
      </button>
    );

  if (!tokens || tokens.text !== text) {
    return (
      <p className="turn-text" lang="ja">
        {highlights.length ? plainWithHighlights(text, highlights, marker) : text}
      </p>
    );
  }

  function close() {
    const index = open;
    setOpen(null);
    if (index !== null) buttons.current.get(index)?.focus();
  }

  const parts: React.ReactNode[] = [];
  /** Adds what is not a word. Closing punctuation stays on the line of the word before it:
   * the browser would otherwise break between a word's button and a lone "？". */
  function addRest(key: string, rest: string, content: React.ReactNode = rest) {
    const before = parts.at(-1);
    if (!/^[、。，．？！?!,.…」』）)ー〜～]/.test(rest) || before === undefined) {
      parts.push(content);
      return;
    }
    parts[parts.length - 1] = (
      <span key={key} className="nowrap">
        {before}
        {content}
      </span>
    );
  }
  let cursor = 0;
  const placed = new Set<string>();
  tokens.words.forEach((word, index) => {
    if (word.start_cp > cursor) addRest(`gap-${index}`, cpSlice(text, cursor, word.start_cp));
    cursor = word.end_cp;
    const over = highlights.filter((h) => h.start_cp < word.end_cp && h.end_cp > word.start_cp);
    const plain = <Furigana word={word} show={furigana} />;
    const content = over.length ? <mark className={markClass(over)}>{plain}</mark> : plain;
    if (!word.lookup) {
      addRest(`rest-${index}`, word.surface, <Fragment key={index}>{content}</Fragment>);
    } else {
      parts.push(
        <button
          key={index}
          type="button"
          className={open === index ? "word word-open" : "word"}
          aria-label={word.surface}
          aria-haspopup="dialog"
          aria-expanded={open === index}
          ref={(el) => {
            if (el) buttons.current.set(index, el);
            else buttons.current.delete(index);
          }}
          onClick={() => setOpen(open === index ? null : index)}
        >
          {content}
        </button>,
      );
    }
    // A point's marker follows the last word it covers.
    for (const h of over) {
      if (h.end_cp <= word.end_cp && !placed.has(h.id)) {
        placed.add(h.id);
        parts.push(marker(h));
      }
    }
  });
  if (cursor < Array.from(text).length) addRest("gap-end", cpSlice(text, cursor));
  highlights.filter((h) => !placed.has(h.id)).forEach((h) => parts.push(marker(h)));

  const word = open !== null ? tokens.words[open] : undefined;
  return (
    <>
      <p className="turn-text" lang="ja">
        {parts}
      </p>
      {word && <WordLookup key={open} word={word} onClose={close} />}
    </>
  );
}

function Furigana({ word, show }: { word: Word; show: boolean }) {
  if (!show) return <>{word.surface}</>;
  return (
    <>
      {word.ruby.map((r, i) =>
        r.reading ? (
          <ruby key={i}>
            {r.text}
            <rp>(</rp>
            <rt>{r.reading}</rt>
            <rp>)</rp>
          </ruby>
        ) : (
          <Fragment key={i}>{r.text}</Fragment>
        ),
      )}
    </>
  );
}

function markClass(over: Highlight[]): string {
  const selected = over.some((h) => h.selected);
  return `hl hl-${over[0]!.kind}${selected ? " hl-selected" : ""}`;
}

/** Exact-character marks on plain text (no tokens yet). Overlapping highlights merge. */
function plainWithHighlights(
  text: string,
  highlights: Highlight[],
  marker: (h: Highlight) => React.ReactNode,
): React.ReactNode[] {
  const chars = Array.from(text);
  const cuts = new Set([0, chars.length]);
  for (const h of highlights) {
    cuts.add(Math.max(0, Math.min(h.start_cp, chars.length)));
    cuts.add(Math.max(0, Math.min(h.end_cp, chars.length)));
  }
  const points = [...cuts].sort((a, b) => a - b);
  const out: React.ReactNode[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const [a, b] = [points[i]!, points[i + 1]!];
    const over = highlights.filter((h) => h.start_cp < b && h.end_cp > a);
    const piece = chars.slice(a, b).join("");
    out.push(
      over.length ? (
        <mark key={`s-${a}`} className={markClass(over)}>
          {piece}
        </mark>
      ) : (
        piece
      ),
    );
    for (const h of highlights) if (h.end_cp === b) out.push(marker(h));
  }
  return out;
}
