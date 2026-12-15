import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ReplyAnalysis } from "@/features/analysis/ReplyAnalysis";
import { mockApi } from "./apiMock";

const TID = "22222222-2222-4222-8222-222222222222";
const ROUTE = `GET /api/v1/turns/${TID}/analysis`;
// 😀 is one code point, two UTF-16 units: the highlight must still land on に.
const TEXT = "😀友達に映画を見ました。";

const OK = (rationale = "fine") => ({ status: "ok", rationale });

function item(o: Record<string, unknown>) {
  return {
    id: crypto.randomUUID(),
    key: "grammar-1",
    category: "grammar",
    disposition: "correction",
    verification_state: "accepted",
    start_cp: 3,
    end_cp: 4,
    original_text: "に",
    suggestion: "と",
    explanation: "Use と for doing something together with someone.",
    lexical_kind: null,
    usage_status: null,
    dictionary_refs: [],
    partner_question: null,
    verification_note: null,
    ...o,
  };
}

function analysis(o: Record<string, unknown> = {}) {
  return {
    turn_id: TID,
    revision_no: 1,
    state: "completed",
    text: TEXT,
    assessments: {
      grammar: { status: "issues_found", rationale: "particle" },
      naturalness: OK(),
      register: OK("polite throughout"),
      loanword_usage: OK("no English-derived words"),
      responsiveness: OK("answers the question"),
    },
    items: [item({})],
    withheld: [],
    provenance: {
      provider: "fake",
      model_id: "fake-analysis-v1",
      prompt_version: "fake-prompt-0",
      schema_version: "reply-analysis-1",
      dictionary_version: "fixture-1",
      is_fixture: true,
      analyzed_at: "2026-12-05T12:00:00Z",
    },
    error_code: null,
    ...o,
  };
}

const ok = (body: unknown) => () => ({ status: 200, body });

describe("ReplyAnalysis", () => {
  it("summarizes, then shows independent categories and a located correction", async () => {
    mockApi({ [ROUTE]: ok(analysis()) });
    const user = userEvent.setup();
    const { container } = render(<ReplyAnalysis turnId={TID} revisionNo={1} text={TEXT} />);
    await user.click(await screen.findByText("Feedback: 1 correction"));
    expect(container.querySelector("mark")!.textContent).toBe("に");
    expect(screen.getByText("と")).toBeInTheDocument();
    expect(screen.getByText("Correction")).toBeInTheDocument();
    const grammar = screen.getByText("Grammar", { selector: "dt" }).closest("div")!;
    expect(within(grammar).getByText("Points below")).toBeInTheDocument();
    const register = screen.getByText("Politeness level", { selector: "dt" }).closest("div")!;
    expect(within(register).getByText("OK")).toBeInTheDocument();
    expect(
      screen.getByText(/Test analyzer \(fixtures\), not a language model/),
    ).toBeInTheDocument();
    expect(screen.getByText(/pronunciation is not assessed/)).toBeInTheDocument();
  });

  it("labels loanword findings by kind and status, with dictionary provenance", async () => {
    mockApi({
      [ROUTE]: ok(
        analysis({
          text: "その話のエビデンスはありますか。",
          items: [
            item({
              category: "loanword_usage",
              disposition: "suggestion",
              start_cp: 4,
              end_cp: 9,
              original_text: "エビデンス",
              suggestion: "証拠",
              explanation: "In everyday talk 証拠 is usual.",
              lexical_kind: "established_loanword",
              usage_status: "context_limited",
              dictionary_refs: [
                { entry_id: "jmdict:1080510", sense_index: 1, dataset_version: "2026-12-06" },
              ],
            }),
          ],
        }),
      ),
    });
    const user = userEvent.setup();
    render(<ReplyAnalysis turnId={TID} revisionNo={1} text="その話のエビデンスはありますか。" />);
    await user.click(await screen.findByText("Feedback: 1 suggestion"));
    expect(screen.getByText("established loanword, depends on the setting")).toBeInTheDocument();
    expect(screen.getByText(/jmdict:1080510, sense 1 \(release 2026-12-06\)/)).toBeInTheDocument();
    expect(screen.queryByText("Correction")).not.toBeInTheDocument();
  });

  it("shows the partner's question a reply left unanswered", async () => {
    const reply = "お会計をお願いします。";
    mockApi({
      [ROUTE]: ok(
        analysis({
          text: reply,
          assessments: {
            grammar: OK(),
            naturalness: OK(),
            register: OK(),
            loanword_usage: OK(),
            responsiveness: { status: "issues_found", rationale: "the rice question" },
          },
          items: [
            item({
              key: "responsiveness-1",
              category: "responsiveness",
              start_cp: 0,
              end_cp: 11,
              original_text: reply,
              suggestion: "ご飯は大丈夫です。お会計をお願いします。",
              explanation: "Your partner offered rice; answer before asking for the bill.",
              partner_question: "ご飯と一緒にどうですか？",
            }),
          ],
        }),
      ),
    });
    const user = userEvent.setup();
    render(<ReplyAnalysis turnId={TID} revisionNo={1} text={reply} />);
    await user.click(await screen.findByText("Feedback: 1 correction"));
    expect(screen.getByText("ご飯と一緒にどうですか？")).toBeInTheDocument();
    expect(screen.getByText(/Your partner asked:/)).toBeInTheDocument();
    const row = screen.getByText("Answering your partner", { selector: "dt" }).closest("div")!;
    expect(within(row).getByText("Points below")).toBeInTheDocument();
  });

  it("keeps withheld points apart and says they are not mistakes", async () => {
    mockApi({
      [ROUTE]: ok(
        analysis({
          items: [],
          withheld: [
            item({
              verification_state: "abstained",
              start_cp: null,
              end_cp: null,
              original_text: "猫が",
              verification_note: "The quoted words are not in this transcript.",
            }),
          ],
        }),
      ),
    });
    const user = userEvent.setup();
    render(<ReplyAnalysis turnId={TID} revisionNo={1} text={TEXT} />);
    await user.click(await screen.findByText("Feedback: no problems found"));
    await user.click(screen.getByText(/1 point not shown: could not be checked/));
    expect(screen.getByText(/The quoted words are not in this transcript/)).toBeInTheDocument();
    expect(screen.queryByText("Correction")).not.toBeInTheDocument();
  });

  it("polls while pending and shows the result when it arrives", async () => {
    let calls = 0;
    mockApi({
      [ROUTE]: () => {
        calls += 1;
        return {
          status: 200,
          body:
            calls < 3 ? analysis({ state: "pending", assessments: null, items: [] }) : analysis(),
        };
      },
    });
    render(<ReplyAnalysis turnId={TID} revisionNo={1} text={TEXT} pollMs={5} />);
    expect(await screen.findByRole("status")).toHaveTextContent("Checking your Japanese…");
    expect(await screen.findByText("Feedback: 1 correction")).toBeInTheDocument();
    expect(calls).toBe(3);
  });

  it("never shows findings for other text: after an edit it says it is updating", async () => {
    // The server already has revision 2 (stale); the old revision-1 findings are not returned.
    mockApi({
      [ROUTE]: ok(
        analysis({
          state: "stale",
          revision_no: 2,
          text: "友達と映画を見ました。",
          assessments: null,
          items: [],
        }),
      ),
    });
    const { rerender } = render(
      <ReplyAnalysis turnId={TID} revisionNo={2} text="友達と映画を見ました。" pollMs={60_000} />,
    );
    expect(await screen.findByText("Updating feedback for your edit…")).toBeInTheDocument();
    // A completed analysis of different text than the one displayed is not shown either.
    mockApi({ [ROUTE]: ok(analysis()) });
    rerender(<ReplyAnalysis turnId={TID} revisionNo={3} text="別の文です。" pollMs={60_000} />);
    await waitFor(() => expect(screen.getByText("Checking your Japanese…")).toBeInTheDocument());
    expect(screen.queryByText(/correction/)).not.toBeInTheDocument();
  });

  it("a failed analysis says the conversation is unaffected; nothing for AI replies", async () => {
    mockApi({
      [ROUTE]: ok(
        analysis({ state: "failed", assessments: null, items: [], error_code: "timeout" }),
      ),
    });
    const { unmount } = render(<ReplyAnalysis turnId={TID} revisionNo={1} text={TEXT} />);
    expect(await screen.findByText(/The conversation is not affected/)).toBeInTheDocument();
    unmount();

    mockApi({
      [ROUTE]: ok(analysis({ state: "not_applicable", text: null, assessments: null, items: [] })),
    });
    const { container } = render(<ReplyAnalysis turnId={TID} revisionNo={null} text="AIの返事" />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("a failed analysis can be tried again, then shows the new result", async () => {
    let failed = true;
    const calls = mockApi({
      [ROUTE]: () => ({
        status: 200,
        body: failed
          ? analysis({ state: "failed", assessments: null, items: [], error_code: "unavailable" })
          : analysis(),
      }),
      [`POST /api/v1/turns/${TID}/analysis/retry`]: () => {
        failed = false;
        return { status: 200, body: analysis({ state: "pending", assessments: null, items: [] }) };
      },
    });
    const user = userEvent.setup();
    render(<ReplyAnalysis turnId={TID} revisionNo={1} text={TEXT} pollMs={5} />);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Feedback: 1 correction")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("offers to check again after a load error", async () => {
    let fail = true;
    mockApi({
      [ROUTE]: () =>
        fail
          ? { status: 503, body: { error: { code: "x", message: "x" } } }
          : { status: 200, body: analysis() },
    });
    const user = userEvent.setup();
    render(<ReplyAnalysis turnId={TID} revisionNo={1} text={TEXT} />);
    const again = await screen.findByRole("button", { name: "Check again" });
    fail = false;
    await user.click(again);
    expect(await screen.findByText("Feedback: 1 correction")).toBeInTheDocument();
  });
});
