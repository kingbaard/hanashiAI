import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NewSessionForm } from "@/features/sessions/NewSessionForm";
import { SessionWorkspace } from "@/features/sessions/SessionWorkspace";
import { SCENARIOS, mockApi, reply, session, turn } from "./apiMock";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const ID = "11111111-1111-4111-8111-111111111111";
const TURNS = [
  turn({ id: "l1", sequence_no: 1, status: "completed" }),
  reply({ id: "a1", sequence_no: 2 }),
];

function scene(objectives: unknown) {
  return {
    session_id: ID,
    version: 1,
    source_turn_id: "a1",
    restaurant: null,
    wrap_up: null,
    narrations: [],
    manager: null,
    updated_at: "2026-12-08T12:00:00Z",
    objectives,
  };
}

const READY = {
  state: "ready",
  source: "model",
  items: [
    { id: "o1", text: "Ask how to get to the station.", met: true, met_turn_id: "a1" },
    { id: "o2", text: "Ask how long it takes.", met: false, met_turn_id: null },
  ],
  generator: {
    provider: "openai_compatible",
    model_id: "gemma4-12b-ctx8k",
    prompt_version: "objectives-prompt-1",
    is_fixture: false,
  },
};

function workspace(scenes: unknown[]) {
  let n = 0;
  return mockApi({
    "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
    [`GET /api/v1/sessions/${ID}`]: () => ({ status: 200, body: session({ scenario: "travel" }) }),
    [`GET /api/v1/sessions/${ID}/turns`]: () => ({ status: 200, body: { items: TURNS } }),
    [`GET /api/v1/sessions/${ID}/scene`]: () => ({
      status: 200,
      body: scenes[Math.min(n++, scenes.length - 1)],
    }),
  });
}

describe("session objectives (ADR 011)", () => {
  it("are asked for from the new-session form", async () => {
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({ status: 201, body: session() }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    const box = await screen.findByRole("checkbox", { name: /Give me objectives/ });
    expect(box).not.toBeChecked();
    await user.click(box);
    await user.click(screen.getByRole("button", { name: "Start session" }));
    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toMatchObject({ objectives: true });
  });

  it("show while being written, then as a checklist with what was reached", async () => {
    workspace([
      scene({ state: "pending", source: null, items: [], generator: null }),
      scene(READY),
    ]);
    render(<SessionWorkspace sessionId={ID} />);
    const card = await screen.findByRole("region", { name: "Objectives" });
    expect(card).toHaveTextContent("Writing your objectives…");
    const list = await within(card).findByRole("list", {}, { timeout: 3000 });
    const items = within(list).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Ask how to get to the station. (reached)");
    expect(items[1]).toHaveTextContent("Ask how long it takes. (not reached yet)");
    expect(card).toHaveTextContent("1 of 2 reached");
    expect(card).toHaveTextContent("Written by gemma4-12b-ctx8k");
    expect(card).toHaveTextContent("Your partner does not know them");
  });

  it("say when they are the standard fallback, and are absent when not asked for", async () => {
    workspace([scene({ ...READY, source: "template", generator: null })]);
    const { unmount } = render(<SessionWorkspace sessionId={ID} />);
    expect(await screen.findByRole("region", { name: "Objectives" })).toHaveTextContent(
      "Standard objectives",
    );
    unmount();
    workspace([scene(null)]);
    render(<SessionWorkspace sessionId={ID} />);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("region", { name: "Objectives" })).not.toBeInTheDocument();
  });
});
