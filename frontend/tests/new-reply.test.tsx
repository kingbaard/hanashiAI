import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const LIST = `GET /api/v1/sessions/${SID}/turns`;
const REGENERATE = `POST /api/v1/turns/${TID}/regenerate`;
const HEARD = "昨日、友達に映画を見ました。";
const SAID = "昨日、友達と映画を見ました。";
const NEW_ID = "44444444-4444-4444-8444-444444444444";

const learner = (o: Record<string, unknown> = {}) =>
  turn({ status: "completed", text: SAID, revision_no: 2, ...o });
const old = reply({ text: "友達に？", answered_text: HEARD });
const offer = () => screen.queryByRole("button", { name: "Get a new reply" });

function show(items: unknown[], more: Parameters<typeof mockApi>[0] = {}, status = "active") {
  const calls = mockApi({ [LIST]: () => ({ status: 200, body: { items } }), ...more });
  render(<ConversationPanel sessionId={SID} sessionStatus={status as "active"} />);
  return calls;
}

beforeEach(() => window.localStorage.setItem("hanashi.input-mode", "push-to-talk"));

describe("a new reply after a correction (ADR 016)", () => {
  it("is offered once an edit is saved, and not before", async () => {
    const revision = (revision_no: number, text: string) => ({
      revision_no,
      text,
      actor: "learner",
      confirmed_at: "2026-12-05T10:00:00Z",
      created_at: "2026-12-05T10:00:00Z",
    });
    show([learner({ text: HEARD, revision_no: 1 }), old], {
      [`PATCH /api/v1/turns/${TID}/transcript`]: () => ({
        status: 200,
        body: {
          turn_id: TID,
          original_text: null,
          current_revision_no: 2,
          confirmed: true,
          revisions: [revision(1, HEARD), revision(2, SAID)],
        },
      }),
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit transcript" }));
    expect(offer()).not.toBeInTheDocument();
    const box = screen.getByRole("textbox", { name: "What you actually said" });
    await user.clear(box);
    await user.type(box, SAID);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(offer()).toBeEnabled());
  });

  it("replaces the old reply when accepted", async () => {
    const fresh = reply({ id: NEW_ID, text: "何の映画？", answered_text: SAID });
    const calls = show([learner(), old], {
      [REGENERATE]: () => ({
        status: 200,
        body: {
          turn: learner({ status: "queued", stage: "replying" }),
          reply: null,
          chunks: [],
          done: false,
          poll_after_ms: 1,
        },
      }),
      [`GET /api/v1/turns/${TID}/events`]: () => ({
        status: 200,
        body: { turn: learner(), reply: fresh, chunks: [], done: true, poll_after_ms: null },
      }),
    });
    expect(await screen.findByText("友達に？")).toBeInTheDocument();
    await userEvent.click(offer()!);
    expect(await screen.findByText("何の映画？")).toBeInTheDocument();
    expect(screen.queryByText("友達に？")).not.toBeInTheDocument();
    expect(offer()).not.toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { expected_revision_no: 2, discard_later: false },
    ]);
  });

  it("goes away when the learner keeps the reply", async () => {
    const calls = show([learner(), old]);
    await userEvent.click(await screen.findByRole("button", { name: "Keep this one" }));
    expect(offer()).not.toBeInTheDocument();
    expect(screen.getByText("友達に？")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("keeps the old reply and says so when the request fails", async () => {
    show([learner(), old], {
      [REGENERATE]: () => ({
        status: 409,
        body: { error: { code: "turn_in_progress", message: "wait a moment" } },
      }),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Get a new reply" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("wait a moment");
    expect(screen.getByText("友達に？")).toBeInTheDocument();
    expect(offer()).toBeEnabled();
  });

  it("is not offered for earlier turns", async () => {
    const later = [
      turn({ id: "55555555-5555-4555-8555-555555555555", sequence_no: 3, status: "completed" }),
      reply({
        id: NEW_ID,
        sequence_no: 4,
        in_reply_to_turn_id: "55555555-5555-4555-8555-555555555555",
      }),
    ];
    show([learner(), old, ...later]);
    await screen.findByText("友達に？");
    expect(offer()).not.toBeInTheDocument();
  });

  it("is not offered in an ended session", async () => {
    show([learner(), old], {}, "ended");
    await screen.findByText("友達に？");
    expect(offer()).not.toBeInTheDocument();
  });
});
