import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Me = components["schemas"]["Me"];
export type Preferences = components["schemas"]["Preferences"];
export type PreferencesUpdate = components["schemas"]["PreferencesUpdate"];
export type Scenario = components["schemas"]["ScenarioOut"];
export type Session = components["schemas"]["Session"];
export type SessionStatus = Session["status"];
export type Register = Session["register"];
export type SessionSetup = components["schemas"]["SessionSetup"];
export type SessionVoices = components["schemas"]["SessionVoices"];
export type Turn = components["schemas"]["Turn"];
export type TurnEvents = components["schemas"]["TurnEvents"];
export type ReplyChunk = components["schemas"]["ReplyChunk"];
export type Transcript = components["schemas"]["Transcript"];
export type TurnTokens = components["schemas"]["TurnTokens"];
export type TurnAnalysis = components["schemas"]["TurnAnalysis"];
export type FeedbackItem = components["schemas"]["FeedbackItemOut"];
export type Word = components["schemas"]["Word"];
export type DictionaryCandidate = components["schemas"]["DictionaryCandidate"];
export type DictionaryLookup = components["schemas"]["DictionaryLookup"];
export type DictionaryProvenance = components["schemas"]["DictionaryProvenance"];
export type SkillLevel = Session["skill_level"];

/**
 * Same-origin client for /api/v1 (Caddy routes it to FastAPI). The browser adds the
 * Origin header that the API requires on mutations (ADR 002). No credentials here.
 */
export const api = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "http://localhost" : window.location.origin,
  // Resolve fetch per call so tests can stub globalThis.fetch.
  fetch: (request) => globalThis.fetch(request),
});

type ErrorBody =
  { error?: { code?: string; message?: string }; detail?: { msg?: string }[] | string } | undefined;

/** Human-readable message from an API error body (ErrorResponse or 422 validation). */
export function errorMessage(error: unknown, fallback = "Something went wrong."): string {
  const body = error as ErrorBody;
  if (body?.error?.message) return body.error.message;
  if (Array.isArray(body?.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  return fallback;
}

export type SessionAnalyses = components["schemas"]["SessionAnalyses"];
export type SessionVocabulary = components["schemas"]["SessionVocabulary"];
export type VocabularyItem = components["schemas"]["VocabularyItem"];
export type SessionGrammar = components["schemas"]["SessionGrammar"];
export type GrammarPatternUse = components["schemas"]["GrammarPatternUse"];
export type Occurrence = components["schemas"]["Occurrence"];
export type SessionSummary = components["schemas"]["SessionSummary"];
export type SpeakingStyle = components["schemas"]["SpeakingStyleOut"];
export type SpeakingStyleId = SpeakingStyle["id"];
export type Narration = components["schemas"]["NarrationOut"];
export type SessionScene = components["schemas"]["SessionScene"];
export type SessionObjectives = components["schemas"]["SessionObjectives"];

export type StudyList = components["schemas"]["StudyListOut"];
export type StudyItem = components["schemas"]["StudyItemOut"];
export type ReviewCard = components["schemas"]["ReviewCard"];
export type Rating = components["schemas"]["ReviewAnswer"]["rating"];
export type StudySuggestions = components["schemas"]["StudySuggestionsOut"];
export type StoryReview = components["schemas"]["StoryReviewOut"];
export type StoryTip = components["schemas"]["StoryTipOut"];
export type SuggestedStudyItem = components["schemas"]["SuggestedStudyItem"];
