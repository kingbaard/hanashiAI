"use client";

import { X } from "lucide-react";
import { RubyText } from "@/components/ui/RubyText";
import type { components } from "@/lib/api/schema";
import { COMMANDS } from "./commands";

export type CommandOutcome =
  | { kind: "help" }
  | { kind: "busy"; label: string }
  | { kind: "text"; title: string; text: string; lang?: "en" | "ja" }
  | { kind: "error"; text: string }
  | {
      kind: "suggestions";
      title: string;
      items: components["schemas"]["SuggestedLine"][];
    };

/** What a slash command gave (ADR 029), above the typed box until dismissed. */
export function CommandResult({
  outcome,
  furigana,
  onUse,
  onClose,
}: {
  outcome: CommandOutcome;
  furigana: boolean;
  onUse: (text: string) => void;
  onClose: () => void;
}) {
  return (
    <section className="command-result panel" aria-live="polite" aria-label="Command result">
      <button type="button" className="quiet command-close" onClick={onClose} aria-label="Close">
        <X aria-hidden="true" size={16} />
      </button>
      {outcome.kind === "busy" && <p className="muted">{outcome.label}</p>}
      {outcome.kind === "error" && (
        <p role="alert" className="turn-error">
          {outcome.text}
        </p>
      )}
      {outcome.kind === "text" && (
        <>
          <h3>{outcome.title}</h3>
          <p lang={outcome.lang ?? "en"} className="command-text">
            {outcome.text}
          </p>
        </>
      )}
      {outcome.kind === "help" && (
        <>
          <h3>Commands</h3>
          <dl className="command-list">
            {COMMANDS.map((c) => (
              <div key={c.name}>
                <dt>
                  <code>{c.usage}</code>
                </dt>
                <dd>{c.description}</dd>
              </div>
            ))}
          </dl>
          <p className="muted">
            Commands are not sent to your partner or counted as your Japanese.
          </p>
        </>
      )}
      {outcome.kind === "suggestions" && (
        <>
          <h3>{outcome.title}</h3>
          <ul className="suggestions">
            {outcome.items.map((item) => (
              <li key={item.ja}>
                <span>
                  <span lang="ja" className="suggestion-ja">
                    <RubyText ruby={item.ruby} furigana={furigana} />
                  </span>
                  <span className="muted suggestion-en">{item.en}</span>
                </span>
                <button type="button" onClick={() => onUse(item.ja)}>
                  Use
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
