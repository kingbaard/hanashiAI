import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import HomePage from "@/app/page";
import { ME, SCENARIOS, mockApi, session } from "./apiMock";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

describe("HomePage", () => {
  beforeEach(() => {
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "GET /api/v1/me": () => ({ status: 200, body: ME }),
      "GET /api/v1/sessions": () => ({
        status: 200,
        body: {
          items: [
            session(),
            session({
              id: "33333333-3333-4333-8333-333333333333",
              scenario: "free_conversation",
              register: "casual",
              speaking_style: "kansai",
              title: {
                text: "Weekend movie with a friend",
                provider: "openai_compatible",
                model_id: "qwen3.5-9b-ctx8k",
                prompt_version: "session-title-prompt-1",
                is_fixture: false,
                generated_at: "2026-12-02T10:05:00Z",
                source_turns: 4,
              },
            }),
          ],
        },
      }),
    });
  });

  it("renders the main landmark, heading and demo-mode notice", () => {
    render(<HomePage />);
    expect(screen.getByRole("main")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Practice spoken Japanese");
    expect(screen.getByText("話してみよう")).toHaveAttribute("lang", "ja");
    expect(screen.getByText(/Demo mode · no sign-in/)).toBeInTheDocument();
  });

  it("lists existing sessions with scenario title and status", async () => {
    render(<HomePage />);
    const link = await screen.findByRole("link", { name: /Restaurant roleplay/ });
    expect(link).toHaveAttribute("href", "/sessions/11111111-1111-4111-8111-111111111111");
    expect(screen.getAllByText("Active")).toHaveLength(2);
    // A speaking style other than standard is shown (ADR 007).
    expect(link).not.toHaveTextContent("Kansai");
    // An AI-written title replaces the scenario name, which stays in the details line.
    const titled = await screen.findByRole("link", { name: /Weekend movie with a friend/ });
    expect(titled).toHaveTextContent("Kansai-ben (関西弁)");
    expect(titled).toHaveTextContent("Free conversation ·");
  });

  describe("deleting a session", () => {
    const ID = "11111111-1111-4111-8111-111111111111";
    const api = (status: number) =>
      mockApi({
        "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
        "GET /api/v1/me": () => ({ status: 200, body: ME }),
        "GET /api/v1/sessions": () => ({ status: 200, body: { items: [session()] } }),
        [`DELETE /api/v1/sessions/${ID}`]: () => ({
          status,
          body:
            status === 204 ? undefined : { error: { code: "not_ready", message: "Try again." } },
        }),
      });
    const button = () => screen.findByRole("button", { name: /^Delete Restaurant roleplay/ });
    afterEach(() => vi.restoreAllMocks());

    it("asks first, then removes it from the list", async () => {
      const calls = api(204);
      const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
      render(<HomePage />);
      await userEvent.click(await button());
      expect(confirm).toHaveBeenCalledWith(expect.stringContaining("cannot be undone"));
      expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(0);

      confirm.mockReturnValue(true);
      await userEvent.click(await button());
      expect(await screen.findByText("No sessions yet.")).toBeInTheDocument();
      expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1);
      expect(screen.getByRole("heading", { name: "Your sessions" })).toHaveFocus();
    });

    it("keeps it and says so if the server refuses", async () => {
      api(503);
      vi.spyOn(window, "confirm").mockReturnValue(true);
      render(<HomePage />);
      await userEvent.click(await button());
      await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
      expect(await button()).toBeEnabled();
    });
  });
});
