import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NewSessionForm } from "@/features/sessions/NewSessionForm";
import { StoryReview } from "@/features/workspace/StoryReview";
import { SCENARIOS, mockApi, session } from "./apiMock";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const WITH_STORY = {
  items: [
    ...SCENARIOS.items,
    {
      id: "storytelling",
      title: "Tell a story",
      title_ja: "ストーリー",
      goal: "Tell a story; your partner listens and asks what happened",
      registers: ["casual", "polite"],
      default_register: "casual",
    },
  ],
};
const IDEAS = { items: [{ en: "A time you got lost", ja: "道に迷ったときのこと" }] };
const ID = "11111111-1111-4111-8111-111111111111";

function review(overrides: Record<string, unknown> = {}) {
  return {
    state: "ready",
    topic: "道に迷った話",
    story: ["先週、京都で道に迷っちゃった。", "おばあさんが助けてくれた。"],
    polished: "先週、京都で道に迷っちゃったんだ。そしたら、おばあさんが助けてくれたの。",
    tips: [
      {
        kind: "connecting",
        tip: "Join the parts with そしたら.",
        quote: "おばあさんが",
        better: "そしたら、おばあさんが",
        turn_id: null,
      },
    ],
    dropped: 1,
    stale: false,
    model_id: "gemma",
    prompt_version: "story-review-prompt-1",
    is_fixture: false,
    ...overrides,
  };
}

describe("storytelling", () => {
  it("asks what the story is about, gives an idea, and sends it as the topic", async () => {
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: WITH_STORY }),
      "GET /api/v1/story-prompts": () => ({ status: 200, body: IDEAS }),
      "POST /api/v1/sessions": () => ({ status: 201, body: session({ scenario: "storytelling" }) }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    await screen.findByRole("combobox", { name: "Politeness" });
    expect(screen.queryByRole("textbox", { name: /story about/ })).not.toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Give me objectives/ })).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /Tell a story/ }));
    const topic = screen.getByRole("textbox", { name: /story about/ });
    expect(screen.queryByRole("checkbox", { name: /Give me objectives/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Give me an idea/ }));
    await waitFor(() => expect(topic).toHaveValue("道に迷ったときのこと (A time you got lost)"));
    await user.clear(topic);
    await user.type(topic, "My trip to Kyoto");
    await user.click(screen.getByRole("button", { name: "Start session" }));

    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.method === "POST")?.body as Record<string, unknown>;
    expect(post.scenario).toBe("storytelling");
    expect(post.objectives).toBe(false);
    expect((post.setup as Record<string, unknown>).story).toBe("My trip to Kyoto");
  });

  it("shows the story as told, told again, and the tips", async () => {
    mockApi({ [`GET /api/v1/sessions/${ID}/story`]: () => ({ status: 200, body: review() }) });
    render(<StoryReview sessionId={ID} ended />);
    const told = await screen.findByRole("region", { name: "As you told it" });
    expect(told).toHaveTextContent("先週、京都で道に迷っちゃった。");
    expect(screen.getByRole("region", { name: "Told again" })).toHaveTextContent("そしたら");
    expect(screen.getByText("Join the parts with そしたら.")).toBeInTheDocument();
    expect(screen.getByText(/1 tip was left out/)).toBeInTheDocument();
  });

  it("says when it waits for the end, and offers a new review after an edit", async () => {
    const calls = mockApi({
      [`GET /api/v1/sessions/${ID}/story`]: () => ({ status: 200, body: review({ stale: true }) }),
      [`POST /api/v1/sessions/${ID}/story/again`]: () => ({
        status: 200,
        body: review({ state: "pending", polished: null, tips: [] }),
      }),
    });
    const user = userEvent.setup();
    render(<StoryReview sessionId={ID} ended />);
    await user.click(await screen.findByRole("button", { name: "Review it again" }));
    expect(await screen.findByText("Writing your story again…")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(true);
  });

  it("before the end, says what will happen", async () => {
    mockApi({
      [`GET /api/v1/sessions/${ID}/story`]: () => ({
        status: 200,
        body: review({ state: "waiting", polished: null, tips: [], dropped: 0 }),
      }),
    });
    render(<StoryReview sessionId={ID} ended={false} />);
    expect(await screen.findByText(/When you end the session/)).toBeInTheDocument();
  });
});
