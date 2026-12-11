import { vi } from "vitest";

type Handler = (body: unknown) => { status: number; body?: unknown };
export type Call = {
  method: string;
  path: string;
  /** Query parameters of the request. */
  query: URLSearchParams;
  body: unknown;
  origin: string | null;
  headers: Headers;
};

/**
 * Stubs globalThis.fetch with "METHOD /path" handlers and records every request.
 * A handler that throws simulates a network failure (fetch rejects).
 */
export type UploadedFile = { name: string; type: string; size: number };

/** Minimal multipart parser for assertions (Node's FormData parser rejects jsdom parts). */
function parseMultipart(text: string, contentType: string) {
  const boundary = /boundary=(.+)$/.exec(contentType)?.[1];
  const fields: Record<string, string | UploadedFile> = {};
  for (const part of text.split(`--${boundary}`)) {
    const [head, ...rest] = part.split("\r\n\r\n");
    const name = /name="([^"]+)"/.exec(head ?? "")?.[1];
    if (!name) continue;
    const value = rest.join("\r\n\r\n").replace(/\r\n$/, "");
    const filename = /filename="([^"]*)"/.exec(head ?? "")?.[1];
    fields[name] =
      filename === undefined
        ? value
        : {
            name: filename,
            type: /content-type:\s*(.+)/i.exec(head ?? "")?.[1]?.trim() ?? "",
            size: value.length,
          };
  }
  return fields;
}

export function mockApi(routes: Record<string, Handler>): Call[] {
  const calls: Call[] = [];
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = input instanceof Request ? input : new Request(input, init);
    const url = new URL(request.url);
    let body: unknown;
    const contentType = request.headers.get("content-type") ?? "";
    if (contentType.startsWith("multipart/form-data")) {
      body = parseMultipart(await request.text(), contentType);
    } else {
      const text = request.method === "GET" ? "" : await request.text();
      body = text ? JSON.parse(text) : undefined;
    }
    calls.push({
      method: request.method,
      path: url.pathname,
      query: url.searchParams,
      body,
      origin: url.origin,
      headers: request.headers,
    });
    const handler = routes[`${request.method} ${url.pathname}`];
    const result = handler
      ? handler(body)
      : { status: 404, body: { error: { code: "not_found", message: "not mocked" } } };
    return new Response(result.body === undefined ? null : JSON.stringify(result.body), {
      status: result.status,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
  return calls;
}

export const SCENARIOS = {
  items: [
    {
      id: "free_conversation",
      title: "Free conversation",
      title_ja: "フリートーク",
      goal: "Chat about daily activities or interests",
      registers: ["casual", "polite"],
      default_register: "casual",
    },
    {
      id: "restaurant",
      title: "Restaurant roleplay",
      title_ja: "レストラン",
      goal: "Order, ask questions, pay",
      registers: ["polite"],
      default_register: "polite",
    },
    {
      id: "work_school",
      title: "Work / school exchange",
      title_ja: "職場・学校",
      goal: "Explain tasks and ask clarifying questions",
      registers: ["polite", "formal"],
      default_register: "polite",
    },
  ],
};

export const ME = {
  id: "00000000-0000-4000-8000-000000000001",
  is_demo: true,
  preferences: { explanation_language: "en", skill_level: "beginner", display: { furigana: true } },
};

export function session(overrides: Record<string, unknown> = {}) {
  return {
    id: "11111111-1111-4111-8111-111111111111",
    scenario: "restaurant",
    register: "polite",
    skill_level: "beginner",
    speaking_style: "standard",
    title: null,
    setup: null,
    choosing_voice: false,
    status: "active",
    turn_count: 0,
    created_at: "2026-12-02T10:00:00Z",
    updated_at: "2026-12-02T10:00:00Z",
    ended_at: null,
    ...overrides,
  };
}

export function turn(overrides: Record<string, unknown> = {}) {
  return {
    id: "22222222-2222-4222-8222-222222222222",
    session_id: "11111111-1111-4111-8111-111111111111",
    sequence_no: 1,
    speaker: "learner",
    status: "queued",
    stage: null,
    input_mode: "text",
    text: "メニューをください。",
    revision_no: 1,
    original_text: null,
    confirmed: true,
    in_reply_to_turn_id: null,
    answered_text: null,
    error: null,
    model: null,
    asr: null,
    audio: null,
    interruption: null,
    retryable: false,
    created_at: "2026-12-02T10:00:00Z",
    ...overrides,
  };
}

export function reply(overrides: Record<string, unknown> = {}) {
  return turn({
    id: "33333333-3333-4333-8333-333333333333",
    sequence_no: 2,
    speaker: "assistant",
    status: "completed",
    input_mode: null,
    text: "はい、どうぞ。",
    revision_no: null,
    confirmed: null,
    in_reply_to_turn_id: "22222222-2222-4222-8222-222222222222",
    answered_text: "メニューをください。",
    model: {
      provider: "openai_compatible",
      model_id: "qwen2.5:7b-instruct",
      prompt_version: "conversation-1",
    },
    audio: {
      status: "ready",
      url: "/api/v1/turns/33333333-3333-4333-8333-333333333333/audio",
      mime_type: "audio/wav",
      duration_ms: null,
      voice: "冥鳴ひまり（ノーマル）",
      credit: "VOICEVOX:冥鳴ひまり",
      model: { provider: "voicevox", model_id: "voicevox-engine-0.26.2", prompt_version: null },
      error: null,
    },
    ...overrides,
  });
}

/** Speaking styles (ADR 007): kansai and close friend have adapters, business does not. */
export function styles(available: string[] = ["standard", "kansai", "close_friend"]) {
  const style = (id: string, title: string, title_ja: string, registers: string[]) => ({
    id,
    title,
    title_ja,
    description: `${title} description`,
    registers,
    available: available.includes(id),
    unavailable_reason: available.includes(id) ? null : "adapter_not_configured",
  });
  return {
    items: [
      style("standard", "Standard Japanese", "標準語", ["casual", "polite", "formal"]),
      style("kansai", "Kansai-ben", "関西弁", ["casual", "polite"]),
      style("business", "Business", "ビジネス", ["polite", "formal"]),
      style("close_friend", "Close friend", "親しい友達", ["casual"]),
    ],
  };
}
