import type { Register } from "@/lib/api/client";

/** A piece of text, with its reading where it needs one. */
export type Piece = string | readonly [text: string, reading: string];

/** A first line to try (general suggestions, not generated for the session). */
const STARTERS: Record<string, Partial<Record<Register, readonly Piece[]>>> = {
  free_conversation: {
    casual: ["ねえ、", ["最近", "さいきん"], "どう？"],
    polite: ["こんにちは。", ["最近", "さいきん"], "、いかがですか。"],
  },
  restaurant: {
    polite: ["すみません、", ["注文", "ちゅうもん"], "をお", ["願", "ねが"], "いします。"],
  },
  travel: {
    polite: ["すみません、ちょっと", ["聞", "き"], "いてもいいですか。"],
  },
  storytelling: {
    casual: ["ねえ、", ["聞", "き"], "いて。この", ["前", "まえ"], "ね、"],
    polite: ["ちょっと", ["聞", "き"], "いてください。この", ["前", "まえ"], "、"],
  },
  work_school: {
    polite: ["すみません、", ["今", "いま"], "、", ["少", "すこ"], "しいいですか。"],
    formal: [
      "お",
      ["忙", "いそが"],
      "しいところ",
      ["恐", "おそ"],
      "れ",
      ["入", "い"],
      "ります。",
      ["少", "すこ"],
      "しよろしいでしょうか。",
    ],
  },
};

export function starterFor(scenario: string, register: Register): readonly Piece[] | undefined {
  return STARTERS[scenario]?.[register];
}
