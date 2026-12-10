import type { Register, SessionStatus, SkillLevel, SpeakingStyleId } from "@/lib/api/client";

export const REGISTER_LABELS: Record<Register, string> = {
  casual: "Casual (普通形)",
  polite: "Polite (です・ます)",
  formal: "Formal (敬語)",
};

/** Speaking styles of the AI partner (ADR 007); mirrors the server catalog. */
export const STYLE_LABELS: Record<SpeakingStyleId, string> = {
  standard: "Standard Japanese (標準語)",
  kansai: "Kansai-ben (関西弁)",
  tsugaru: "Tsugaru-ben (津軽弁)",
  business: "Business (ビジネス)",
  close_friend: "Close friend (親しい友達)",
};

export const SKILL_LABELS: Record<SkillLevel, string> = {
  beginner: "Beginner",
  intermediate: "Intermediate",
  advanced: "Advanced",
};

export const STATUS_LABELS: Record<SessionStatus, string> = {
  active: "Active",
  paused: "Paused",
  ended: "Ended",
};

export const EXPLANATION_LANGUAGE_LABELS = { en: "English", ja: "日本語 (Japanese)" } as const;

export function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(iso),
  );
}
