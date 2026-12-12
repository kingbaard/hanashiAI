import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TranslateReply } from "@/features/conversation/TranslateReply";
import { mockApi } from "./apiMock";

const URL = "POST /api/v1/turns/a1/translation";
const MADE = {
  text: "Miso ramen is popular.",
  language: "en",
  model_id: "fake",
  prompt_version: null,
  generated_at: "2026-12-11T10:00:00Z",
};

describe("TranslateReply (ADR 028)", () => {
  it("asks once, then shows and hides the English", async () => {
    const calls = mockApi({ [URL]: () => ({ status: 200, body: MADE }) });
    const user = userEvent.setup();
    render(<TranslateReply turnId="a1" />);
    const button = screen.getByRole("button", { name: "English" });
    await user.click(button);
    expect(await screen.findByText(MADE.text)).toHaveAttribute("lang", "en");
    expect(button).toHaveAttribute("aria-expanded", "true");
    await user.click(screen.getByRole("button", { name: "Hide English" }));
    expect(screen.queryByText(MADE.text)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByText(MADE.text)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("says when it failed, and can be tried again", async () => {
    let fail = true;
    mockApi({
      [URL]: () =>
        fail
          ? {
              status: 503,
              body: { error: { code: "translation_unavailable", message: "Try again." } },
            }
          : { status: 200, body: MADE },
    });
    const user = userEvent.setup();
    render(<TranslateReply turnId="a1" />);
    await user.click(screen.getByRole("button", { name: "English" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again.");
    fail = false;
    await user.click(screen.getByRole("button", { name: "English" }));
    expect(await screen.findByText(MADE.text)).toBeInTheDocument();
  });
});
