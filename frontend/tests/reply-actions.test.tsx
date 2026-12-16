import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const RID = "33333333-3333-4333-8333-333333333333";
const NEW_ID = "44444444-4444-4444-8444-444444444444";
const LIST = `GET /api/v1/sessions/${SID}/turns`;
const SAID = "メニューをください。";

const learner = (o: Record<string, unknown> = {}) =>
  turn({ status: "completed", text: SAID, revision_no: 1, ...o });
const old = reply({ text: "はい、どうぞ。", answered_text: SAID });
const events = (o: Record<string, unknown> = {}) => ({
  turn: learner(),
  reply: null,
  chunks: [],
  done: true,
  poll_after_ms: null,
  ...o,
});

function show(items: unknown[], more: Parameters<typeof mockApi>[0] = {}, status = "active") {
  const calls = mockApi({ [LIST]: () => ({ status: 200, body: { items } }), ...more });
  render(<ConversationPanel sessionId={SID} sessionStatus={status as "active"} />);
  return calls;
}

const button = (name: string) => screen.queryByRole("button", { name });

beforeEach(() => window.localStorage.setItem("hanashi.input-mode", "push-to-talk"));

describe("the partner's latest reply can be deleted or tried again (ADR 043)", () => {
  it("asks for another reply to the same words", async () => {
    const fresh = reply({ id: NEW_ID, text: "メニューはこちらです。", answered_text: SAID });
    const calls = show([learner(), old], {
      [`POST /api/v1/turns/${TID}/regenerate`]: () => ({
        status: 200,
        body: events({
          turn: learner({ status: "queued", stage: "replying" }),
          done: false,
          poll_after_ms: 1,
        }),
      }),
      [`GET /api/v1/turns/${TID}/events`]: () => ({ status: 200, body: events({ reply: fresh }) }),
    });
    await screen.findByText("はい、どうぞ。");
    await userEvent.click(button("New reply")!);
    expect(await screen.findByText("メニューはこちらです。")).toBeInTheDocument();
    expect(screen.queryByText("はい、どうぞ。")).not.toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { expected_revision_no: 1, reply_id: RID, discard_later: false },
    ]);
  });

  it("deletes the reply only after confirming", async () => {
    const calls = show([learner(), old], {
      [`DELETE /api/v1/turns/${TID}/reply`]: () => ({ status: 200, body: events() }),
    });
    await screen.findByText("はい、どうぞ。");
    const user = userEvent.setup();

    await user.click(button("Delete")!);
    expect(screen.getByRole("group", { name: "Delete this reply?" })).toBeInTheDocument();
    expect(button("Keep it")).toHaveFocus(); // the safe choice
    await user.click(button("Keep it")!);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);

    await user.click(button("Delete")!);
    await user.click(button("Delete")!); // the confirming one
    await waitFor(() => expect(screen.queryByText("はい、どうぞ。")).not.toBeInTheDocument());
    const deleted = calls.filter((c) => c.method === "DELETE");
    expect(deleted).toHaveLength(1);
    expect(deleted[0]!.query.get("reply_id")).toBe(RID);
    expect(screen.getByText(SAID)).toBeInTheDocument(); // the learner's turn stays
    expect(button("New reply")).not.toBeInTheDocument(); // nothing left to act on
  });

  it("keeps the reply and says so when deleting fails", async () => {
    show([learner(), old], {
      [`DELETE /api/v1/turns/${TID}/reply`]: () => ({
        status: 409,
        body: { error: { code: "turn_in_progress", message: "wait a moment" } },
      }),
    });
    await screen.findByText("はい、どうぞ。");
    await userEvent.click(button("Delete")!);
    await userEvent.click(button("Delete")!);
    expect(await screen.findByRole("alert")).toHaveTextContent("wait a moment");
    expect(screen.getByText("はい、どうぞ。")).toBeInTheDocument();
  });

  it("is offered only on the latest reply of an active session", async () => {
    const LATER = "55555555-5555-4555-8555-555555555555";
    show([
      learner(),
      old,
      turn({ id: LATER, sequence_no: 3, status: "completed", text: "ありがとう。" }),
      reply({ id: NEW_ID, sequence_no: 4, in_reply_to_turn_id: LATER, text: "どういたしまして。" }),
    ]);
    await screen.findByText("どういたしまして。");
    expect(screen.getAllByRole("button", { name: "New reply" })).toHaveLength(1);
  });

  it("is not offered in an ended session", async () => {
    show([learner(), old], {}, "ended");
    await screen.findByText("はい、どうぞ。");
    expect(button("New reply")).not.toBeInTheDocument();
    expect(button("Delete")).not.toBeInTheDocument();
  });
});

describe("going on from an edited earlier turn (ADR 044)", () => {
  const LATER = "55555555-5555-4555-8555-555555555555";
  const LATER_REPLY = "66666666-6666-4666-8666-666666666666";
  const FIXED = "メニューを見せてください。";
  const revision = (revision_no: number, text: string) => ({
    revision_no,
    text,
    actor: "learner",
    confirmed_at: "2026-12-05T10:00:00Z",
    created_at: "2026-12-05T10:00:00Z",
  });
  const talk = [
    learner(),
    old,
    turn({ id: LATER, sequence_no: 3, status: "completed", text: "ありがとう。", revision_no: 1 }),
    reply({
      id: LATER_REPLY,
      sequence_no: 4,
      in_reply_to_turn_id: LATER,
      text: "どういたしまして。",
    }),
  ];
  const patch = {
    [`PATCH /api/v1/turns/${TID}/transcript`]: () => ({
      status: 200,
      body: {
        turn_id: TID,
        original_text: null,
        current_revision_no: 2,
        confirmed: true,
        revisions: [revision(1, SAID), revision(2, FIXED)],
      },
    }),
  };
  const offer = () => screen.queryByRole("button", { name: "Go on from here" });

  async function editFirst(user: ReturnType<typeof userEvent.setup>) {
    await user.click((await screen.findAllByRole("button", { name: "Edit transcript" }))[0]!);
    const box = screen.getByRole("textbox", { name: "What you actually said" });
    await user.clear(box);
    await user.type(box, FIXED);
    await user.click(screen.getByRole("button", { name: "Save" }));
  }

  it("is offered after an edit, and deletes what came after when accepted", async () => {
    const fresh = reply({ id: NEW_ID, text: "はい、こちらです。", answered_text: FIXED });
    const calls = show(talk, {
      ...patch,
      [`POST /api/v1/turns/${TID}/regenerate`]: () => ({
        status: 200,
        body: events({
          turn: learner({ text: FIXED, revision_no: 2, status: "queued", stage: "replying" }),
          done: false,
          poll_after_ms: 1,
        }),
      }),
      [`GET /api/v1/turns/${TID}/events`]: () => ({
        status: 200,
        body: events({ turn: learner({ text: FIXED, revision_no: 2 }), reply: fresh }),
      }),
    });
    await screen.findByText("どういたしまして。");
    expect(offer()).not.toBeInTheDocument();
    const user = userEvent.setup();
    await editFirst(user);
    await waitFor(() => expect(offer()).toBeEnabled());
    expect(screen.getByText(/The 3 turns after this one will be deleted/)).toBeInTheDocument();

    await user.click(offer()!);
    expect(await screen.findByText("はい、こちらです。")).toBeInTheDocument();
    for (const gone of ["はい、どうぞ。", "ありがとう。", "どういたしまして。"]) {
      expect(screen.queryByText(gone)).not.toBeInTheDocument();
    }
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { expected_revision_no: 2, reply_id: RID, discard_later: true },
    ]);
  });

  it("goes away when the learner keeps the conversation", async () => {
    const calls = show(talk, patch);
    await screen.findByText("どういたしまして。");
    const user = userEvent.setup();
    await editFirst(user);
    await user.click(await screen.findByRole("button", { name: "Keep the conversation" }));
    expect(offer()).not.toBeInTheDocument();
    expect(screen.getByText("どういたしまして。")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });
});

describe("the partner's reaction to an action (ADR 045)", () => {
  const REACTION = "77777777-7777-4777-8777-777777777777";
  const reaction = reply({
    id: REACTION,
    sequence_no: 3,
    in_reply_to_turn_id: null,
    answered_text: null,
    text: "あ、裏だね！",
  });

  it("can be deleted", async () => {
    const calls = show([learner(), old, reaction], {
      [`DELETE /api/v1/turns/${REACTION}`]: () => ({ status: 204, body: undefined }),
    });
    await screen.findByText("あ、裏だね！");
    const user = userEvent.setup();
    await user.click(button("Delete")!);
    expect(screen.getByRole("group", { name: "Delete this reaction?" })).toBeInTheDocument();
    await user.click(button("Delete")!);
    await waitFor(() => expect(screen.queryByText("あ、裏だね！")).not.toBeInTheDocument());
    expect(screen.getByText("はい、どうぞ。")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1);
  });

  it("can be made again (ADR 046)", async () => {
    const NEWER = "88888888-8888-4888-8888-888888888888";
    const fresh = reply({
      id: NEWER,
      sequence_no: 3,
      in_reply_to_turn_id: null,
      answered_text: null,
      text: "表だったらよかったのに！",
    });
    const calls = show([learner(), old, reaction], {
      [`POST /api/v1/turns/${REACTION}/reaction/regenerate`]: () => ({
        status: 200,
        body: { scene: { narrations: [] }, reaction_turn_id: NEWER },
      }),
      [`GET /api/v1/turns/${NEWER}/events`]: () => ({
        status: 200,
        body: { turn: fresh, reply: null, chunks: [], done: true, poll_after_ms: null },
      }),
    });
    await screen.findByText("あ、裏だね！");
    await userEvent.click(button("New reply")!);
    expect(await screen.findByText("表だったらよかったのに！")).toBeInTheDocument();
    expect(screen.queryByText("あ、裏だね！")).not.toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("says so when the partner waits this time", async () => {
    show([learner(), old, reaction], {
      [`POST /api/v1/turns/${REACTION}/reaction/regenerate`]: () => ({
        status: 200,
        body: { scene: { narrations: [] }, reaction_turn_id: null },
      }),
    });
    await screen.findByText("あ、裏だね！");
    await userEvent.click(button("New reply")!);
    expect(await screen.findByText("Waits for you this time.")).toBeInTheDocument();
    expect(screen.queryByText("あ、裏だね！")).not.toBeInTheDocument();
  });

  it("is not offered on the partner's opening line", async () => {
    show([
      reply({ id: REACTION, sequence_no: 1, in_reply_to_turn_id: null, text: "いらっしゃい！" }),
    ]);
    await screen.findByText("いらっしゃい！");
    expect(button("Delete")).not.toBeInTheDocument();
  });
});
