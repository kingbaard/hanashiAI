import { render, screen } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const LIST = `GET /api/v1/sessions/${SID}/turns`;
const SUBMIT = `POST /api/v1/sessions/${SID}/turns`;
const EVENTS = `GET /api/v1/turns/${TID}/events`;

async function typedBox(user: UserEvent) {
  await user.click(await screen.findByRole("button", { name: "Type instead" }));
  return screen.getByRole("textbox");
}

function pendingThenDone(pollsBeforeDone = 1) {
  let polls = 0;
  return () => {
    polls += 1;
    const done = polls > pollsBeforeDone;
    return {
      status: 200,
      body: done
        ? { turn: turn({ status: "completed" }), reply: reply(), done: true, poll_after_ms: null }
        : { turn: turn({ status: "processing" }), reply: null, done: false, poll_after_ms: 10 },
    };
  };
}

describe("ConversationPanel", () => {
  it("renders the persisted conversation with Japanese marked lang=ja", async () => {
    mockApi({
      [LIST]: () => ({
        status: 200,
        body: { items: [turn({ status: "completed" }), reply()] },
      }),
    });
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(screen.getByText("メニューをください。")).toHaveAttribute("lang", "ja");
    expect(screen.getByText("はい、どうぞ。")).toHaveAttribute("lang", "ja");
  });

  it("sends with idempotency ids, polls, and shows and announces the reply", async () => {
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [SUBMIT]: () => ({
        status: 202,
        body: { turn: turn(), reply: null, done: false, poll_after_ms: 10 },
      }),
      [EVENTS]: pendingThenDone(),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.type(await typedBox(user), "メニューをください。");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(screen.getByText("Reply: はい、どうぞ。")).toHaveAttribute("role", "status");
    expect(screen.getByRole("textbox")).toHaveValue("");
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toMatchObject({ text: "メニューをください。" });
    expect((post.body as { client_turn_id: string }).client_turn_id).toMatch(/^[0-9a-f-]{36}$/);
    expect(post.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("retries a network failure with the same client_turn_id and Idempotency-Key", async () => {
    let attempts = 0;
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [SUBMIT]: () => {
        attempts += 1;
        if (attempts === 1) throw new TypeError("network down");
        return { status: 202, body: { turn: turn(), reply: null, done: false, poll_after_ms: 10 } };
      },
      [EVENTS]: pendingThenDone(0),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.type(await typedBox(user), "メニューをください。");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("はい、どうぞ。", {}, { timeout: 3000 })).toBeInTheDocument();

    const posts = calls.filter((c) => c.method === "POST");
    expect(posts).toHaveLength(2);
    expect(posts[0]!.body).toEqual(posts[1]!.body);
    expect(posts[0]!.headers.get("Idempotency-Key")).toBe(posts[1]!.headers.get("Idempotency-Key"));
  });

  it("sends on Ctrl+Enter but not on Enter (IME conversion) or during composition", async () => {
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [SUBMIT]: () => ({
        status: 202,
        body: { turn: turn(), reply: null, done: false, poll_after_ms: 10 },
      }),
      [EVENTS]: pendingThenDone(),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const box = await typedBox(user);
    await user.type(box, "こんにちは");
    await user.keyboard("{Enter}");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("resumes polling a pending turn after reload", async () => {
    window.localStorage.setItem("hanashi.input-mode", "push-to-talk");
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [turn({ status: "processing" })] } }),
      [EVENTS]: pendingThenDone(),
    });
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    expect(await screen.findByRole("img", { name: "Thinking of a reply…" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Record" })).toBeDisabled();
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Record" })).toBeEnabled();
  });

  it("shows a failed turn's reason", async () => {
    mockApi({
      [LIST]: () => ({
        status: 200,
        body: {
          items: [
            turn({
              status: "failed",
              error: {
                code: "unavailable",
                message: "The conversation model is unavailable. Is the LLM server running?",
              },
            }),
          ],
        },
      }),
    });
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    expect(await screen.findByText(/Is the LLM server running\?/)).toBeInTheDocument();
  });

  it("disables input while the session is paused", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="paused" />);
    expect(await screen.findByText("Paused. Resume the session to continue.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start conversation" })).toBeDisabled();
    expect(await typedBox(user)).toBeDisabled();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("replaces the input with a way to start again once the session has ended", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    render(<ConversationPanel sessionId={SID} sessionStatus="ended" />);
    expect(await screen.findByText("This session has ended.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start conversation" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Type instead" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start another conversation" })).toHaveAttribute(
      "href",
      "/practice",
    );
  });

  it("shows server-side conflicts", async () => {
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [SUBMIT]: () => ({
        status: 409,
        body: {
          error: { code: "turn_in_progress", message: "wait for the reply to the previous turn" },
        },
      }),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.type(await typedBox(user), "はい");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("wait for the reply");
  });
});
