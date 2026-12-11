import { render, screen, waitFor } from "@testing-library/react";
import { PartnerStage } from "@/features/conversation/PartnerStage";
import { SessionWorkspace } from "@/features/sessions/SessionWorkspace";
import { SCENARIOS, mockApi, reply, session, turn } from "./apiMock";

const ID = "11111111-1111-4111-8111-111111111111";
const KENTA = {
  relationship: "friend" as const,
  name: "健太",
  reading: "けんた",
  about: "Office worker in Yokohama",
};
const WAITER = { relationship: "stranger" as const, name: null, reading: null, about: "Waiter" };

describe("who the partner is", () => {
  it("shows a friend's name, with its reading when furigana is on", () => {
    const { rerender } = render(<PartnerStage mood="idle" avatar={false} partner={KENTA} />);
    expect(screen.getByRole("heading")).toHaveTextContent("Your partner: 健太けんた");
    expect(screen.getByText("Office worker in Yokohama")).toBeInTheDocument();
    rerender(<PartnerStage mood="idle" avatar={false} partner={KENTA} furigana={false} />);
    expect(screen.getByRole("heading")).toHaveTextContent(/健太$/);
  });

  it("says that a stranger's name is not known yet", () => {
    render(<PartnerStage mood="idle" avatar={false} partner={WAITER} />);
    expect(screen.getByRole("heading")).toHaveTextContent("Your partner");
    expect(screen.getByText("Name not known yet")).toBeInTheDocument();
    expect(screen.getByText("Waiter")).toBeInTheDocument();
  });

  it("names the partner in the transcript once known", async () => {
    const body = {
      session_id: ID,
      partner: KENTA,
      version: null,
      source_turn_id: null,
      restaurant: null,
      wrap_up: null,
      narrations: [],
      manager: null,
      updated_at: null,
      objectives: null,
    };
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      [`GET /api/v1/sessions/${ID}`]: () => ({ status: 200, body: session() }),
      [`GET /api/v1/sessions/${ID}/turns`]: () => ({
        status: 200,
        body: { items: [turn({ status: "completed" }), reply()] },
      }),
      [`GET /api/v1/sessions/${ID}/scene`]: () => ({ status: 200, body }),
    });
    render(<SessionWorkspace sessionId={ID} />);
    // Beside the robot and on the reply.
    await waitFor(() => expect(screen.getAllByText("健太")).toHaveLength(2));
    expect(screen.queryByText("Partner")).not.toBeInTheDocument();
  });
});
