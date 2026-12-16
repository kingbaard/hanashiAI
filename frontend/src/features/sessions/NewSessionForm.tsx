"use client";

import { useRouter } from "next/navigation";
import { ArrowRight, Check } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { ScenarioArt } from "@/components/ui/ScenarioArt";
import { ScenarioText } from "@/features/scenarios/ScenarioCard";
import {
  api,
  errorMessage,
  type Register,
  type Scenario,
  type SkillLevel,
  type SpeakingStyle,
  type SpeakingStyleId,
} from "@/lib/api/client";
import { REGISTER_LABELS, SKILL_LABELS } from "@/lib/labels";
import { NO_SCENE, SceneFields, toSetup, type Scene } from "./SceneFields";
import { AboutYou, loadMe, saveMe, withMe, type Me } from "./AboutYou";
import { StoryTopic } from "./StoryTopic";
import { useScenarios } from "./useScenarios";
import { useSpeakingStyles } from "./useSpeakingStyles";

/** Why a style cannot be chosen for this scenario, or null if it can. */
function unavailable(style: SpeakingStyle, scenario: Scenario): string | null {
  if (!style.available) return "Not set up yet";
  if (!scenario.registers.some((r) => style.registers.includes(r))) {
    return "Does not fit this scenario's politeness level";
  }
  return null;
}

export function NewSessionForm({ initialScenario }: { initialScenario?: string }) {
  const id = useId();
  const router = useRouter();
  const { scenarios, error: loadError } = useScenarios();
  const { styles, error: stylesError } = useSpeakingStyles();
  const [scenarioId, setScenarioId] = useState(initialScenario ?? null);
  const [styleId, setStyleId] = useState<SpeakingStyleId>("standard");
  const [register, setRegister] = useState<Register | null>(null);
  const [objectives, setObjectives] = useState(false);
  const [partnerFirst, setPartnerFirst] = useState(false);
  const [group, setGroup] = useState(false);
  // The second partner, as the learner describes them (ADR 048); empty: the app chooses.
  const [friend, setFriend] = useState("");
  const [friendName, setFriendName] = useState("");
  const [scene, setScene] = useState<Scene>(NO_SCENE);
  const [topic, setTopic] = useState("");
  const [me, setMe] = useState<Me>(loadMe);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  // The server takes the level from the saved settings, so a change must arrive first.
  const [savingLevel, setSavingLevel] = useState(false);

  const selected = scenarios?.find((s) => s.id === scenarioId) ?? scenarios?.[0] ?? null;
  // A style that stops fitting (another scenario chosen) falls back to standard Japanese.
  const chosenStyle = styles?.find((s) => s.id === styleId);
  const style =
    chosenStyle && selected && !unavailable(chosenStyle, selected)
      ? chosenStyle
      : (styles?.find((s) => s.id === "standard") ?? null);
  const registers = selected?.registers.filter((r) => !style || style.registers.includes(r)) ?? [];
  const effectiveRegister = register && registers.includes(register) ? register : registers[0];

  // Elsewhere the role decides, and close friends know each other.
  const asksAcquainted = selected?.id === "free_conversation" && style?.id !== "close_friend";
  const storytelling = selected?.id === "storytelling";

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    const story = storytelling && topic.trim() ? topic.trim() : null;
    const own = withMe(toSetup(scene, asksAcquainted), me);
    const told = story ? { ...own, story } : own;
    const setup = group
      ? {
          ...told,
          group: true,
          ...(friend.trim() && { friend: friend.trim() }),
          ...(friendName.trim() && { friend_name: friendName.trim() }),
        }
      : told;
    saveMe(me);
    setStarting(true);
    setError(null);
    const { data, error } = await api.POST("/api/v1/sessions", {
      body: {
        scenario: selected.id,
        register: effectiveRegister,
        speaking_style: style?.id ?? "standard",
        objectives: objectives && !storytelling,
        first_speaker: partnerFirst ? "partner" : "learner",
        ...(setup && { setup }),
      },
    });
    if (data) {
      router.push(`/sessions/${data.id}`);
    } else {
      setStarting(false);
      setError(errorMessage(error, "Could not start the session."));
    }
  }

  if (loadError) return <p role="alert">{loadError}</p>;
  if (!scenarios || !selected) return <p className="muted">Loading scenarios…</p>;
  return (
    <form onSubmit={onSubmit} className="setup">
      <div className="setup-main">
        <fieldset className="scenario-choice">
          <legend>Scenario</legend>
          <div className="scenario-grid">
            {scenarios.map((s) => (
              <label key={s.id} className="scenario-card" data-scenario={s.id}>
                <input
                  type="radio"
                  className="visually-hidden"
                  name={`${id}-scenario`}
                  value={s.id}
                  checked={s.id === selected.id}
                  onChange={() => setScenarioId(s.id)}
                />
                <ScenarioArt scenario={s.id} />
                <ScenarioText scenario={s} />
                <span className="chosen-mark" aria-hidden="true">
                  <Check size={16} strokeWidth={3} />
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        {storytelling && <StoryTopic topic={topic} onChange={setTopic} />}
        <AboutYou me={me} onChange={setMe} />
        <SceneFields
          scenarioId={selected.id}
          asksAcquainted={asksAcquainted}
          register={effectiveRegister}
          scene={scene}
          onChange={setScene}
        />
      </div>

      <div className="setup-panel panel">
        <div className="setup-row">
          <LevelField onSaving={setSavingLevel} />
          <label className="field">
            <span>Politeness</span>
            <select
              value={effectiveRegister}
              onChange={(e) => setRegister(e.target.value as Register)}
              disabled={registers.length < 2}
            >
              {registers.map((r) => (
                <option key={r} value={r}>
                  {REGISTER_LABELS[r]}
                </option>
              ))}
            </select>
          </label>
        </div>
        <fieldset className="style-choice">
          <legend>Speaking style</legend>
          {!styles && !stylesError && <p className="muted">Loading speaking styles…</p>}
          {stylesError && (
            <p className="muted">
              Speaking styles could not be loaded; your partner will speak standard Japanese.
            </p>
          )}
          {styles?.map((s) => {
            const reason = unavailable(s, selected);
            return (
              <label key={s.id} className={`style-option${reason ? " option-disabled" : ""}`}>
                <input
                  type="radio"
                  name={`${id}-style`}
                  value={s.id}
                  checked={s.id === style?.id}
                  disabled={reason !== null}
                  onChange={() => setStyleId(s.id)}
                />
                <span>
                  <span className="style-name">{s.title}</span> <span lang="ja">{s.title_ja}</span>
                  {reason ? (
                    <span className="option-note">{reason}</span>
                  ) : (
                    s.id === style?.id && <span className="option-note">{describe(s)}</span>
                  )}
                </span>
              </label>
            );
          })}
        </fieldset>
        <fieldset className="first-speaker">
          <legend>Who speaks first?</legend>
          <label>
            <input
              type="radio"
              name={`${id}-first`}
              checked={!partnerFirst}
              onChange={() => setPartnerFirst(false)}
            />
            I do
          </label>
          <label>
            <input
              type="radio"
              name={`${id}-first`}
              checked={partnerFirst}
              onChange={() => setPartnerFirst(true)}
            />
            My partner
          </label>
        </fieldset>
        {!storytelling && (
          <label className="check-field">
            <input
              type="checkbox"
              checked={objectives}
              onChange={(e) => setObjectives(e.target.checked)}
            />
            <span>
              Give me objectives
              <span className="option-note">
                A few goals, ticked off as you reach them. Your partner is not told them.
              </span>
            </span>
          </label>
        )}
        <label className="check-field">
          <input type="checkbox" checked={group} onChange={(e) => setGroup(e.target.checked)} />
          <span>
            Add a second partner <span className="muted">(experimental)</span>
            <span className="option-note">
              Someone else joins the conversation, played by the AI in a voice of their own.
            </span>
          </span>
        </label>
        {group && (
          <div className="second-partner">
            <label className="field">
              <span>Who are they, and what are they like? (optional)</span>
              <textarea
                rows={3}
                maxLength={1000}
                value={friend}
                placeholder="My older sister. Bossy, but always on my side."
                onChange={(e) => setFriend(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Their name (optional)</span>
              <input
                type="text"
                lang="ja"
                autoComplete="off"
                maxLength={20}
                value={friendName}
                placeholder="花子"
                onChange={(e) => setFriendName(e.target.value)}
              />
            </label>
          </div>
        )}
        {error && <p role="alert">{error}</p>}
        <button type="submit" className="primary large" disabled={starting || savingLevel}>
          {starting ? "Starting…" : "Start session"}
          <ArrowRight aria-hidden="true" size={18} />
        </button>
      </div>
    </form>
  );
}

/** The catalog describes the standard style in technical terms; say what the learner hears. */
function describe(style: SpeakingStyle): string {
  return style.id === "standard"
    ? "The Japanese of textbooks, news and most of the country."
    : style.description;
}

/** The learner's level: a saved setting, changeable here because it shapes the partner. */
function LevelField({ onSaving }: { onSaving: (saving: boolean) => void }) {
  const [level, setLevel] = useState<SkillLevel | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/api/v1/me")
      .then(({ data }) => !cancelled && data && setLevel(data.preferences.skill_level))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  async function change(next: SkillLevel) {
    const previous = level;
    setLevel(next);
    setError(null);
    onSaving(true);
    const { data } = await api
      .PATCH("/api/v1/me/preferences", { body: { skill_level: next } })
      .catch(() => ({ data: undefined }));
    onSaving(false);
    if (!data) {
      setLevel(previous);
      setError("Your level could not be saved.");
    }
  }

  if (!level) return null;
  return (
    <label className="field">
      <span>Your level</span>
      <select value={level} onChange={(e) => void change(e.target.value as SkillLevel)}>
        {Object.entries(SKILL_LABELS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      {error && <span role="alert">{error}</span>}
    </label>
  );
}
