import type { SessionSetup } from "@/lib/api/client";

const MAX_DESCRIPTION = 300;
const MAX_NAME = 20;
const KEY = "hanashi.about-me";

/** Who the learner is in their sessions (ADR 026), remembered in this browser. */
export type Me = { name: string; background: string };
export const NOBODY: Me = { name: "", background: "" };

export function loadMe(): Me {
  if (typeof window === "undefined") return NOBODY;
  try {
    const saved = JSON.parse(window.localStorage.getItem(KEY) ?? "null") as Partial<Me> | null;
    return {
      name: typeof saved?.name === "string" ? saved.name : "",
      background: typeof saved?.background === "string" ? saved.background : "",
    };
  } catch {
    return NOBODY;
  }
}

export function saveMe(me: Me) {
  window.localStorage.setItem(KEY, JSON.stringify(me));
}

/** The setup with the learner's part added; undefined if there is nothing at all to send. */
export function withMe(setup: SessionSetup | undefined, me: Me): SessionSetup | undefined {
  const name = me.name.trim() || null;
  const background = me.background.trim() || null;
  if (!setup && !name && !background) return undefined;
  return {
    ...setup,
    ...(name && { learner_name: name }),
    ...(background && { learner: background }),
  };
}

/** Optional: the learner's name and who they are. */
export function AboutYou({ me, onChange }: { me: Me; onChange: (me: Me) => void }) {
  return (
    <details className="about-you panel" open={Boolean(me.name || me.background)}>
      <summary>
        About you <span className="muted">(optional)</span>
      </summary>
      <div className="stack">
        <p className="muted scene-hint">
          Your partner plays along. Remembered in this browser for your next sessions.
        </p>
        <label className="field">
          <span>Your name</span>
          <input
            type="text"
            autoComplete="off"
            maxLength={MAX_NAME}
            value={me.name}
            placeholder="Alex"
            onChange={(e) => onChange({ ...me, name: e.target.value })}
          />
        </label>
        <label className="field">
          <span>About you</span>
          <textarea
            rows={2}
            maxLength={MAX_DESCRIPTION}
            value={me.background}
            placeholder="A software engineer from Canada who moved to Osaka last year."
            onChange={(e) => onChange({ ...me, background: e.target.value })}
          />
        </label>
      </div>
    </details>
  );
}
