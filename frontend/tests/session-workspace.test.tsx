import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SessionWorkspace } from "@/features/sessions/SessionWorkspace";
import { SCENARIOS, mockApi, session } from "./apiMock";

const ID = "11111111-1111-4111-8111-111111111111";

function routes(initial: ReturnType<typeof session>) {
  let current = initial;
  const transition =
    (status: string, extra: Record<string, unknown> = {}) =>
    () => {
      current = { ...current, status, ...extra };
      return { status: 200, body: current };
    };
  return {
    "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
    [`GET /api/v1/sessions/${ID}/turns`]: () => ({ status: 200, body: { items: [] } }),
    [`GET /api/v1/sessions/${ID}`]: () => ({ status: 200, body: current }),
    [`POST /api/v1/sessions/${ID}/pause`]: transition("paused"),
    [`POST /api/v1/sessions/${ID}/resume`]: transition("active"),
    [`POST /api/v1/sessions/${ID}/end`]: transition("ended", { ended_at: "2026-12-02T10:30:00Z" }),
  };
}

describe("SessionWorkspace", () => {
  it("shows session details and pause/end controls for an active session", async () => {
    mockApi(routes(session()));
    render(<SessionWorkspace sessionId={ID} />);
    expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent(
      "Restaurant roleplay",
    );
    expect(screen.getByText("Polite (です・ます)")).toBeInTheDocument();
    expect(screen.getByText("Standard Japanese (標準語)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Resume" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "End session" })).toBeInTheDocument();
  });

  it("pauses, resumes and ends, announcing each change and moving focus to the heading", async () => {
    const calls = mockApi(routes(session()));
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);

    await user.click(await screen.findByRole("button", { name: "Pause" }));
    expect(await screen.findByRole("button", { name: "Resume" })).toBeInTheDocument();
    expect(screen.getByText("Session paused.")).toHaveAttribute("role", "status");
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Resume" }));
    await user.click(await screen.findByRole("button", { name: "End session" }));
    expect(confirm).toHaveBeenCalled();
    expect(await screen.findByText("This session has ended.")).toBeInTheDocument();
    const controls = screen.getByRole("group", { name: "Session controls" });
    // Only export and delete remain once a session has ended (M8).
    expect(
      within(controls)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Delete session"]);
    expect(within(controls).getByRole("link", { name: "Export JSON" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start conversation" })).not.toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path.split("/").pop())).toEqual([
      "pause",
      "resume",
      "end",
    ]);
    confirm.mockRestore();
  });

  it("does not end the session when the confirmation is cancelled", async () => {
    const calls = mockApi(routes(session()));
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    await user.click(await screen.findByRole("button", { name: "End session" }));
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    confirm.mockRestore();
  });

  it("suggests a first line that fits the scenario, with readings", async () => {
    mockApi(routes(session()));
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    const line = (await screen.findByText("You could begin with")).nextElementSibling!;
    expect(line).toHaveAttribute("lang", "ja");
    expect([...line.querySelectorAll("rt")].map((rt) => rt.textContent)).toEqual([
      "ちゅうもん",
      "ねが",
    ]);
    await user.click(screen.getByRole("checkbox", { name: "Furigana" }));
    expect(line).toHaveTextContent("すみません、注文をお願いします。");
  });

  it("shows conflicts from the server", async () => {
    mockApi({
      ...routes(session()),
      [`POST /api/v1/sessions/${ID}/pause`]: () => ({
        status: 409,
        body: {
          error: { code: "invalid_transition", message: "cannot pause a session that is ended" },
        },
      }),
    });
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    await user.click(await screen.findByRole("button", { name: "Pause" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "cannot pause a session that is ended",
    );
  });

  it("shows not found for an unknown session", async () => {
    mockApi({ "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }) });
    render(<SessionWorkspace sessionId={ID} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Session not found.");
  });
});
