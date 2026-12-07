import { render, screen } from "@testing-library/react";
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
});
