import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { RobotAvatar } from "@/features/conversation/RobotAvatar";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const LIST = `GET /api/v1/sessions/${SID}/turns`;

const mood = () => document.querySelector("[data-mood]")?.getAttribute("data-mood");

beforeEach(() => {
  window.localStorage.setItem("hanashi.input-mode", "push-to-talk");
  window.localStorage.removeItem("hanashi.avatar");
});

describe("RobotAvatar", () => {
  it("names its state for assistive technology", () => {
    render(<RobotAvatar mood="thinking" />);
    expect(screen.getByRole("img", { name: "AI partner: thinking" })).toBeInTheDocument();
  });
});

describe("avatar in the conversation", () => {
  it("is idle in an active session and asleep in an ended one", async () => {
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [turn({ status: "completed" }), reply()] } }),
    });
    const { unmount } = render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await screen.findAllByRole("listitem");
    expect(mood()).toBe("idle");
    unmount();
    render(<ConversationPanel sessionId={SID} sessionStatus="ended" />);
    await screen.findAllByRole("listitem");
    expect(mood()).toBe("sleeping");
  });

  it("thinks while a reply is pending and looks confused after a failure", async () => {
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [turn({ status: "processing" })] } }),
      [`GET /api/v1/turns/22222222-2222-4222-8222-222222222222/events`]: () => ({
        status: 200,
        body: {
          turn: turn({ status: "processing" }),
          reply: null,
          done: false,
          poll_after_ms: 60_000,
        },
      }),
    });
    const { unmount } = render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await waitFor(() => expect(mood()).toBe("thinking"));
    unmount();

    mockApi({
      [LIST]: () => ({
        status: 200,
        body: {
          items: [
            turn({
              status: "failed",
              retryable: true,
              error: { code: "timeout", message: "The AI did not answer in time." },
            }),
          ],
        },
      }),
    });
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await waitFor(() => expect(mood()).toBe("confused"));
  });

  it("can be switched off, and stays off", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    const { unmount } = render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await screen.findByText(/No turns yet/);
    expect(screen.getByRole("img", { name: /AI partner/ })).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Robot" }));
    expect(screen.queryByRole("img", { name: /AI partner/ })).not.toBeInTheDocument();
    expect(window.localStorage.getItem("hanashi.avatar")).toBe("0");
    unmount();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await screen.findByText(/No turns yet/);
    expect(screen.queryByRole("img", { name: /AI partner/ })).not.toBeInTheDocument();
  });
});

describe("feelings (ADR 030)", () => {
  it("are shown with any mood but sleeping or confused", () => {
    const { rerender } = render(<RobotAvatar mood="speaking" feeling="sad" />);
    expect(
      screen.getByRole("img", { name: "AI partner: speaking, looks sad" }),
    ).toBeInTheDocument();
    rerender(<RobotAvatar mood="sleeping" feeling="sad" />);
    expect(screen.getByRole("img", { name: "AI partner: session not active" })).toBeInTheDocument();
    rerender(<RobotAvatar mood="idle" feeling="neutral" />);
    expect(screen.getByRole("img", { name: "AI partner: waiting" })).toBeInTheDocument();
  });
});
