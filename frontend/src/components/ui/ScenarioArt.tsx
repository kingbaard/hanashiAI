import type { ReactNode } from "react";

/**
 * Flat decorative scenes for the scenarios (design.md §7.2, §8). Drawn in the scenario's own two
 * colours (`data-scenario` sets them), so both themes work. Always hidden from screen readers.
 */
const ART: Record<string, ReactNode> = {
  free_conversation: (
    <>
      <circle cx="262" cy="34" r="46" opacity="0.08" />
      <circle cx="50" cy="142" r="54" opacity="0.08" />
      <path
        opacity="0.28"
        d="M150 30h96a22 22 0 0 1 22 22v34a22 22 0 0 1-22 22h-4v20l-24-20h-68a22 22 0 0 1-22-22V52a22 22 0 0 1 22-22Z"
      />
      <path d="M78 58h92a22 22 0 0 1 22 22v30a22 22 0 0 1-22 22h-62l-26 20v-20h-4a22 22 0 0 1-22-22V80a22 22 0 0 1 22-22Z" />
      <g className="art-cut">
        <circle cx="102" cy="95" r="6" />
        <circle cx="124" cy="95" r="6" />
        <circle cx="146" cy="95" r="6" />
      </g>
    </>
  ),
  restaurant: (
    <>
      <path opacity="0.5" d="M92 0h3v30h-3zM225 0h3v30h-3z" />
      <path opacity="0.75" d="M72 52a22 24 0 0 1 43 0Z" />
      <path opacity="0.75" d="M205 52a22 24 0 0 1 43 0Z" />
      <path opacity="0.1" d="M72 52h43l26 70H46ZM205 52h43l26 70h-95Z" />
      <rect x="0" y="122" width="320" height="8" opacity="0.85" />
      <rect x="0" y="130" width="320" height="30" opacity="0.25" />
      <path d="M134 94h54a27 26 0 0 1-18 26h-18a27 26 0 0 1-18-26Z" />
      <path className="art-line" opacity="0.5" d="M150 84q-6-7 0-14t0-14M166 84q-6-7 0-14t0-14" />
      <rect x="238" y="84" width="30" height="38" rx="3" opacity="0.6" />
      <path className="art-cut-line" d="M245 95h16M245 103h16M245 111h10" />
      <path opacity="0.6" d="M62 100h24l-3 22H65Z" />
    </>
  ),
  travel: (
    <>
      <rect x="28" y="18" width="178" height="106" rx="18" opacity="0.16" />
      <circle cx="162" cy="50" r="15" opacity="0.45" />
      <path
        opacity="0.4"
        d="M28 106l42-42 30 28 22-18 40 36h44v-4 0a18 18 0 0 1-18 18H46a18 18 0 0 1-18-18Z"
      />
      <rect x="28" y="18" width="178" height="106" rx="18" className="art-line" />
      <path className="art-line" d="M117 18v106" opacity="0.6" />
      <rect x="0" y="136" width="320" height="24" opacity="0.2" />
      <rect x="257" y="70" width="5" height="66" />
      <rect x="228" y="36" width="64" height="38" rx="5" />
      <path className="art-cut-line" d="M238 50h30M238 61h18" />
      <path className="art-cut-line" d="M276 49l6 6-6 6" />
    </>
  ),
  storytelling: (
    <>
      <circle cx="58" cy="40" r="44" opacity="0.08" />
      <circle cx="276" cy="132" r="52" opacity="0.08" />
      <rect x="0" y="136" width="320" height="24" opacity="0.2" />
      <path opacity="0.55" d="M160 74c-26-14-58-16-86-8v66c28-8 60-6 86 8Z" />
      <path d="M160 74c26-14 58-16 86-8v66c-28-8-60-6-86 8Z" />
      <path
        className="art-cut-line"
        d="M176 88c18-6 38-7 56-4M176 102c18-6 38-7 56-4M176 116c18-6 38-7 56-4"
      />
      <path
        opacity="0.35"
        d="M196 14h78a16 16 0 0 1 16 16v20a16 16 0 0 1-16 16h-38l-18 14V66h-22a16 16 0 0 1-16-16V30a16 16 0 0 1 16-16Z"
      />
      <path className="art-cut-line" d="M204 36h60M204 46h40" />
    </>
  ),
  work_school: (
    <>
      <rect x="40" y="16" width="84" height="62" rx="6" opacity="0.14" />
      <path className="art-line" opacity="0.35" d="M82 16v62M40 47h84" />
      <rect x="0" y="124" width="320" height="7" opacity="0.85" />
      <rect x="0" y="131" width="320" height="29" opacity="0.2" />
      <path opacity="0.5" d="M108 116l50-8v-38l-50 8Z" />
      <path d="M208 116l-50-8v-38l50 8Z" />
      <path className="art-cut-line" d="M168 84l30 5M168 94l30 5" />
      <rect x="238" y="90" width="26" height="34" rx="4" opacity="0.6" />
      <path className="art-line" d="M245 90l-4-24M251 90V60M257 90l5-22" />
      <path opacity="0.35" d="M50 104h34v6H50zM46 110h40v7H46zM52 117h36v7H52z" />
    </>
  ),
};

export function ScenarioArt({ scenario }: { scenario: string }) {
  return (
    <svg
      className="scenario-art"
      viewBox="0 0 320 160"
      preserveAspectRatio="xMidYMax slice"
      aria-hidden="true"
      focusable="false"
    >
      {ART[scenario] ?? ART.free_conversation}
    </svg>
  );
}
