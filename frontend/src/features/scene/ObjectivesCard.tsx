"use client";

import type { SessionObjectives } from "@/lib/api/client";

/**
 * The learner's objectives for this session (ADR 011) as a checklist. Ticked by the scene manager
 * after the reply in which the learner reached them; the AI partner is not told them.
 */
export function ObjectivesCard({
  objectives,
  heading = "Your objectives",
}: {
  objectives: SessionObjectives | null | undefined;
  heading?: string;
}) {
  if (!objectives) return null;
  const met = objectives.items.filter((o) => o.met).length;
  return (
    <section className="objectives-card" aria-label="Objectives">
      <h3>
        {heading}
        {objectives.state === "ready" && (
          <span className="muted">
            {" "}
            · {met} of {objectives.items.length} reached
          </span>
        )}
      </h3>
      {objectives.state === "pending" ? (
        <p className="muted" aria-live="polite">
          Writing your objectives…
        </p>
      ) : (
        <ul className="objectives" aria-live="polite">
          {objectives.items.map((o) => (
            <li key={o.id} className={o.met ? "met" : undefined}>
              <span aria-hidden="true">{o.met ? "✓" : "○"}</span> <span>{o.text}</span>
              <span className="visually-hidden">{o.met ? " (reached)" : " (not reached yet)"}</span>
            </li>
          ))}
        </ul>
      )}
      {objectives.state === "ready" && (
        <p className="muted source-note">
          {objectives.source === "template"
            ? "Standard objectives (they could not be written for this session)."
            : objectives.generator?.is_fixture
              ? "Test objectives from the built-in fixture, not a language model."
              : `Written by ${objectives.generator?.model_id ?? "a language model"}.`}{" "}
          Ticked off by the scene manager, which can miss things. Your partner does not know them.
        </p>
      )}
    </section>
  );
}
