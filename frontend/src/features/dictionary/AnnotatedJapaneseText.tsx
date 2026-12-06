"use client";

import { Fragment, useEffect, useRef, useState } from "react";
import { api, type TurnTokens, type Word } from "@/lib/api/client";
import { WordLookup } from "./WordLookup";

/** Code-point slice (API offsets are Unicode code points, not UTF-16 indices; TDD §4.2). */
export function cpSlice(text: string, start: number, end?: number): string {
  return Array.from(text).slice(start, end).join("");
}

/**
 * Japanese text with optional furigana and clickable words (M5; FR-031, FR-075, AT-05).
 *
 * Annotations are fetched for this exact text (a transcript revision or a reply). They are shown
 * only if their text is identical to what is displayed; otherwise, while loading, or if the
 * tokenizer is unavailable, the plain text is shown, so a highlight can never point into an
 * outdated transcript.
 */
export function AnnotatedJapaneseText({
  turnId,
  text,
  revisionNo,
  furigana,
}: {
  turnId: string;
  text: string;
  /** Learner turns: the transcript revision being displayed. */
  revisionNo: number | null;
  furigana: boolean;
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

  if (!tokens || tokens.text !== text) {
    return (
      <p className="turn-text" lang="ja">
        {text}
      </p>
    );
  }

  function close() {
    const index = open;
    setOpen(null);
    if (index !== null) buttons.current.get(index)?.focus();
  }

  const parts: React.ReactNode[] = [];
  let cursor = 0;
  tokens.words.forEach((word, index) => {
    if (word.start_cp > cursor) parts.push(cpSlice(text, cursor, word.start_cp));
    cursor = word.end_cp;
    const content = <Furigana word={word} show={furigana} />;
    parts.push(
      word.lookup ? (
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
        </button>
      ) : (
        <Fragment key={index}>{content}</Fragment>
      ),
    );
  });
  if (cursor < Array.from(text).length) parts.push(cpSlice(text, cursor));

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
