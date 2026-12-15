"use client";

import { Lightbulb } from "lucide-react";
import { useId, useState } from "react";
import { api } from "@/lib/api/client";

const MAX_TOPIC = 300;

type Idea = { en: string; ja: string };

/**
 * What the learner's story is about (ADR 036): their own words by default, or an idea at random
 * when they cannot think of one. Optional: without it the partner asks what happened.
 */
export function StoryTopic({
  topic,
  onChange,
}: {
  topic: string;
  onChange: (topic: string) => void;
}) {
  const id = useId();
  const [ideas, setIdeas] = useState<Idea[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function idea() {
    setError(null);
    let list = ideas;
    if (!list) {
      const { data } = await api.GET("/api/v1/story-prompts").catch(() => ({ data: undefined }));
      if (!data?.items.length) {
        setError("No ideas could be loaded. Type your own.");
        return;
      }
      list = data.items;
      setIdeas(list);
    }
    const others = list.filter((i) => `${i.ja} (${i.en})` !== topic);
    const pick = others[Math.floor(Math.random() * others.length)] ?? list[0];
    if (pick) onChange(`${pick.ja} (${pick.en})`);
  }

  return (
    <div className="story-topic panel stack">
      <label className="field" htmlFor={`${id}-topic`}>
        <span>
          What is your story about? <span className="muted">(optional)</span>
        </span>
      </label>
      <div className="story-topic-row">
        <input
          id={`${id}-topic`}
          type="text"
          maxLength={MAX_TOPIC}
          value={topic}
          placeholder="e.g. The time I got lost in Kyoto"
          onChange={(e) => onChange(e.target.value)}
        />
        <button type="button" onClick={() => void idea()}>
          <Lightbulb aria-hidden="true" size={16} /> Give me an idea
        </button>
      </div>
      <p className="muted option-note">
        In English or Japanese. You tell the story; your partner listens and asks what happened.
        Afterwards you get your story told again naturally, with tips.
      </p>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
