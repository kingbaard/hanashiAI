"use client";

import { useCallback, useEffect, useState } from "react";
import { RubyText } from "@/components/ui/RubyText";
import { useFuriganaPreference } from "@/features/conversation/ConversationPanel";
import { api, errorMessage, type StudyItem, type StudyList } from "@/lib/api/client";
import { Flashcards } from "./Flashcards";
import { loaded, useStudyLists } from "./useStudyLists";

type View =
  { mode: "lists" } | { mode: "list"; list: StudyList } | { mode: "review"; listId: string | null };

/** My study page (ADR 032): word lists with what is due, each list's words, and review. */
export function StudyView() {
  const { lists, error, reload } = useStudyLists();
  const [furigana] = useFuriganaPreference();
  const [view, setView] = useState<View>({ mode: "lists" });
  const back = useCallback(() => {
    setView({ mode: "lists" });
    void reload();
  }, [reload]);

  if (view.mode === "review")
    return <Flashcards listId={view.listId} furigana={furigana} onDone={back} />;
  if (view.mode === "list") {
    const list = lists?.find((l) => l.id === view.list.id) ?? view.list;
    return (
      <ListDetail
        list={list}
        furigana={furigana}
        onBack={back}
        onReview={() => setView({ mode: "review", listId: list.id })}
        onChanged={reload}
      />
    );
  }

  const due = (lists ?? []).reduce((n, l) => n + l.due + l.new, 0);
  return (
    <div className="study">
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="study-due">
        <p>
          {lists === null
            ? "Loading…"
            : due === 0
              ? "Nothing to review now."
              : `${due} ${due === 1 ? "card" : "cards"} to review.`}
        </p>
        <button
          type="button"
          className="primary"
          disabled={due === 0}
          onClick={() => setView({ mode: "review", listId: null })}
        >
          Review all
        </button>
      </div>
      <h2>Word lists</h2>
      <ul className="study-lists">
        {(lists ?? [])
          .filter((l) => l.kind === "vocabulary")
          .map((l) => (
            <li key={l.id}>
              <button
                type="button"
                className="link-button study-list-name"
                onClick={() => setView({ mode: "list", list: l })}
              >
                {l.name}
              </button>
              <span className="muted">
                {l.total} {l.total === 1 ? "word" : "words"} · {l.due} due · {l.new} new
              </span>
            </li>
          ))}
      </ul>
      <NewList onMade={reload} />
      <p className="muted">
        Add words from <strong>Words to practise</strong> after a conversation, or with Save in the
        dictionary. Reviews are scheduled with FSRS: words you find hard come back sooner.
      </p>
    </div>
  );
}

function NewList({ onMade }: { onMade: () => Promise<unknown> }) {
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  return (
    <form
      className="study-new-list"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!name.trim()) return;
        const { data, error: failure } = await api.POST("/api/v1/study/lists", {
          body: { name: name.trim(), kind: "vocabulary" },
        });
        if (data) {
          setName("");
          setError(null);
          await onMade();
        } else setError(errorMessage(failure, "The list was not made."));
      }}
    >
      <label>
        New list{" "}
        <input type="text" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
      </label>{" "}
      <button type="submit" className="button quiet" disabled={!name.trim()}>
        Make list
      </button>
      {error && (
        <span className="error" role="alert">
          {" "}
          {error}
        </span>
      )}
    </form>
  );
}

function ListDetail({
  list,
  furigana,
  onBack,
  onReview,
  onChanged,
}: {
  list: StudyList;
  furigana: boolean;
  onBack: () => void;
  onReview: () => void;
  onChanged: () => Promise<unknown>;
}) {
  const [items, setItems] = useState<StudyItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void loaded(
      api.GET("/api/v1/study/lists/{list_id}/items", { params: { path: { list_id: list.id } } }),
      (d) => d.items,
      "the words",
    ).then((got) => {
      if (cancelled) return;
      if ("data" in got) setItems(got.data);
      else setError(got.error);
    });
    return () => {
      cancelled = true;
    };
  }, [list.id]);

  async function remove(item: StudyItem) {
    const { error: failure, response } = await api.DELETE("/api/v1/study/items/{item_id}", {
      params: { path: { item_id: item.id } },
    });
    if (response.ok) {
      setItems((all) => all?.filter((i) => i.id !== item.id) ?? null);
      await onChanged();
    } else setError(errorMessage(failure, "The word was not removed."));
  }

  async function removeList() {
    if (
      !window.confirm(
        `Delete ${list.name} and its ${list.total} words? Their review history goes too.`,
      )
    )
      return;
    const { error: failure, response } = await api.DELETE("/api/v1/study/lists/{list_id}", {
      params: { path: { list_id: list.id } },
    });
    if (response.ok) onBack();
    else setError(errorMessage(failure, "The list was not deleted."));
  }

  const due = list.due + list.new;
  return (
    <div className="study">
      <button type="button" className="link-button" onClick={onBack}>
        ← All lists
      </button>
      <h2>{list.name}</h2>
      <div className="study-due">
        <p>
          {list.total} {list.total === 1 ? "word" : "words"} · {list.due} due · {list.new} new
        </p>
        <button type="button" className="primary" disabled={due === 0} onClick={onReview}>
          Review this list
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {items === null ? (
        !error && <p className="muted">Loading…</p>
      ) : items.length === 0 ? (
        <p className="muted">No words yet.</p>
      ) : (
        <table className="study-items">
          <thead>
            <tr>
              <th scope="col">Word</th>
              <th scope="col">Meaning</th>
              <th scope="col">Next review</th>
              <th scope="col">
                <span className="visually-hidden">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id}>
                <td lang="ja" className="study-word">
                  <RubyText ruby={item.ruby} furigana={furigana} />
                </td>
                <td>
                  {item.meaning}
                  {item.source_sentence && (
                    <span lang="ja" className="study-source">
                      {item.source_sentence}
                    </span>
                  )}
                </td>
                <td>{item.reviews === 0 ? "new" : new Date(item.due_at).toLocaleDateString()}</td>
                <td>
                  <button
                    type="button"
                    className="link-button"
                    aria-label={`Remove ${item.expression}`}
                    onClick={() => void remove(item)}
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <button type="button" className="link-button danger" onClick={() => void removeList()}>
        Delete this list
      </button>
    </div>
  );
}
