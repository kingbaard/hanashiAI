import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const OPENING = "33333333-3333-4333-8333-333333333333";
const LIST = `GET /api/v1/sessions/${SID}/turns`;
const EVENTS = `GET /api/v1/turns/${OPENING}/events`;

const line = { sequence_no: 1, in_reply_to_turn_id: null, answered_text: null, text: "久しぶり！" };
const spoken = reply(line);
const waiting = reply({
  ...line,
  status: "queued",
  text: null,
  audio: { ...(spoken as unknown as { audio: object }).audio, status: "pending", url: null },
});

/** The partner speaks first (ADR 018). */
describe("the partner's opening line", () => {
  const play = () => vi.mocked(window.HTMLMediaElement.prototype.play);
  beforeEach(() => play().mockClear());

  it("is waited for, then shown, announced and played", async () => {
    let polls = 0;
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [waiting] } }),
      [EVENTS]: () => {
        const done = ++polls > 1;
        const t = done ? spoken : waiting;
        return { status: 200, body: { turn: t, reply: t, done, poll_after_ms: done ? null : 30 } };
      },
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Type instead" }));
    expect(await screen.findByText("Reply: 久しぶり！")).toHaveAttribute("role", "status");
    await waitFor(() => expect(play()).toHaveBeenCalledTimes(1));
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
  });

  it("plays when the line was ready before the page, until the learner has answered", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [spoken] } }) });
    const { unmount } = render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await waitFor(() => expect(play()).toHaveBeenCalledTimes(1));
    unmount();

    const answer = turn({ status: "completed", sequence_no: 2 });
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [spoken, answer] } }) });
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    expect(await screen.findAllByRole("listitem")).toHaveLength(2);
    expect(play()).toHaveBeenCalledTimes(1);
  });

  it("stays silent in an ended session", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [spoken] } }) });
    render(<ConversationPanel sessionId={SID} sessionStatus="ended" />);
    expect(await screen.findByText("久しぶり！")).toBeInTheDocument();
    expect(play()).not.toHaveBeenCalled();
  });

  it("offers a retry if it failed, and lets the learner begin", async () => {
    const failed = reply({
      ...line,
      status: "failed",
      text: null,
      audio: null,
      retryable: true,
      error: { code: "timeout", stage: "conversation", message: "The model took too long." },
    });
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [failed] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    expect(await screen.findByText(/Your partner could not begin/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Type instead" }));
    await user.type(screen.getByRole("textbox"), "やあ");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
  });
});
