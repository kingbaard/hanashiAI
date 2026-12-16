import axe from "axe-core";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SessionWorkspace } from "@/features/sessions/SessionWorkspace";
import { SCENARIOS, mockApi, session } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const voice = (id: string, description: string, gender: string) => ({
  id,
  name: id,
  description,
  gender,
  credit: `VOICEVOX:${id}`,
  sample_url: `/api/v1/voices/${id}/sample`,
});
const ITEMS = [voice("14", "Soft and warm", "female"), voice("42", "Husky old man", "male")];

/** The partner's voice is chosen before the conversation begins (ADR 019). */
describe("VoiceStage", () => {
  const play = () => vi.mocked(window.HTMLMediaElement.prototype.play);
  beforeEach(() => play().mockClear());

  async function open(polls = 0, chooseStatus = 200, friend: unknown = null) {
    let asked = 0;
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      [`GET /api/v1/sessions/${SID}`]: () => ({
        status: 200,
        body: session({ choosing_voice: true }),
      }),
      [`GET /api/v1/sessions/${SID}/turns`]: () => ({ status: 200, body: { items: [] } }),
      [`GET /api/v1/sessions/${SID}/voices`]: () => {
        const ready = asked++ >= polls;
        return {
          status: 200,
          body: {
            state: ready ? "ready" : "pending",
            suggested: ready ? "42" : null,
            chosen: null,
            items: ITEMS,
            friend,
          },
        };
      },
      [`POST /api/v1/sessions/${SID}/voice`]: () => ({
        status: chooseStatus,
        body: chooseStatus === 200 ? session() : { error: { code: "x", message: "Broken." } },
      }),
    });
    const { container } = render(<SessionWorkspace sessionId={SID} />);
    await screen.findByRole("heading", { name: "How should your partner sound?" });
    const chosen = () => calls.find((c) => c.method === "POST")?.body;
    return { calls, chosen, container, user: userEvent.setup() };
  }
  const begin = () => screen.getByRole("button", { name: "Begin conversation" });

  it("proposes the voice that fits and begins with it", async () => {
    const { chosen, container, user } = await open();
    const fits = await screen.findByRole("radio", { name: /Husky old man.*Fits your partner/ });
    expect(fits).toBeChecked();
    expect(screen.getAllByRole("radio")[0]).toBe(fits);
    expect(screen.queryByRole("button", { name: "Start conversation" })).not.toBeInTheDocument();
    expect((await axe.run(container)).violations).toEqual([]);
    await user.click(begin());
    expect(chosen()).toEqual({ voice: "42" });
    expect(await screen.findByRole("button", { name: "Type instead" })).toBeInTheDocument();
  });

  it("lets the learner choose the second partner's voice too (ADR 048)", async () => {
    const friend = { name: "美咲", suggested: "14", chosen: null };
    const { chosen, container, user } = await open(0, 200, friend);
    const pick = await screen.findByRole("combobox", { name: /And 美咲\?/ });
    expect(pick).toHaveValue("14"); // matched to them, not the partner's
    expect((await axe.run(container)).violations).toEqual([]);
    await user.selectOptions(pick, "42");
    expect(play()).toHaveBeenCalled();
    await user.click(begin());
    expect(chosen()).toEqual({ voice: "42", friend_voice: "42" });
  });

  it("waits for a described partner's voice before showing the list", async () => {
    await open(1);
    expect(screen.getByText(/Finding a voice/)).toBeInTheDocument();
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(begin()).toBeDisabled();
    expect(await screen.findByRole("radio", { name: /Husky old man/ })).toBeChecked();
    expect(begin()).toBeEnabled();
  });

  it("lets the learner choose if matching is slow, and leaves their choice alone", async () => {
    const { user } = await open(10);
    const soft = await screen.findByRole("radio", { name: /Soft and warm/ }, { timeout: 5000 });
    await user.click(soft);
    expect(begin()).toBeEnabled();
    expect(await screen.findByText(/Fits your partner/, {}, { timeout: 3000 })).toBeInTheDocument();
    expect(soft).toBeChecked();
    expect(screen.getAllByRole("radio")[0]).toBe(soft);
  }, 10000);

  it("plays a voice when it is picked and on request", async () => {
    const { chosen, user } = await open();
    await user.click(await screen.findByRole("radio", { name: /Soft and warm/ }));
    expect(play()).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("Voice sample")).toHaveAttribute(
      "src",
      "/api/v1/voices/14/sample",
    );
    await user.click(begin());
    await waitFor(() => expect(chosen()).toEqual({ voice: "14" }));
  });

  it("stays when the choice could not be saved", async () => {
    const { user } = await open(0, 503);
    await screen.findByText(/Fits your partner/);
    await user.click(begin());
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(begin()).toBeEnabled();
  });
});
