"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";
import { api, errorMessage, type Register } from "@/lib/api/client";
import { REGISTER_LABELS } from "@/lib/labels";
import { useScenarios } from "./useScenarios";

export function NewSessionForm() {
  const id = useId();
  const router = useRouter();
  const { scenarios, error: loadError } = useScenarios();
  const [scenarioId, setScenarioId] = useState<string | null>(null);
  const [register, setRegister] = useState<Register | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);

  const selected = scenarios?.find((s) => s.id === (scenarioId ?? scenarios[0]?.id)) ?? null;
  const effectiveRegister =
    register && selected?.registers.includes(register) ? register : selected?.default_register;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setStarting(true);
    setError(null);
    const { data, error } = await api.POST("/api/v1/sessions", {
      body: { scenario: selected.id, register: effectiveRegister },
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
          <label className="field">
            <span>Register</span>
            <select
              value={effectiveRegister}
              onChange={(e) => setRegister(e.target.value as Register)}
              disabled={selected.registers.length < 2}
            >
              {selected.registers.map((r) => (
                <option key={r} value={r}>
                  {REGISTER_LABELS[r]}
                </option>
              ))}
            </select>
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
