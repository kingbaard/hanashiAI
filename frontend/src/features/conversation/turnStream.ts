import type { ReplyChunk, Turn, TurnEvents } from "@/lib/api/client";

export type TurnStreamHandlers = {
  onTurn: (turn: Turn) => void;
  /** The reply as it streams (`status: "processing"`, text growing), then completed. */
  onReply: (reply: Turn) => void;
  /** A sentence whose audio is ready (or failed), in order. */
  onChunk: (chunk: ReplyChunk) => void;
  /** Final state; the stream is closed. */
  onDone: (events: TurnEvents) => void;
  /** The live connection could not deliver the turn: poll `/events` instead. */
  onFallback: () => void;
};

/**
 * Follows one learner turn over Server-Sent Events (`GET /turns/{id}/stream`, ADR 005). The
 * browser reconnects by itself after a network drop and resumes after the last chunk id.
 * Returns a function that closes the stream, or null if EventSource is unavailable.
 */
export function openTurnStream(turnId: string, handlers: TurnStreamHandlers): (() => void) | null {
  if (typeof EventSource === "undefined") return null;
  const source = new EventSource(`/api/v1/turns/${encodeURIComponent(turnId)}/stream`);
  let finished = false;

  function finish(fallback: boolean) {
    if (finished) return;
    finished = true;
    source.close();
    if (fallback) handlers.onFallback();
  }

  function on<T>(event: string, handle: (data: T) => void) {
    source.addEventListener(event, (e) => {
      if (finished) return;
      let data: T;
      try {
        data = JSON.parse((e as MessageEvent<string>).data) as T;
      } catch {
        finish(true);
        return;
      }
      handle(data);
    });
  }

  on<Turn>("turn", handlers.onTurn);
  on<Turn>("reply", handlers.onReply);
  on<ReplyChunk>("chunk", handlers.onChunk);
  on<TurnEvents>("done", (data) => {
    finish(false);
    handlers.onDone(data);
  });
  on<unknown>("timeout", () => finish(true));
  on<unknown>("gone", () => finish(true));
  source.addEventListener("error", () => {
    // CONNECTING: the browser retries by itself. CLOSED: it gave up (e.g. HTTP error).
    if (source.readyState === EventSource.CLOSED) finish(true);
  });
  return () => finish(false);
}
