import { render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import userEvent from "@testing-library/user-event";
import { NewSessionForm } from "@/features/sessions/NewSessionForm";
import { ME, SCENARIOS, mockApi, session, styles } from "./apiMock";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

describe("NewSessionForm", () => {
  beforeEach(() => push.mockReset());

  it("offers only the registers of the selected scenario", async () => {
    mockApi({ "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }) });
    const user = userEvent.setup();
    render(<NewSessionForm />);

    const register = await screen.findByRole("combobox", { name: "Politeness" });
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
    await screen.findByRole("combobox", { name: "Politeness" });

    screen.getByRole("radio", { name: /Work \/ school/ }).focus();
    await user.keyboard(" ");
    await user.selectOptions(screen.getByRole("combobox", { name: "Politeness" }), "formal");
    screen.getByRole("button", { name: "Start session" }).focus();
    await user.keyboard("{Enter}");

    const post = calls.find((c) => c.method === "POST");
    // Speaking styles did not load in this test: standard Japanese is sent.
    expect(post?.body).toEqual({
      scenario: "work_school",
      register: "formal",
      speaking_style: "standard",
      objectives: false,
      first_speaker: "learner",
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

  it("starts with the scenario it was opened for, or the first if there is no such one", async () => {
    mockApi({ "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }) });
    const { unmount } = render(<NewSessionForm initialScenario="restaurant" />);
    expect(await screen.findByRole("radio", { name: /Restaurant roleplay/ })).toBeChecked();
    unmount();
    render(<NewSessionForm initialScenario="nowhere" />);
    expect(await screen.findByRole("radio", { name: /Free conversation/ })).toBeChecked();
  });

  it("saves a changed level before a session can be started", async () => {
    let saved = () => {};
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "GET /api/v1/me": () => ({ status: 200, body: ME }),
      "PATCH /api/v1/me/preferences": (body) => ({
        status: 200,
        body: { ...ME, preferences: { ...ME.preferences, ...(body as object) } },
      }),
    });
    const answer = globalThis.fetch;
    globalThis.fetch = async (input, init) => {
      const response = await answer(input, init);
      if ((input as Request).method === "PATCH") await new Promise<void>((r) => (saved = r));
      return response;
    };
    const user = userEvent.setup();
    render(<NewSessionForm />);
    const level = await screen.findByRole("combobox", { name: "Your level" });
    expect(level).toHaveValue("beginner");
    await user.selectOptions(level, "advanced");
    const start = screen.getByRole("button", { name: "Start session" });
    expect(start).toBeDisabled();
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ skill_level: "advanced" });
    saved();
    await waitFor(() => expect(start).toBeEnabled());
    expect(level).toHaveValue("advanced");
  });

  it("puts the old level back if it could not be saved", async () => {
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "GET /api/v1/me": () => ({ status: 200, body: ME }),
      "PATCH /api/v1/me/preferences": () => ({ status: 503, body: {} }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    const level = await screen.findByRole("combobox", { name: "Your level" });
    await user.selectOptions(level, "advanced");
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be saved");
    expect(level).toHaveValue("beginner");
    expect(screen.getByRole("button", { name: "Start session" })).toBeEnabled();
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
      expect(style(/Business/)).toHaveAccessibleName(/Not set up yet/);
      expect(style(/Close friend/)).toBeEnabled();
      expect(
        (await axe.run(container, { rules: { "color-contrast": { enabled: false } } })).violations,
      ).toEqual([]);
    });

    it("limits registers to the style and sends the chosen style", async () => {
      const { user, calls } = setup();
      await user.click(await screen.findByRole("radio", { name: /Close friend/ }));
      const register = screen.getByRole("combobox", { name: "Politeness" });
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
        first_speaker: "learner",
      });
    });

    it("falls back to standard when the scenario does not fit the chosen style", async () => {
      const { user } = setup();
      await user.click(await screen.findByRole("radio", { name: /Close friend/ }));
      await user.click(screen.getByRole("radio", { name: /Restaurant roleplay/ }));
      expect(style(/Close friend/)).toBeDisabled();
      expect(style(/Close friend/)).toHaveAccessibleName(/Does not fit this scenario/);
      expect(style(/Standard Japanese/)).toBeChecked();
      expect(screen.getByRole("combobox", { name: "Politeness" })).toHaveValue("polite");
    });
  });

  describe("the learner's own scene (ADR 017)", () => {
    async function open(status = 201) {
      const calls = mockApi({
        "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
        "POST /api/v1/sessions": () => ({ status, body: session() }),
      });
      const { container, unmount } = render(<NewSessionForm />);
      await screen.findByRole("combobox", { name: "Politeness" });
      const sent = () =>
        (calls.find((c) => c.method === "POST")?.body as { setup?: unknown } | undefined)?.setup;
      return { sent, container, unmount, user: userEvent.setup() };
    }
    const start = () => screen.getByRole("button", { name: "Start session" });

    it("sends what was described, and nothing when left empty", async () => {
      const { sent, user, container } = await open();
      await user.type(screen.getByLabelText("What is the situation?"), "  On a night train. ");
      await user.type(screen.getByLabelText(/Who is your partner/), "Grumpy.");
      await user.type(screen.getByLabelText("Their name"), "太郎");
      await user.click(screen.getByRole("radio", { name: "Have never met" }));
      expect((await axe.run(container)).violations).toEqual([]);
      await user.click(start());
      expect(sent()).toEqual({
        situation: "On a night train.",
        partner: "Grumpy.",
        partner_name: "太郎",
        acquainted: false,
      });
    });

    it("takes long descriptions and shows how much is used", async () => {
      const { sent, user } = await open();
      const situation = screen.getByLabelText("What is the situation?");
      expect(situation).toHaveAttribute("maxLength", "1000");
      expect(screen.getByLabelText(/Who is your partner/)).toHaveAttribute("maxLength", "1000");
      expect(screen.queryByText(/\/ 1000/)).not.toBeInTheDocument(); // only past half
      const long = "夜行列車の中。".repeat(100); // 700 characters
      await user.click(situation);
      await user.paste(long);
      expect(screen.getByText("700 / 1000")).toBeInTheDocument();
      await user.click(start());
      expect((sent() as { situation: string }).situation).toBe(long);
    });

    it("sends who the learner is, and remembers it for the next session (ADR 026)", async () => {
      window.localStorage.clear();
      const first = await open();
      expect(first.container.querySelector(".about-you")).not.toHaveAttribute("open");
      await first.user.click(screen.getByText("About you", { selector: "summary" }));
      await first.user.type(screen.getByLabelText("Your name"), " Alex ");
      await first.user.type(screen.getByLabelText("About you"), "A nurse from Leeds.");
      await first.user.click(screen.getByRole("button", { name: "Night train" }));
      expect(screen.getByLabelText("Your name")).toHaveValue(" Alex "); // ideas leave it alone
      await first.user.click(start());
      expect(first.sent()).toMatchObject({ learner_name: "Alex", learner: "A nurse from Leeds." });
      first.unmount();

      const second = await open();
      expect(second.container.querySelector(".about-you")).toHaveAttribute("open");
      expect(screen.getByLabelText("About you")).toHaveValue("A nurse from Leeds.");
      await second.user.click(screen.getByRole("radio", { name: /Restaurant/ }));
      await second.user.click(start());
      expect(second.sent()).toEqual({ learner_name: "Alex", learner: "A nurse from Leeds." });
      window.localStorage.clear();
    });

    it("follows the politeness level until the learner chooses", async () => {
      const { sent, user } = await open();
      expect(screen.getByRole("radio", { name: "Know each other" })).toBeChecked();
      await user.selectOptions(screen.getByRole("combobox", { name: "Politeness" }), "polite");
      expect(screen.getByRole("radio", { name: "Have never met" })).toBeChecked();
      await user.click(start());
      expect(sent()).toBeUndefined();
    });

    it("fills in an idea, which can be cleared", async () => {
      const { user } = await open();
      await user.click(screen.getByRole("button", { name: "Night train" }));
      expect(screen.getByLabelText("What is the situation?")).toHaveValue(
        "We sit next to each other on a night train that has stopped in the snow.",
      );
      await user.click(screen.getByRole("button", { name: "Clear" }));
      expect(screen.getByLabelText("What is the situation?")).toHaveValue("");
    });

    it("is folded away, without the question of knowing each other, in other scenarios", async () => {
      const { user, container } = await open();
      expect(container.querySelector(".scene-fields")).toHaveAttribute("open");
      await user.click(screen.getByRole("radio", { name: /Restaurant/ }));
      expect(container.querySelector(".scene-fields")).not.toHaveAttribute("open");
      expect(screen.queryByText("You two")).not.toBeInTheDocument();
    });
  });

  it("does not ask close friends whether they have met", async () => {
    mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "GET /api/v1/speaking-styles": () => ({ status: 200, body: styles() }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    await user.click(await screen.findByRole("radio", { name: "Have never met" }));
    await user.click(await screen.findByRole("radio", { name: /Close friend/ }));
    expect(screen.queryByText("You two")).not.toBeInTheDocument();
  });

  it("can bring a friend along (ADR 027)", async () => {
    window.localStorage.clear();
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({ status: 201, body: session() }),
    });
    render(<NewSessionForm />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("checkbox", { name: /Add a second partner/ }));
    await user.click(screen.getByRole("button", { name: "Start session" }));
    const body = calls.find((c) => c.method === "POST")?.body as { setup?: unknown };
    expect(body.setup).toEqual({ group: true });
  });

  it("lets the learner describe and name the second partner (ADR 048)", async () => {
    window.localStorage.clear();
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({ status: 201, body: session() }),
    });
    render(<NewSessionForm />);
    const user = userEvent.setup();
    expect(screen.queryByRole("textbox", { name: /Who are they/ })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("checkbox", { name: /Add a second partner/ }));
    await user.type(screen.getByRole("textbox", { name: /Who are they/ }), "My older sister.");
    await user.type(screen.getByRole("textbox", { name: /Their name \(optional\)/ }), "花子");
    await user.click(screen.getByRole("button", { name: "Start session" }));
    const body = calls.find((c) => c.method === "POST")?.body as { setup?: unknown };
    expect(body.setup).toEqual({ group: true, friend: "My older sister.", friend_name: "花子" });
  });

  it("lets the partner speak first (ADR 018)", async () => {
    const calls = mockApi({
      "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
      "POST /api/v1/sessions": () => ({ status: 201, body: session() }),
    });
    const user = userEvent.setup();
    render(<NewSessionForm />);
    expect(await screen.findByRole("radio", { name: "I do" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "My partner" }));
    await user.click(screen.getByRole("button", { name: "Start session" }));
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({
      first_speaker: "partner",
    });
  });
});
