import Link from "next/link";
import { ScenarioArt } from "@/components/ui/ScenarioArt";
import type { Scenario } from "@/lib/api/client";

/** Title, Japanese title and goal: the same text on the home cards and in the setup. */
export function ScenarioText({ scenario }: { scenario: Scenario }) {
  return (
    <span className="scenario-text">
      <span className="scenario-title">{scenario.title}</span>{" "}
      <span className="scenario-title-ja" lang="ja">
        {scenario.title_ja}
      </span>
      <span className="scenario-goal">{scenario.goal}</span>
    </span>
  );
}

/** Opens the setup with this scenario chosen. */
export function ScenarioCard({ scenario }: { scenario: Scenario }) {
  return (
    <Link
      href={`/practice?scenario=${encodeURIComponent(scenario.id)}`}
      className="scenario-card"
      data-scenario={scenario.id}
    >
      <ScenarioArt scenario={scenario.id} />
      <ScenarioText scenario={scenario} />
    </Link>
  );
}
