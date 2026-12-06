import { render, screen } from "@testing-library/react";
import HomePage from "@/app/page";
import { ME, SCENARIOS, mockApi, session } from "./apiMock";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

describe("HomePage", () => {
  beforeEach(() => {
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "GET /api/v1/me": () => ({ status: 200, body: ME }),
      "GET /api/v1/sessions": () => ({ status: 200, body: { items: [session()] } }),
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
    expect(screen.getByText("Active")).toBeInTheDocument();
  });
});
