import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Drills } from "@/features/study/Drills";
import { mockApi } from "./apiMock";

const POINT = {
  id: "te-iru",
  label: "Ongoing action or state",
  label_ja: "～ている",
  explanation: "て form + いる.",
  example: "今、本を読んでいます。",
  example_en: "I'm reading a book now.",
  checkable: true,
};

const ITEM = {
  id: "g-1",
  list_id: "list-2",
  kind: "grammar",
  entry_id: "te-iru",
  sense_index: 1,
  expression: "～ている",
  reading: "",
  ruby: [{ text: "～ている", reading: null }],
  meaning: "Ongoing action or state: て form + いる.",
  note: null,
  source_sentence: null,
  source_session_id: null,
  due_at: new Date().toISOString(),
  reviews: 0,
  lapses: 0,
};

const INTERVALS = { again: 60, hard: 330, good: 600, easy: 8 * 86400 };

function drill(extra: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: "d-1",
    item_id: "g-1",
    kind: "fill_blank",
    point: POINT,
    prompt: "今、本を＿＿います。",
    translation: "I'm reading a book now.",
    hint: "use 読む",
    model_id: "gemma",
    is_fixture: false,
    learner_answer: null,
    verdict: null,
    verdict_source: null,
    feedback: null,
    corrected: null,
    answers: null,
    learner_verdict: null,
    ...extra,
  };
}

describe("Drills", () => {
  it("asks, checks the answer and schedules by the result", async () => {
    let done = false;
    const calls = mockApi({
      "GET /api/v1/study/review": () =>
        done
          ? { status: 200, body: { items: [], due_total: 0 } }
          : { status: 200, body: { items: [{ item: ITEM, intervals: INTERVALS }], due_total: 1 } },
      "POST /api/v1/study/items/g-1/drills": () => ({ status: 201, body: drill() }),
      "POST /api/v1/study/drills/d-1/answer": () => ({
        status: 200,
        body: drill({
          learner_answer: "読んで",
          verdict: "correct",
          verdict_source: "exact",
          corrected: "今、本を読んでいます。",
          answers: ["今、本を読んでいます。"],
        }),
      }),
      "POST /api/v1/study/items/g-1/review": () => {
        done = true;
        return { status: 200, body: { item: { ...ITEM, reviews: 1 }, intervals: INTERVALS } };
      },
    });
    const user = userEvent.setup();
    render(<Drills listId={null} onDone={() => undefined} />);
    expect(await screen.findByText("今、本を＿＿います。")).toBeInTheDocument();
    expect(calls.find((c) => c.path === "/api/v1/study/review")!.query.get("kind")).toBe("grammar");
    expect(screen.queryByText(/use 読む/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show a hint" }));
    expect(screen.getByText("Hint: use 読む")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Your answer" }), "読んで{Enter}");
    expect(await screen.findByText("Right")).toBeInTheDocument();
    expect(screen.getByText(/matches a model answer/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Next/ }));
    expect(
      await screen.findByText(/Done: 1 exercise\. No grammar is due now\./),
    ).toBeInTheDocument();
    const review = calls.find((c) => c.path === "/api/v1/study/items/g-1/review")!;
    expect(review.body).toMatchObject({ rating: "good" });
  });

  it("lets the learner overrule the AI, and rates by their call", async () => {
    let judged = drill({
      learner_answer: "読みつつ",
      verdict: "incorrect",
      verdict_source: "model",
      feedback: "This does not use ～ている.",
      corrected: "今、本を読んでいます。",
      answers: ["今、本を読んでいます。"],
    });
    const calls = mockApi({
      "GET /api/v1/study/review": () => ({
        status: 200,
        body: { items: [{ item: ITEM, intervals: INTERVALS }], due_total: 1 },
      }),
      "POST /api/v1/study/items/g-1/drills": () => ({ status: 201, body: drill() }),
      "POST /api/v1/study/drills/d-1/answer": () => ({ status: 200, body: judged }),
      "PUT /api/v1/study/drills/d-1/overrule": (body) => {
        judged = { ...judged, learner_verdict: (body as { verdict: string }).verdict };
        return { status: 200, body: judged };
      },
      "POST /api/v1/study/items/g-1/review": () => ({
        status: 200,
        body: { item: { ...ITEM, reviews: 1 }, intervals: INTERVALS },
      }),
    });
    const user = userEvent.setup();
    render(<Drills listId="list-2" onDone={() => undefined} />);
    await user.type(await screen.findByRole("textbox", { name: "Your answer" }), "読みつつ{Enter}");
    expect(await screen.findByText("Not quite")).toBeInTheDocument();
    expect(screen.getByText(/checked by the AI \(gemma\); it can be wrong/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /again in 1 min/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "I was right" }));
    expect(await screen.findByText(/You counted this as right/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /again in 10 min/ }));
    await waitFor(() =>
      expect(calls.some((c) => c.path === "/api/v1/study/items/g-1/review")).toBe(true),
    );
    const review = calls.find((c) => c.path === "/api/v1/study/items/g-1/review")!;
    expect(review.body).toMatchObject({ rating: "good" });
  });

  it("offers to try again when no exercise could be written", async () => {
    let tries = 0;
    mockApi({
      "GET /api/v1/study/review": () => ({
        status: 200,
        body: { items: [{ item: ITEM, intervals: INTERVALS }], due_total: 1 },
      }),
      "POST /api/v1/study/items/g-1/drills": () => {
        tries += 1;
        return tries === 1
          ? {
              status: 503,
              body: {
                error: {
                  code: "drill_unavailable",
                  message: "no exercise could be written; try again",
                },
              },
            }
          : { status: 201, body: drill() };
      },
    });
    const user = userEvent.setup();
    render(<Drills listId={null} onDone={() => undefined} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("no exercise could be written");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("今、本を＿＿います。")).toBeInTheDocument();
  });
});
