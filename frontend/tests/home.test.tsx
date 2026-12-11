import { render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import userEvent from "@testing-library/user-event";
import HomePage from "@/app/page";
import { ME, SCENARIOS, mockApi, session } from "./apiMock";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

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
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "What would you like to talk about?",
    );
    expect(screen.getByText("日本語で、話そう。")).toHaveAttribute("lang", "ja");
    expect(screen.getByText(/Demo mode · no sign-in/)).toBeInTheDocument();
  });

  it("lists existing sessions with scenario title and status", async () => {
    render(<HomePage />);
    const recent = await screen.findByRole("region", { name: "Recent conversations" });
    const link = await within(recent).findByRole("link", { name: /Restaurant roleplay/ });
    expect(link).toHaveAttribute("href", "/sessions/11111111-1111-4111-8111-111111111111");
    expect(screen.getAllByText("Active")).toHaveLength(2);
    // A speaking style other than standard is shown (ADR 007).
    expect(link).not.toHaveTextContent("Kansai");
    // An AI-written title replaces the scenario name, which stays in the details line.
    const titled = await within(recent).findByRole("link", { name: /Weekend movie with a friend/ });
    expect(titled).toHaveTextContent("Kansai-ben (関西弁)");
    expect(titled).toHaveTextContent("Free conversation ·");
  });

  it("marks the page in the navigation and opens the setup for a scenario", async () => {
    render(<HomePage />);
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");
    expect(within(nav).getByRole("link", { name: "Practice" })).not.toHaveAttribute("aria-current");
    const start = screen.getByRole("region", { name: "Start a conversation" });
    expect(await within(start).findByRole("link", { name: /Restaurant roleplay/ })).toHaveAttribute(
      "href",
      "/practice?scenario=restaurant",
    );
  });

  describe("the feature panel", () => {
    const withSessions = (items: unknown[]) =>
      mockApi({
        "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
        "GET /api/v1/sessions": () => ({ status: 200, body: { items } }),
      });

    it("continues the newest conversation that was begun and not ended", async () => {
      withSessions([
        session({ id: "empty", turn_count: 0 }),
        session({ id: "over", status: "ended", turn_count: 8 }),
        session({ id: "open", status: "paused", turn_count: 6 }),
      ]);
      render(<HomePage />);
      expect(await screen.findByRole("link", { name: /Continue talking/ })).toHaveAttribute(
        "href",
        "/sessions/open",
      );
    });

    it("suggests a first conversation when there is nothing to continue", async () => {
      withSessions([]);
      const { container } = render(<HomePage />);
      expect(await screen.findByRole("link", { name: /Start talking/ })).toHaveAttribute(
        "href",
        "/practice?scenario=free_conversation",
      );
      expect(screen.getByRole("link", { name: "Start your first conversation" })).toHaveAttribute(
        "href",
        "/practice",
      );
      await screen.findAllByRole("link", { name: /Restaurant roleplay/ });
      const { violations } = await axe.run(container, {
        rules: { "color-contrast": { enabled: false } },
      });
      expect(violations).toEqual([]);
    });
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
      expect(await screen.findByText("No conversations yet.")).toBeInTheDocument();
      expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1);
      expect(screen.getByRole("heading", { name: "Recent conversations" })).toHaveFocus();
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
