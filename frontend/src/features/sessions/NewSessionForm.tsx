"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";
import {
  api,
  errorMessage,
  type Register,
  type Scenario,
  type SpeakingStyle,
  type SpeakingStyleId,
} from "@/lib/api/client";
import { REGISTER_LABELS } from "@/lib/labels";
import { useScenarios } from "./useScenarios";
import { useSpeakingStyles } from "./useSpeakingStyles";

/** Why a style cannot be chosen for this scenario, or null if it can. */
function unavailable(style: SpeakingStyle, scenario: Scenario): string | null {
  if (!style.available) return "No adapter set up on this server";
  if (!scenario.registers.some((r) => style.registers.includes(r))) {
    return "Does not fit this scenario's politeness level";
  }
  return null;
}

export function NewSessionForm() {
  const id = useId();
  const router = useRouter();
  const { scenarios, error: loadError } = useScenarios();
  const { styles, error: stylesError } = useSpeakingStyles();
  const [scenarioId, setScenarioId] = useState<string | null>(null);
  const [styleId, setStyleId] = useState<SpeakingStyleId>("standard");
  const [register, setRegister] = useState<Register | null>(null);
  const [objectives, setObjectives] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const selected = scenarios?.find((s) => s.id === (scenarioId ?? scenarios[0]?.id)) ?? null;
  // A style that stops fitting (another scenario chosen) falls back to standard Japanese.
  const chosenStyle = styles?.find((s) => s.id === styleId);
  const style =
    chosenStyle && selected && !unavailable(chosenStyle, selected)
      ? chosenStyle
      : (styles?.find((s) => s.id === "standard") ?? null);
  const registers = selected?.registers.filter((r) => !style || style.registers.includes(r)) ?? [];
  const effectiveRegister = register && registers.includes(register) ? register : registers[0];

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setStarting(true);
    setError(null);
    const { data, error } = await api.POST("/api/v1/sessions", {
      body: {
        scenario: selected.id,
        register: effectiveRegister,
        speaking_style: style?.id ?? "standard",
        objectives,
      },
    });
    if (data) {
      router.push(`/sessions/${data.id}`);
    } else {
      setStarting(false);
      setError(errorMessage(error, "Could not start the session."));
    }
  }

  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>Start a conversation</h2>
      {loadError && <p role="alert">{loadError}</p>}
      {!scenarios && !loadError && <p>Loading scenarios…</p>}
      {scenarios && selected && (
        <form onSubmit={onSubmit} className="stack">
          <fieldset className="scenario-list">
            <legend>Scenario</legend>
            {scenarios.map((s) => (
              <label key={s.id} className="scenario-option">
                <input
                  type="radio"
                  name={`${id}-scenario`}
                  value={s.id}
                  checked={s.id === selected.id}
                  onChange={() => setScenarioId(s.id)}
                />
                <span>
                  <strong>{s.title}</strong> <span lang="ja">{s.title_ja}</span>
                  <br />
                  <span className="muted">{s.goal}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <fieldset className="scenario-list style-list">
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
                <label key={s.id} className={`scenario-option${reason ? " option-disabled" : ""}`}>
                  <input
                    type="radio"
                    name={`${id}-style`}
                    value={s.id}
                    checked={s.id === style?.id}
                    disabled={reason !== null}
                    onChange={() => setStyleId(s.id)}
                  />
                  <span>
                    <strong>{s.title}</strong> <span lang="ja">{s.title_ja}</span>
                    <br />
                    <span className="muted">{s.description}</span>
                    {reason && (
                      <>
                        <br />
                        <span className="option-note">{reason}</span>
                      </>
                    )}
                  </span>
                </label>
              );
            })}
          </fieldset>
          <label className="field">
            <span>Register</span>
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
          <label className="check-field">
            <input
              type="checkbox"
              checked={objectives}
              onChange={(e) => setObjectives(e.target.checked)}
            />
            <span>
              Give me objectives
              <br />
              <span className="muted">
                HanashiAI writes a few goals for this conversation and ticks them off as you reach
                them. Your partner is not told them: steering toward them is up to you.
              </span>
            </span>
          </label>
          <div className="actions">
            <button type="submit" className="primary" disabled={starting}>
              {starting ? "Starting…" : "Start session"}
            </button>
          </div>
          {error && <p role="alert">{error}</p>}
        </form>
      )}
    </section>
  );
}
