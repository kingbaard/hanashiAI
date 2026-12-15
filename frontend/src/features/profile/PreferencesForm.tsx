"use client";

import { useEffect, useId, useState, type FormEvent } from "react";
import { api, errorMessage, type Preferences } from "@/lib/api/client";
import { EXPLANATION_LANGUAGE_LABELS, SKILL_LABELS } from "@/lib/labels";

export function PreferencesForm() {
  const id = useId();
  const [saved, setSaved] = useState<Preferences | null>(null);
  const [draft, setDraft] = useState<Preferences | null>(null);
  const [status, setStatus] = useState<string>("");
  const [saving, setSaving] = useState(false);
  const [thinkingAvailable, setThinkingAvailable] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api.GET("/api/v1/me").then(({ data, error }) => {
      if (cancelled) return;
      if (data) {
        setSaved(data.preferences);
        setDraft(data.preferences);
        setThinkingAvailable(data.partner_thinking_available ?? false);
      } else setStatus(errorMessage(error, "Could not load preferences."));
    });
    return () => {
      cancelled = true;
    };
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!draft) return;
    setSaving(true);
    setStatus("Saving…");
    const { data, error } = await api.PATCH("/api/v1/me/preferences", { body: draft });
    setSaving(false);
    if (data) {
      setSaved(data.preferences);
      setDraft(data.preferences);
      setStatus(
        "Preferences saved. They apply to sessions you start from now on; a thinking partner applies from the next reply.",
      );
    } else {
      setStatus(errorMessage(error, "Could not save preferences."));
    }
  }

  const dirty = JSON.stringify(saved) !== JSON.stringify(draft);

  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>Learning</h2>
      {draft ? (
        <form onSubmit={onSubmit} className="stack">
          <label className="field">
            <span>Skill level</span>
            <select
              value={draft.skill_level}
              onChange={(e) =>
                setDraft({ ...draft, skill_level: e.target.value as Preferences["skill_level"] })
              }
            >
              {Object.entries(SKILL_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Explanation language</span>
            <select
              value={draft.explanation_language}
              onChange={(e) =>
                setDraft({
                  ...draft,
                  explanation_language: e.target.value as Preferences["explanation_language"],
                })
              }
            >
              {Object.entries(EXPLANATION_LANGUAGE_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={draft.display.furigana ?? true}
              onChange={(e) =>
                setDraft({ ...draft, display: { ...draft.display, furigana: e.target.checked } })
              }
            />
            <span>
              Show furigana (
              <ruby lang="ja">
                漢字<rt>かんじ</rt>
              </ruby>
              )
            </span>
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={draft.partner_thinks ?? false}
              disabled={!thinkingAvailable}
              aria-describedby={`${id}-think`}
              onChange={(e) => setDraft({ ...draft, partner_thinks: e.target.checked })}
            />
            <span>Let your partner think before replying</span>
          </label>
          <p id={`${id}-think`} className="hint">
            {thinkingAvailable
              ? "Slower: each reply takes a few seconds more. Replies may follow the conversation better."
              : "Not available: the conversation model on this server is not set up to think."}
          </p>
          <div className="actions">
            <button type="submit" className="primary" disabled={!dirty || saving}>
              Save preferences
            </button>
          </div>
        </form>
      ) : (
        !status && <p>Loading…</p>
      )}
      <p role="status" className="status-text">
        {status}
      </p>
    </section>
  );
}
