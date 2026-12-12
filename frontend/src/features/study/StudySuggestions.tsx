"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { RubyText } from "@/components/ui/RubyText";
import {
  api,
  errorMessage,
  type StudySuggestions as Suggestions,
  type SuggestedStudyItem,
} from "@/lib/api/client";
import { loaded, useStudyLists, type Loaded } from "./useStudyLists";

function getSuggestions(sessionId: string): Promise<Loaded<Suggestions>> {
  return loaded(
    api.GET("/api/v1/sessions/{session_id}/study-suggestions", {
      params: { path: { session_id: sessionId } },
    }),
    (d) => d,
    "the words to practise",
  );
}

const POLL_MS = 3000;

/**
 * Words to practise after a session (ADR 032). The model picks them; each is a word from this
 * conversation that the dictionary has, with the dictionary's meaning. The learner chooses which
 * to save, and to which list.
 */
export function StudySuggestions({
  sessionId,
  ended,
  furigana,
}: {
  sessionId: string;
  ended: boolean;
  furigana: boolean;
}) {
  return ended ? <Suggested sessionId={sessionId} furigana={furigana} /> : null;
}

function Suggested({ sessionId, furigana }: { sessionId: string; furigana: boolean }) {
  const [found, setFound] = useState<Suggestions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [listId, setListId] = useState<string>("");
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { lists, reload } = useStudyLists();
  const vocabulary = lists?.filter((l) => l.kind === "vocabulary") ?? [];
  const target = vocabulary.find((l) => l.id === listId) ?? vocabulary[0];
  const grammarTarget = lists?.find((l) => l.kind === "grammar");
  const targetFor = (item: SuggestedStudyItem) =>
    item.kind === "grammar" ? grammarTarget : target;

  const apply = useCallback((got: Loaded<Suggestions>) => {
    if ("data" in got) {
      setFound(got.data);
      setError(null);
    } else setError(got.error);
  }, []);
  const load = useCallback(() => getSuggestions(sessionId).then(apply), [apply, sessionId]);

  useEffect(() => {
    let cancelled = false;
    void getSuggestions(sessionId).then((got) => !cancelled && apply(got));
    return () => {
      cancelled = true;
    };
  }, [apply, sessionId]);

  useEffect(() => {
    if (found?.state !== "pending") return;
    const timer = setTimeout(() => void load(), POLL_MS);
    return () => clearTimeout(timer);
  }, [found, load]);

  const key = (i: { entry_id: string; sense_index: number }) => `${i.entry_id}#${i.sense_index}`;
  const isSaved = (i: SuggestedStudyItem) => {
    const t = targetFor(i);
    return t ? i.saved_in.includes(t.id) : false;
  };
  const fresh = found?.items.filter((i) => !isSaved(i)) ?? [];
  const picked = found?.items.filter((i) => chosen.has(key(i))) ?? [];
  const pickedLists = [...new Set(picked.map((i) => targetFor(i)?.name ?? "a list"))];

  async function askAgain() {
    setBusy(true);
    try {
      const { data, error: failure } = await api.POST(
        "/api/v1/sessions/{session_id}/study-suggestions",
        {
          params: { path: { session_id: sessionId } },
        },
      );
      if (data) setFound(data);
      else setError(errorMessage(failure, "Could not ask again."));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!found) return;
    setBusy(true);
    const saved = new Map<string, number>();
    const failed: string[] = [];
    for (const item of picked) {
      const list = targetFor(item);
      if (!list) {
        failed.push(item.expression);
        continue;
      }
      try {
        const { data, error: failure } = await api.POST("/api/v1/study/items", {
          body: {
            list_id: list.id,
            entry_id: item.entry_id,
            sense_index: item.sense_index,
            source_turn_id: item.source_turn_id,
            note: item.reason.slice(0, 240),
          },
        });
        const code = (failure as { error?: { code?: string } } | undefined)?.error?.code;
        if (data || code === "already_in_list")
          saved.set(list.name, (saved.get(list.name) ?? 0) + 1);
        else failed.push(item.expression);
      } catch {
        failed.push(item.expression);
      }
    }
    setChosen(new Set());
    setNote(
      [...saved].map(([name, n]) => `${n} saved to ${name}.`).join(" ") +
        (failed.length ? ` Not saved: ${failed.join("、")}.` : ""),
    );
    await Promise.all([load(), reload()]);
    setBusy(false);
  }

  function group(title: string, items: SuggestedStudyItem[]) {
    if (items.length === 0) return null;
    return (
      <>
        <h4>{title}</h4>
        <ul className="study-suggestion-list">
          {items.map((item) => {
            const done = isSaved(item);
            return (
              <li key={key(item)}>
                <label>
                  <input
                    type="checkbox"
                    disabled={done || busy}
                    checked={done || chosen.has(key(item))}
                    onChange={(e) => {
                      const next = new Set(chosen);
                      if (e.target.checked) next.add(key(item));
                      else next.delete(key(item));
                      setChosen(next);
                    }}
                  />{" "}
                  <span lang="ja" className="study-word">
                    <RubyText ruby={item.ruby} furigana={furigana} />
                  </span>{" "}
                  <span>{item.meaning}</span>
                  {done && <span className="muted"> · saved</span>}
                </label>
                <p className="muted study-reason">{item.reason}</p>
                {item.source_sentence && (
                  <p lang="ja" className="study-source">
                    {item.source_sentence}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      </>
    );
  }

  return (
    <section className="study-suggestions" aria-labelledby={`study-${sessionId}`}>
      <h3 id={`study-${sessionId}`}>To practise</h3>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!found ? (
        !error && <p className="muted">Loading…</p>
      ) : found.state === "pending" || found.state === "none" ? (
        <p className="muted" role="status">
          Choosing words and grammar from this conversation…
        </p>
      ) : found.state === "failed" ? (
        <p>
          Nothing could be suggested this time.{" "}
          <button type="button" className="link-button" disabled={busy} onClick={askAgain}>
            Try again
          </button>
        </p>
      ) : found.items.length === 0 ? (
        <p className="muted">
          Nothing to suggest from this conversation.{" "}
          <button type="button" className="link-button" disabled={busy} onClick={askAgain}>
            Ask again
          </button>
        </p>
      ) : (
        <>
          <p className="muted">
            Suggested by the AI from what was said; the meanings are the dictionary&apos;s and the
            grammar explanations the app&apos;s own. Choose the ones you want to learn.
            {found.is_fixture && " (Test data from a stand-in model.)"}
          </p>
          {group(
            "Words",
            found.items.filter((i) => i.kind === "vocabulary"),
          )}
          {group(
            "Grammar",
            found.items.filter((i) => i.kind === "grammar"),
          )}
          <div className="study-save">
            {vocabulary.length > 1 && (
              <label>
                Word list{" "}
                <select value={target?.id ?? ""} onChange={(e) => setListId(e.target.value)}>
                  {vocabulary.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <button
              type="button"
              className="button"
              disabled={busy || chosen.size === 0}
              onClick={save}
            >
              Save {chosen.size || ""}
              {pickedLists.length === 1 ? ` to ${pickedLists[0]}` : ""}
            </button>
            {fresh.length > 0 && chosen.size === 0 && (
              <button
                type="button"
                className="link-button"
                onClick={() => setChosen(new Set(fresh.map(key)))}
              >
                Choose all
              </button>
            )}
            <Link href="/study">Open your study page</Link>
          </div>
          {note && (
            <p role="status" className="muted">
              {note}
            </p>
          )}
          {found.dropped > 0 && (
            <p className="muted">
              {found.dropped} more {found.dropped === 1 ? "suggestion was" : "suggestions were"}{" "}
              left out: not said in this conversation, or not in the dictionary or the grammar list.
            </p>
          )}
        </>
      )}
    </section>
  );
}
