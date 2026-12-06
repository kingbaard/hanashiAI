import type { Register, SessionStatus, SkillLevel } from "@/lib/api/client";

export const REGISTER_LABELS: Record<Register, string> = {
  casual: "Casual (普通形)",
  polite: "Polite (です・ます)",
  formal: "Formal (敬語)",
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
