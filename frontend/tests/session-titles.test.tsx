import { render, renderHook, screen, waitFor } from "@testing-library/react";
import { SessionWorkspace } from "@/features/sessions/SessionWorkspace";
import { titleExpected, useTitleRefresh } from "@/features/sessions/useTitleRefresh";
import type { Session, Turn } from "@/lib/api/client";
import { SCENARIOS, mockApi, reply, session, turn } from "./apiMock";

const ID = "11111111-1111-4111-8111-111111111111";
const TITLE = {
  text: "Ordering ramen and gyoza",
  provider: "openai_compatible",
  model_id: "qwen3.5-9b-ctx8k",
  prompt_version: "session-title-prompt-1",
  is_fixture: false,
  generated_at: "2026-12-02T10:05:00Z",
  source_turns: 4,
};

const s = (o: Record<string, unknown> = {}) => session(o) as unknown as Session;
const learner = (n: number) =>
  turn({ id: `l${n}`, sequence_no: n * 2 - 1, status: "completed" }) as unknown as Turn;
const ai = (n: number) => reply({ id: `a${n}`, sequence_no: n * 2 }) as unknown as Turn;

describe("titleExpected", () => {
  it("waits for a first title after two replies", () => {
    expect(titleExpected(s(), [learner(1), ai(1)])).toBe(false);
    expect(titleExpected(s(), [learner(1), ai(1), learner(2), ai(2)])).toBe(true);
    expect(titleExpected(s({ title: TITLE }), [learner(1), ai(1), learner(2), ai(2)])).toBe(false);
  });

  it("waits for a more specific title after ten turns", () => {
    const turns = [1, 2, 3, 4, 5].flatMap((n) => [learner(n), ai(n)]);
    expect(titleExpected(s({ title: TITLE }), turns.slice(0, 8))).toBe(false);
    expect(titleExpected(s({ title: TITLE }), turns)).toBe(true);
    expect(titleExpected(s({ title: { ...TITLE, source_turns: 10 } }), turns)).toBe(false);
  });

  it("after the end, waits only if the title does not cover the whole conversation", () => {
    const ended = { status: "ended", ended_at: "2026-12-02T10:30:00Z" };
    const three = [learner(1), ai(1), learner(2), ai(2), learner(3), ai(3)];
    expect(titleExpected(s({ ...ended, title: TITLE }), three)).toBe(true); // covers 4 of 6
    expect(titleExpected(s({ ...ended, title: { ...TITLE, source_turns: 6 } }), three)).toBe(false);
    expect(titleExpected(s(ended), [learner(1), ai(1)])).toBe(true); // short: no title yet
    expect(titleExpected(s(ended), [])).toBe(false); // nothing said: no title will come
  });
});

describe("useTitleRefresh", () => {
  afterEach(() => vi.useRealTimers());

  it("re-reads the session only while a title is expected", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const calls = mockApi({
      [`GET /api/v1/sessions/${ID}`]: () => ({ status: 200, body: session({ title: TITLE }) }),
    });
    const onSession = vi.fn();
    const { rerender } = renderHook(({ on }) => useTitleRefresh(ID, on, onSession), {
      initialProps: { on: false },
    });
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls).toHaveLength(0);

    rerender({ on: true });
    await vi.advanceTimersByTimeAsync(3_100);
    await waitFor(() =>
      expect(onSession).toHaveBeenCalledWith(expect.objectContaining({ title: TITLE })),
    );
    rerender({ on: false });
    const after = calls.length;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(calls).toHaveLength(after);
  });
});

describe("SessionWorkspace with a title", () => {
  it("shows the AI-written title, keeping the scenario visible and labelled", async () => {
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      [`GET /api/v1/sessions/${ID}/turns`]: () => ({ status: 200, body: { items: [] } }),
      [`GET /api/v1/sessions/${ID}`]: () => ({ status: 200, body: session({ title: TITLE }) }),
    });
    render(<SessionWorkspace sessionId={ID} />);
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(
      "Ordering ramen and gyoza",
    );
    expect(screen.getByText("AI-written title")).toHaveAttribute(
      "title",
      "Title written by qwen3.5-9b-ctx8k",
    );
    expect(screen.getByText(/Restaurant roleplay/)).toBeInTheDocument();
  });
});
