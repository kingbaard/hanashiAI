import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const LIST = `GET /api/v1/sessions/${SID}/turns`;
const TRANSCRIPT = `/api/v1/turns/${TID}/transcript`;
const HEARD = "昨日、友達に映画を見ました。";
const SAID = "昨日、友達と映画を見ました。";

const voiceTurn = (o: Record<string, unknown> = {}) =>
  turn({
    status: "completed",
    input_mode: "voice",
    text: HEARD,
    original_text: HEARD,
    confirmed: false,
    ...o,
  });

function revision(revision_no: number, text: string, actor = "learner") {
  return {
    revision_no,
    text,
    actor,
    confirmed_at: actor === "learner" ? "2026-12-05T10:00:00Z" : null,
    created_at: "2026-12-05T10:00:00Z",
  };
}

function transcript(revisions: ReturnType<typeof revision>[], confirmed = true) {
  return {
    turn_id: TID,
    original_text: HEARD,
    current_revision_no: revisions.at(-1)!.revision_no,
    confirmed,
    revisions,
  };
}

async function learnerItem() {
  const items = await screen.findAllByRole("listitem");
  return within(items[0]!);
}

beforeEach(() => {
  window.localStorage.setItem("hanashi.input-mode", "push-to-talk");
});

describe("TranscriptEditor", () => {
  it("confirms an unconfirmed speech-recognition transcript", async () => {
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [voiceTurn(), reply()] } }),
      [`PATCH ${TRANSCRIPT}`]: () => ({
        status: 200,
        body: transcript([{ ...revision(1, HEARD, "asr"), confirmed_at: "2026-12-05T10:01:00Z" }]),
      }),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const item = await learnerItem();
    expect(item.getByText(/speech recognition, unconfirmed/)).toBeInTheDocument();
    await user.click(item.getByRole("button", { name: "Confirm transcript" }));
    expect(await item.findByText(/transcript \(confirmed\)/)).toBeInTheDocument();
    expect(item.queryByRole("button", { name: "Confirm transcript" })).not.toBeInTheDocument();
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({
      action: "confirm",
      expected_revision_no: 1,
    });
  });

  it("saves what the learner said, keeps the original visible, and can revert", async () => {
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [voiceTurn(), reply()] } }),
      [`PATCH ${TRANSCRIPT}`]: (body) => {
        const b = body as { action: string };
        return b.action === "edit"
          ? { status: 200, body: transcript([revision(1, HEARD, "asr"), revision(2, SAID)]) }
          : {
              status: 200,
              body: transcript([revision(1, HEARD, "asr"), revision(2, SAID), revision(3, HEARD)]),
            };
      },
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const item = await learnerItem();
    await user.click(item.getByRole("button", { name: "Edit transcript" }));
    const box = item.getByRole("textbox", { name: "What you actually said" });
    expect(box).toHaveValue(HEARD);
    expect(box).toHaveFocus();
    await user.clear(box);
    await user.type(box, SAID);
    await user.keyboard("{Control>}{Enter}{/Control}");

    expect(await item.findByText(SAID)).toBeInTheDocument();
    expect(item.getByText(/corrected by you/)).toBeInTheDocument();
    expect(item.getByText(HEARD)).toBeInTheDocument(); // "Speech recognition heard: …"
    await waitFor(() =>
      expect(item.getByRole("button", { name: "Edit transcript" })).toHaveFocus(),
    );
    expect(calls.filter((c) => c.method === "PATCH")[0]!.body).toEqual({
      action: "edit",
      expected_revision_no: 1,
      text: SAID,
    });

    await user.click(item.getByRole("button", { name: "Revert to what was heard" }));
    await waitFor(() => expect(item.queryByText(SAID)).not.toBeInTheDocument());
    expect(calls.filter((c) => c.method === "PATCH")[1]!.body).toEqual({
      action: "revert",
      expected_revision_no: 2,
      revert_to_revision_no: 1,
    });
  });

  it("on a conflict loads the latest version and keeps the draft", async () => {
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [voiceTurn(), reply()] } }),
      [`PATCH ${TRANSCRIPT}`]: () => ({
        status: 409,
        body: { error: { code: "revision_conflict", message: "stale" } },
      }),
      [`GET ${TRANSCRIPT}`]: () => ({
        status: 200,
        body: transcript([revision(1, HEARD, "asr"), revision(2, "別のタブの編集。")]),
      }),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const item = await learnerItem();
    await user.click(item.getByRole("button", { name: "Edit transcript" }));
    const box = item.getByRole("textbox", { name: "What you actually said" });
    await user.clear(box);
    await user.type(box, SAID);
    await user.click(item.getByRole("button", { name: "Save" }));
    expect(await item.findByRole("alert")).toHaveTextContent(/changed in another tab/);
    expect(box).toHaveValue(SAID); // nothing typed is lost
  });

  it("Esc cancels an edit without saving", async () => {
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [voiceTurn(), reply()] } }),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const item = await learnerItem();
    await user.click(item.getByRole("button", { name: "Edit transcript" }));
    await user.type(item.getByRole("textbox", { name: "What you actually said" }), "x");
    await user.keyboard("{Escape}");
    expect(item.queryByRole("textbox")).not.toBeInTheDocument();
    expect(item.getByText(HEARD)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });

  it("typed turns are the learner's own words: no speech-recognition label or confirm", async () => {
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [turn({ status: "completed" }), reply()] } }),
    });
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const item = await learnerItem();
    expect(item.queryByText(/speech recognition/)).not.toBeInTheDocument();
    expect(item.queryByRole("button", { name: "Confirm transcript" })).not.toBeInTheDocument();
    expect(item.getByRole("button", { name: "Edit transcript" })).toBeInTheDocument();
  });
});
