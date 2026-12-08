import { render, screen, within } from "@testing-library/react";
import axe from "axe-core";
import userEvent from "@testing-library/user-event";
import { NewSessionForm } from "@/features/sessions/NewSessionForm";
import { SCENARIOS, mockApi, session, styles } from "./apiMock";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

describe("NewSessionForm", () => {
  beforeEach(() => push.mockReset());

  it("offers only the registers of the selected scenario", async () => {
    mockApi({ "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }) });
    const user = userEvent.setup();
    render(<NewSessionForm />);

    const register = await screen.findByRole("combobox", { name: "Register" });
    expect(screen.getByRole("radio", { name: /Free conversation/ })).toBeChecked();
    expect(register).toHaveValue("casual");

    await user.click(screen.getByRole("radio", { name: /Restaurant roleplay/ }));
    expect(register).toHaveValue("polite");
    expect(register).toBeDisabled();

    await user.click(screen.getByRole("radio", { name: /Work \/ school/ }));
    expect(register).toBeEnabled();
    expect([...(register as HTMLSelectElement).options].map((o) => o.value)).toEqual([
      "polite",
      "formal",
    ]);
  });

  it("is keyboard operable and creates the session, then navigates to it", async () => {
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({
        status: 201,
        body: session({ scenario: "work_school", register: "formal" }),
      }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    await screen.findByRole("combobox", { name: "Register" });

    screen.getByRole("radio", { name: /Work \/ school/ }).focus();
    await user.keyboard(" ");
    await user.selectOptions(screen.getByRole("combobox", { name: "Register" }), "formal");
    screen.getByRole("button", { name: "Start session" }).focus();
    await user.keyboard("{Enter}");

    const post = calls.find((c) => c.method === "POST");
    // Speaking styles did not load in this test: standard Japanese is sent.
    expect(post?.body).toEqual({
      scenario: "work_school",
      register: "formal",
      speaking_style: "standard",
      objectives: false,
    });
    expect(push).toHaveBeenCalledWith("/sessions/11111111-1111-4111-8111-111111111111");
  });

  it("shows the server's error message when creation fails", async () => {
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({
        status: 403,
        body: { error: { code: "origin_not_allowed", message: "request origin is not allowed" } },
      }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    await user.click(await screen.findByRole("button", { name: "Start session" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("request origin is not allowed");
    expect(push).not.toHaveBeenCalled();
  });

  describe("speaking style (ADR 007)", () => {
    function setup() {
      const calls = mockApi({
        "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
        "GET /api/v1/speaking-styles": () => ({ status: 200, body: styles() }),
        "POST /api/v1/sessions": () => ({ status: 201, body: session() }),
      });
      const user = userEvent.setup();
      const view = render(<NewSessionForm />);
      return { calls, user, ...view };
    }
    const style = (name: RegExp) => screen.getByRole("radio", { name });

    it("lists every style and disables those without an adapter, saying why", async () => {
      const { container } = setup();
      const group = await screen.findByRole("group", { name: "Speaking style" });
      await within(group).findByRole("radio", { name: /Kansai-ben/ });
      expect(style(/Standard Japanese/)).toBeChecked();
      expect(style(/Kansai-ben/)).toBeEnabled();
      expect(style(/Business/)).toBeDisabled();
      expect(style(/Business/)).toHaveAccessibleName(/No adapter set up on this server/);
      expect(style(/Close friend/)).toBeEnabled();
      expect(
        (await axe.run(container, { rules: { "color-contrast": { enabled: false } } })).violations,
      ).toEqual([]);
    });

    it("limits registers to the style and sends the chosen style", async () => {
      const { user, calls } = setup();
      await user.click(await screen.findByRole("radio", { name: /Close friend/ }));
      const register = screen.getByRole("combobox", { name: "Register" });
      expect(register).toHaveValue("casual");
      expect(register).toBeDisabled(); // close friend is casual only

      await user.click(style(/Kansai-ben/));
      expect([...(register as HTMLSelectElement).options].map((o) => o.value)).toEqual([
        "casual",
        "polite",
      ]);
      await user.selectOptions(register, "polite");
      await user.click(screen.getByRole("button", { name: "Start session" }));
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({
        scenario: "free_conversation",
        register: "polite",
        speaking_style: "kansai",
        objectives: false,
      });
    });

    it("falls back to standard when the scenario does not fit the chosen style", async () => {
      const { user } = setup();
      await user.click(await screen.findByRole("radio", { name: /Close friend/ }));
      await user.click(screen.getByRole("radio", { name: /Restaurant roleplay/ }));
      expect(style(/Close friend/)).toBeDisabled();
      expect(style(/Close friend/)).toHaveAccessibleName(/Does not fit this scenario/);
      expect(style(/Standard Japanese/)).toBeChecked();
      expect(screen.getByRole("combobox", { name: "Register" })).toHaveValue("polite");
    });
  });
});
