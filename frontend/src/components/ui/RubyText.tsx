import type { components } from "@/lib/api/schema";

/** Japanese text with the server's furigana, or without it if the learner turned it off. */
export function RubyText({
  ruby,
  furigana,
}: {
  ruby: components["schemas"]["Ruby"][];
  furigana: boolean;
}) {
  return ruby.map((r, i) =>
    furigana && r.reading ? (
      <ruby key={i}>
        {r.text}
        <rt>{r.reading}</rt>
      </ruby>
    ) : (
      r.text
    ),
  );
}
