"use client";

import { Wand2 } from "lucide-react";
import { useId, useState, type FormEvent, type MouseEvent } from "react";
import { Popover } from "@/components/ui/Popover";
import { COMMANDS, NEEDS_TEXT, type CommandName } from "./commands";

const LABELS: Record<CommandName, string> = {
  suggest: "Suggest replies",
  say: "How do I say…",
  english: "Translate last reply",
  scene: "Change the scene…",
  do: "Do something…",
  poke: "Nudge your partner",
  replay: "Replay last reply",
  end: "End session",
  help: "All commands",
};

const PLACEHOLDERS: Partial<Record<CommandName, string>> = {
  say: "In English, e.g. Can I pay by card?",
  scene: "e.g. It starts to rain",
  do: "e.g. I flip a coin",
};

/** The slash commands as a menu, for those who would rather not type them (ADR 029). */
export function ActionsMenu({
  onRun,
  side = "down",
}: {
  onRun: (name: CommandName, arg: string) => void;
  side?: "up" | "down";
}) {
  const id = useId();
  const [asking, setAsking] = useState<CommandName | null>(null);
  const [text, setText] = useState("");

  function close(target: Element) {
    const details = target.closest("details");
    if (details) details.open = false;
    setAsking(null);
    setText("");
  }

  function choose(name: CommandName, event: MouseEvent<HTMLButtonElement>) {
    if (NEEDS_TEXT.has(name)) {
      setAsking(name);
      return;
    }
    close(event.currentTarget);
    onRun(name, "");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!asking || !text.trim()) return;
    const name = asking;
    close(event.currentTarget);
    onRun(name, text.trim());
  }

  return (
    <Popover label="Actions" side={side} icon={<Wand2 aria-hidden="true" size={18} />}>
      {asking ? (
        <form className="actions-ask" onSubmit={submit}>
          <label htmlFor={`${id}-text`}>{LABELS[asking].replace("…", "")}</label>
          <input
            id={`${id}-text`}
            autoFocus
            maxLength={200}
            value={text}
            placeholder={PLACEHOLDERS[asking]}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="actions-ask-buttons">
            <button type="button" className="quiet" onClick={() => setAsking(null)}>
              Back
            </button>
            <button type="submit" className="primary" disabled={!text.trim()}>
              Go
            </button>
          </div>
        </form>
      ) : (
        <div className="actions-menu" role="group" aria-label="Actions">
          {COMMANDS.map((c) => (
            <button key={c.name} type="button" onClick={(e) => choose(c.name, e)}>
              <span>{LABELS[c.name]}</span>
              <code className="muted">/{c.name}</code>
            </button>
          ))}
        </div>
      )}
    </Popover>
  );
}
