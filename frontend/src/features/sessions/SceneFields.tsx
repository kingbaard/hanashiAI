import { useId } from "react";
import type { Register, SessionSetup } from "@/lib/api/client";

const MAX_SCENE = 1000; // the situation and the partner (SessionSetup)
const MAX_NAME = 20;

/** The learner's own scene as typed (ADR 017). `acquainted` is null until they choose. */
export type Scene = {
  situation: string;
  partner: string;
  name: string;
  acquainted: boolean | null;
};
export const NO_SCENE: Scene = { situation: "", partner: "", name: "", acquainted: null };

const IDEAS: { label: string; scene: Scene }[] = [
  {
    label: "Old classmates",
    scene: {
      situation: "We were in the same school club and meet by chance after ten years.",
      partner: "Used to be very shy, now confident and a little dramatic.",
      name: "",
      acquainted: true,
    },
  },
  {
    label: "Night train",
    scene: {
      situation: "We sit next to each other on a night train that has stopped in the snow.",
      partner: "A retired detective who is curious about everyone and tells odd stories.",
      name: "",
      acquainted: false,
    },
  },
  {
    label: "Client meeting",
    scene: {
      situation: "I visit a client's office to present our new product for the first time.",
      partner: "The client's purchasing manager. Polite, but hard to convince.",
      name: "",
      acquainted: false,
    },
  },
  {
    label: "Noisy neighbour",
    scene: {
      situation: "I play guitar at night, and my neighbour has come to talk about it.",
      partner: "Grumpy at first, but secretly loves music.",
      name: "",
      acquainted: true,
    },
  },
];

const isFree = (scenarioId: string) => scenarioId === "free_conversation";

/** What to send, or undefined when the learner left the scene to the app. */
export function toSetup(scene: Scene, asksAcquainted: boolean): SessionSetup | undefined {
  const setup = {
    situation: scene.situation.trim() || null,
    partner: scene.partner.trim() || null,
    partner_name: scene.name.trim() || null,
    acquainted: asksAcquainted ? scene.acquainted : null,
  };
  return Object.values(setup).some((v) => v !== null) ? setup : undefined;
}

/** Optional: the situation and the partner in the learner's own words. */
export function SceneFields({
  scenarioId,
  asksAcquainted,
  register,
  scene,
  onChange,
}: {
  scenarioId: string;
  /** Whether to ask if the two already know each other. */
  asksAcquainted: boolean;
  register: Register | undefined;
  scene: Scene;
  onChange: (scene: Scene) => void;
}) {
  const id = useId();
  const free = isFree(scenarioId);
  const acquainted = scene.acquainted ?? register === "casual";
  const set = (change: Partial<Scene>) => onChange({ ...scene, ...change });

  return (
    // Remounted per kind of scenario: open where the scene is the learner's to invent.
    <details key={String(free)} className="scene-fields panel" open={free}>
      <summary>
        Set the scene <span className="muted">(optional)</span>
      </summary>
      <div className="stack">
        <p className="muted scene-hint">
          Describe it in English or Japanese. Leave anything empty and it is chosen for you.
        </p>
        {free && (
          <div className="scene-ideas" role="group" aria-label="Ideas">
            {IDEAS.map((idea) => (
              <button key={idea.label} type="button" onClick={() => onChange(idea.scene)}>
                {idea.label}
              </button>
            ))}
          </div>
        )}
        <label className="field">
          <span>What is the situation?</span>
          <textarea
            rows={4}
            maxLength={MAX_SCENE}
            value={scene.situation}
            placeholder={
              free ? "We are planning a surprise party for a friend." : "It is my birthday today."
            }
            onChange={(e) => set({ situation: e.target.value })}
          />
        </label>
        <Count text={scene.situation} max={MAX_SCENE} />
        <label className="field">
          <span>Who is your partner, and what are they like?</span>
          <textarea
            rows={4}
            maxLength={MAX_SCENE}
            value={scene.partner}
            placeholder={
              free ? "A blunt old fisherman who loves bad jokes." : "Very tired, and in a hurry."
            }
            onChange={(e) => set({ partner: e.target.value })}
          />
        </label>
        <Count text={scene.partner} max={MAX_SCENE} />
        <div className="scene-row">
          <label className="field">
            <span>Their name</span>
            <input
              type="text"
              lang="ja"
              autoComplete="off"
              maxLength={MAX_NAME}
              value={scene.name}
              placeholder="太郎"
              onChange={(e) => set({ name: e.target.value })}
            />
          </label>
          {asksAcquainted && (
            <fieldset className="scene-know">
              <legend>You two</legend>
              <label>
                <input
                  type="radio"
                  name={`${id}-know`}
                  checked={acquainted}
                  onChange={() => set({ acquainted: true })}
                />
                Know each other
              </label>
              <label>
                <input
                  type="radio"
                  name={`${id}-know`}
                  checked={!acquainted}
                  onChange={() => set({ acquainted: false })}
                />
                Have never met
              </label>
            </fieldset>
          )}
        </div>
        {toSetup(scene, asksAcquainted) && (
          <div className="actions">
            <button type="button" onClick={() => onChange(NO_SCENE)}>
              Clear
            </button>
          </div>
        )}
      </div>
    </details>
  );
}

/** How much of a long field is used, shown once it is past half; the field stops at `max`. */
function Count({ text, max }: { text: string; max: number }) {
  if (text.length < max / 2) return null;
  return (
    <span className={`field-count${text.length >= max ? " full" : ""}`} aria-live="polite">
      {text.length} / {max}
      {text.length >= max && " (full)"}
    </span>
  );
}
