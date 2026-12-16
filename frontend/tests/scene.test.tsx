import axe from "axe-core";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SessionWorkspace } from "@/features/sessions/SessionWorkspace";
import { lastReplyId } from "@/features/scene/useScene";
import type { Turn } from "@/lib/api/client";
import { SCENARIOS, mockApi, reply, session, turn } from "./apiMock";

const ID = "11111111-1111-4111-8111-111111111111";
const TURNS = [
  turn({ id: "l1", sequence_no: 1, status: "completed" }),
  reply({ id: "a1", sequence_no: 2 }),
];

const RESTAURANT = {
  shop_name: "らーめん一番",
  shop_reading: "らーめんいちばん",
  shop_type: "ラーメン屋",
  menu: [
    {
      id: "miso_ramen",
      name: "味噌ラーメン",
      reading: "みそラーメン",
      price: 850,
      category: "main",
    },
    { id: "gyoza", name: "餃子", reading: "ぎょうざ", price: 400, category: "side" },
  ],
  order: [
    { item_id: "miso_ramen", name: "味噌ラーメン", quantity: 1, line_total: 850 },
    { item_id: "gyoza", name: "餃子", quantity: 2, line_total: 800 },
  ],
  total: 1650,
  stage: "paying",
};

function scene(o: Record<string, unknown> = {}) {
  return {
    session_id: ID,
    version: 3,
    source_turn_id: "a1",
    restaurant: RESTAURANT,
    wrap_up: null,
    narrations: [],
    manager: {
      provider: "openai_compatible",
      model_id: "qwen2.5:7b-instruct",
      prompt_version: "scene-manager-prompt-1",
      is_fixture: false,
    },
    updated_at: "2026-12-07T12:00:00Z",
    ...o,
  };
}

function setup(
  sceneBody: unknown,
  turns: unknown[] = TURNS,
  more: Parameters<typeof mockApi>[0] = {},
) {
  return mockApi({
    "GET /api/v1/scenarios": () => ({ status: 200, body: SCENARIOS }),
    [`GET /api/v1/sessions/${ID}`]: () => ({
      status: 200,
      body: session({ scenario: "restaurant" }),
    }),
    [`GET /api/v1/sessions/${ID}/turns`]: () => ({ status: 200, body: { items: turns } }),
    [`GET /api/v1/sessions/${ID}/scene`]: () => ({ status: 200, body: sceneBody }),
    [`POST /api/v1/sessions/${ID}/end`]: () => ({
      status: 200,
      body: session({ scenario: "restaurant", status: "ended", ended_at: "2026-12-07T12:01:00Z" }),
    }),
    ...more,
  });
}

describe("scene card", () => {
  it("shows the menu, the order and the server's total", async () => {
    setup(scene());
    render(<SessionWorkspace sessionId={ID} />);
    const menu = await screen.findByRole("table", { name: "Menu" });
    expect(within(menu).getByText("850円")).toBeInTheDocument();
    const order = screen.getByRole("table", { name: "Your order" });
    expect(within(order).getByText("餃子 ×2")).toBeInTheDocument();
    expect(within(order).getByText("1,650円")).toBeInTheDocument();
    expect(screen.getByText(/Paying/)).toBeInTheDocument();
    expect(screen.getByText(/Kept by qwen2.5:7b-instruct/)).toBeInTheDocument();
  });

  it("shows a narrated line after the reply it followed", async () => {
    const ruby = [
      { text: "雨", reading: "あめ" },
      { text: "です。", reading: null },
    ];
    const line = { kind: "event", text: "雨です。", ruby, after_turn_id: "a1", en: "It rains." };
    setup(scene({ narrations: [line] }), [
      ...TURNS,
      turn({ id: "l2", sequence_no: 3, status: "completed" }),
    ]);
    render(<SessionWorkspace sessionId={ID} />);
    const list = await screen.findByRole("list", { name: "Conversation turns" });
    const reading = await within(list).findByText("あめ");
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(4);
    expect(items[2]).toContainElement(reading); // learner, reply, narration, learner
    await userEvent.click(screen.getByRole("checkbox", { name: "Furigana" }));
    expect(items[2]).toHaveTextContent(/^雨です。$/);
    await userEvent.click(screen.getByRole("checkbox", { name: "Scene in English" }));
    expect(items[2]).toHaveTextContent(/^It rains\.$/);
    expect(items[2]).toHaveAttribute("lang", "en");
  });

  it("is absent for scenarios without a scene", async () => {
    setup(scene({ restaurant: null, version: null, source_turn_id: null, manager: null }));
    render(<SessionWorkspace sessionId={ID} />);
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("table", { name: "Menu" })).not.toBeInTheDocument();
  });

  it("shows where the characters are", async () => {
    const place = (ja: string, en: string, reading: string) => ({
      ja,
      en,
      ruby: [{ text: ja, reading }],
    });
    const park = place("公園", "A park", "こうえん");
    setup(scene({ setting: { together: true, learner: park, partner: park } }));
    const { unmount } = render(<SessionWorkspace sessionId={ID} />);
    const card = await screen.findByRole("region", { name: "Setting" });
    expect(card).toHaveTextContent("公園");
    expect(card).toHaveTextContent("A park");
    expect(card).not.toHaveTextContent("Partner");
    unmount();

    const home = place("家", "Home", "いえ");
    setup(scene({ setting: { together: false, learner: home, partner: park } }));
    const apart = render(<SessionWorkspace sessionId={ID} />);
    const both = await screen.findByRole("region", { name: "Setting" });
    expect(within(both).getByText("You").closest("div")).toHaveTextContent("Home");
    expect(within(both).getByText("Partner").closest("div")).toHaveTextContent("A park");
    apart.unmount();

    setup(scene({ setting: null }));
    render(<SessionWorkspace sessionId={ID} />);
    expect(await screen.findByRole("region", { name: "Setting" })).toHaveTextContent(
      "Not known yet",
    );
  });

  it("follows the last completed reply", () => {
    expect(lastReplyId(TURNS as unknown as Turn[])).toBe("a1");
    expect(lastReplyId([])).toBeNull();
  });
});

describe("offer to go somewhere", () => {
  const place = { ja: "公園", en: "A park", ruby: [{ text: "公園", reading: "こうえん" }] };
  const offered = scene({ restaurant: null, move_offer: { place, after_turn_id: "a1" } });

  it.each([
    ["Go there", true],
    ["Stay here", false],
  ])("sends the answer: %s", async (name, go) => {
    const path = `/api/v1/sessions/${ID}/scene/move`;
    const here = { together: true, learner: place, partner: place };
    const calls = setup(offered, TURNS, {
      [`POST ${path}`]: () => ({
        status: 200,
        body: scene({ restaurant: null, move_offer: null, setting: go ? here : null }),
      }),
    });
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    const banner = await screen.findByRole("region", { name: "Go somewhere?" });
    expect(banner).toHaveTextContent("A park");
    await user.click(within(banner).getByRole("button", { name }));
    await waitFor(() => expect(banner).not.toBeInTheDocument());
    expect(calls.find((c) => c.method === "POST")).toMatchObject({
      path,
      body: { after_turn_id: "a1", go },
    });
    if (go) expect(screen.getByRole("region", { name: "Setting" })).toHaveTextContent("公園");
  });

  it("goes away quietly if the conversation has moved on", async () => {
    setup(offered, TURNS, {
      [`POST /api/v1/sessions/${ID}/scene/move`]: () => ({
        status: 409,
        body: { error: { code: "no_such_offer", message: "gone" } },
      }),
    });
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    await user.click(await screen.findByRole("button", { name: "Go there" }));
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "Go somewhere?" })).not.toBeInTheDocument(),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("wrap-up offer", () => {
  const wrapped = scene({ wrap_up: { reason: "goodbye", after_turn_id: "a1" } });

  it("offers to end the session without the usual confirmation", async () => {
    const calls = setup(wrapped);
    const confirm = vi.spyOn(window, "confirm");
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    const banner = await screen.findByRole("region", { name: "Conversation finished" });
    expect(banner).toHaveTextContent("Your partner wrapped up the conversation");
    await user.click(within(banner).getByRole("button", { name: "End session" }));
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/end"))).toBe(true),
    );
    expect(confirm).not.toHaveBeenCalled();
    confirm.mockRestore();
  });

  it("goes away when the learner keeps talking", async () => {
    const calls = setup(wrapped);
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    const banner = await screen.findByRole("region", { name: "Conversation finished" });
    await user.click(within(banner).getByRole("button", { name: "Keep talking" }));
    expect(screen.queryByRole("region", { name: "Conversation finished" })).not.toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("is not offered once the conversation has moved on", async () => {
    setup(wrapped, [...TURNS, turn({ id: "l2", sequence_no: 3, status: "completed" })]);
    render(<SessionWorkspace sessionId={ID} />);
    await screen.findByRole("table", { name: "Menu" });
    expect(screen.queryByRole("region", { name: "Conversation finished" })).not.toBeInTheDocument();
  });
});

describe("slash commands (ADR 029)", () => {
  async function typed(more: Parameters<typeof mockApi>[0] = {}, body: unknown = scene()) {
    const calls = setup(body, TURNS, more);
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    await user.click(await screen.findByRole("button", { name: "Type instead" }));
    const box = screen.getByRole("textbox", { name: /Typed reply/ });
    return { calls, user, box };
  }

  it("lists the commands while typing a slash and completes one with Tab", async () => {
    const { user, box } = await typed();
    await user.type(box, "/s");
    const menu = screen.getByRole("list", { name: "Commands" });
    expect(
      within(menu)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual([
      "/suggest Three things you could say now",
      "/say <English> How to say something in Japanese",
      "/scene <what happens> Change the scene",
    ]);
    await user.keyboard("{Tab}");
    expect(box).toHaveValue("/suggest ");
    await user.clear(box);
    await user.type(box, "/help{Enter}");
    expect(screen.getByRole("region", { name: "Command result" })).toHaveTextContent("/replay");
  });

  it("suggests replies that can be used, without sending anything", async () => {
    const items = [
      { ja: "雨です。", en: "It's raining.", ruby: [{ text: "雨です。", reading: null }] },
    ];
    const { calls, user, box } = await typed({
      [`POST /api/v1/sessions/${ID}/suggestions`]: () => ({
        status: 200,
        body: { items, model_id: "fake", prompt_version: null },
      }),
    });
    await user.type(box, "/say It is raining{Enter}");
    const result = await screen.findByRole("region", { name: "Command result" });
    expect(result).toHaveTextContent("Ways to say “It is raining”");
    expect(calls.find((c) => c.path.endsWith("/suggestions"))?.body).toEqual({
      want_to_say: "It is raining",
    });
    await user.click(within(result).getByRole("button", { name: "Use" }));
    expect(box).toHaveValue("雨です。");
    expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/turns"))).toBe(false);
  });

  it("changes the scene and shows the new line", async () => {
    const line = {
      kind: "direction",
      text: "雪です。",
      ruby: [{ text: "雪です。", reading: null }],
      after_turn_id: "a1",
      en: "It snows.",
    };
    const { calls, user, box } = await typed({
      [`POST /api/v1/sessions/${ID}/scene/direct`]: () => ({
        status: 200,
        body: scene({ narrations: [line] }),
      }),
    });
    await user.type(box, "/scene it snows{Enter}");
    const list = await screen.findByRole("list", { name: "Conversation turns" });
    expect(await within(list).findByText("雪です。")).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/scene/direct"))?.body).toEqual({ wish: "it snows" });
    expect(box).toHaveValue("");
  });

  it("does something and shows how it turned out", async () => {
    const line = {
      kind: "direction",
      text: "コインを投げると、表が出ました。",
      ruby: [{ text: "コインを投げると、表が出ました。", reading: null }],
      after_turn_id: "a1",
      en: "You toss a coin: heads.",
    };
    const { calls, user, box } = await typed({
      [`POST /api/v1/sessions/${ID}/scene/act`]: () => ({
        status: 200,
        body: { scene: scene({ narrations: [line] }), reaction_turn_id: null },
      }),
    });
    await user.type(box, "/do I flip a coin{Enter}");
    const list = await screen.findByRole("list", { name: "Conversation turns" });
    expect(await within(list).findByText("コインを投げると、表が出ました。")).toBeInTheDocument();
    expect(calls.find((c) => c.path.endsWith("/scene/act"))?.body).toEqual({
      action: "I flip a coin",
    });
    expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/turns"))).toBe(false);
  });

  it("plays the partner's own reaction when they choose to speak after /do", async () => {
    const own = reply({
      id: "r1",
      sequence_no: 3,
      in_reply_to_turn_id: null,
      answered_text: null,
      text: "あ、裏だね！",
    });
    const { user, box } = await typed({
      [`POST /api/v1/sessions/${ID}/scene/act`]: () => ({
        status: 200,
        body: { scene: scene(), reaction_turn_id: "r1" },
      }),
      [`GET /api/v1/turns/r1/events`]: () => ({
        status: 200,
        body: { turn: own, reply: own, chunks: [], done: true, poll_after_ms: null },
      }),
    });
    await user.type(box, "/do I flip a coin{Enter}");
    const list = await screen.findByRole("list", { name: "Conversation turns" });
    expect(await within(list).findByText("あ、裏だね！")).toBeInTheDocument();
  });

  it("shows the other partner's answer as a line of their own (ADR 049)", async () => {
    const own = reply({ id: "r1", sequence_no: 3, in_reply_to_turn_id: null, text: "うまい！" });
    const theirs = reply({
      id: "r2",
      sequence_no: 4,
      in_reply_to_turn_id: null,
      text: "でしょ？",
      by_second: true,
    });
    const both = scene({
      partner: { relationship: "friend", name: "健太", reading: null, about: "Office worker" },
      companion: { relationship: "friend", name: "花子", reading: null, about: "My sister." },
    });
    const { calls, user, box } = await typed(
      {
        [`POST /api/v1/sessions/${ID}/scene/act`]: () => ({
          status: 200,
          body: { scene: both, reaction_turn_id: "r1" },
        }),
        [`GET /api/v1/turns/r1/events`]: () => ({
          status: 200,
          body: { turn: own, reply: own, chunks: [], done: true, poll_after_ms: null },
        }),
        [`GET /api/v1/turns/r1/next`]: () => ({
          status: 200,
          body: { state: "turn", turn_id: "r2", poll_after_ms: null },
        }),
        [`GET /api/v1/turns/r2/events`]: () => ({
          status: 200,
          body: { turn: theirs, reply: theirs, chunks: [], done: true, poll_after_ms: null },
        }),
        [`GET /api/v1/turns/r2/next`]: () => ({
          status: 200,
          body: { state: "none", turn_id: null, poll_after_ms: null },
        }),
      },
      both,
    );
    await user.type(box, "/do I taste the soup{Enter}");
    const list = await screen.findByRole("list", { name: "Conversation turns" });
    const answer = (await within(list).findByText("でしょ？")).closest("li")!;
    expect(answer).toHaveClass("turn-second");
    expect(within(answer).getByText("花子")).toBeInTheDocument();
    const first = within(list).getByText("うまい！").closest("li")!;
    expect(within(first).getByText("健太")).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/turns/r2/next"))).toBe(true));
  });

  it("nudges the partner: shows what they did and plays what they say with it", async () => {
    const line = {
      kind: "character",
      text: "美咲がお茶を入れます。",
      ruby: [{ text: "美咲がお茶を入れます。", reading: null }],
      after_turn_id: "a1",
      en: "Pours some tea.",
    };
    const own = reply({
      id: "r2",
      sequence_no: 3,
      in_reply_to_turn_id: null,
      answered_text: null,
      text: "熱いから気をつけてね。",
    });
    const shown = scene({ narrations: [] }) as { narrations: unknown[] };
    const { calls, user, box } = await typed(
      {
        [`POST /api/v1/sessions/${ID}/scene/poke`]: () => {
          shown.narrations.push(line); // later reloads include it, as the server's would
          return { status: 200, body: { scene: shown, reaction_turn_id: "r2" } };
        },
        [`GET /api/v1/turns/r2/events`]: () => ({
          status: 200,
          body: { turn: own, reply: own, chunks: [], done: true, poll_after_ms: null },
        }),
      },
      shown,
    );
    expect(screen.queryByText("美咲がお茶を入れます。")).toBeNull();
    await user.type(box, "/poke{Enter}");
    const list = await screen.findByRole("list", { name: "Conversation turns" });
    expect(await within(list).findByText("美咲がお茶を入れます。")).toBeInTheDocument();
    expect(await within(list).findByText("熱いから気をつけてね。")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/turns"))).toBe(false);
    expect(box).toHaveValue("");
  });

  it("explains an unknown command or a refusal", async () => {
    const { user, box } = await typed({
      [`POST /api/v1/sessions/${ID}/scene/direct`]: () => ({
        status: 409,
        body: { error: { code: "cannot_direct", message: "Dragons do not fit here." } },
      }),
    });
    await user.type(box, "/fly{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown command /fly");
    await user.clear(box);
    await user.type(box, "/scene a dragon lands{Enter}");
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("Dragons do not fit here."),
    );
  });
  it("runs the same commands from the Actions menu", async () => {
    const items = [
      { ja: "雨です。", en: "It's raining.", ruby: [{ text: "雨です。", reading: null }] },
    ];
    const calls = setup(scene(), TURNS, {
      [`POST /api/v1/sessions/${ID}/suggestions`]: () => ({
        status: 200,
        body: { items, model_id: "fake", prompt_version: null },
      }),
    });
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    await user.click(await screen.findByText("Actions"));
    await user.click(screen.getByRole("button", { name: /How do I say/ }));
    await user.type(screen.getByLabelText("How do I say"), "It is raining");
    await user.click(screen.getByRole("button", { name: "Go" }));
    const result = await screen.findByRole("region", { name: "Command result" });
    expect(calls.find((c) => c.path.endsWith("/suggestions"))?.body).toEqual({
      want_to_say: "It is raining",
    });
    await user.click(within(result).getByRole("button", { name: "Use" }));
    expect(screen.getByRole("textbox", { name: /Typed reply/ })).toHaveValue("雨です。");
  });
});

describe("the partner's feeling (ADR 030)", () => {
  it("shows on the robot and in its label", async () => {
    setup(scene({ feeling: { feeling: "surprised", after_turn_id: "a1" } }));
    render(<SessionWorkspace sessionId={ID} />);
    const robot = await screen.findByRole("img", { name: "AI partner: waiting, looks surprised" });
    expect(robot.closest(".robot")).toHaveAttribute("data-feeling", "surprised");
    expect(robot.closest(".robot")).toHaveClass("robot-calm");
  });
});

describe("the scene folds away on narrow screens", () => {
  it("has a Scene button that opens and closes the details", async () => {
    const place = { ja: "公園", en: "A park", ruby: [{ text: "公園", reading: "こうえん" }] };
    setup(scene({ setting: { together: true, learner: place, partner: place } }));
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={ID} />);
    const button = await screen.findByRole("button", { name: "Scene" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    const details = document.getElementById(button.getAttribute("aria-controls")!);
    expect(details).toContainElement(screen.getByRole("region", { name: "Setting" }));
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(button.closest(".stage")).toHaveClass("stage-open");
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "false");
  });
});

describe("deleting a narrated line (ADR 045)", () => {
  const ruby = (text: string) => [{ text, reading: null }];
  const did = {
    kind: "character",
    text: "遥はコーヒーを飲みます。",
    ruby: ruby("遥はコーヒーを飲みます。"),
    after_turn_id: "a1",
    en: null,
  };
  const moved = {
    kind: "move",
    text: "二人は外に出ます。",
    ruby: ruby("二人は外に出ます。"),
    after_turn_id: "a1",
    en: null,
  };

  it("asks once, then removes only that line", async () => {
    const calls = setup(scene({ narrations: [did, moved] }), TURNS, {
      [`DELETE /api/v1/sessions/${ID}/scene/narrations`]: () => ({
        status: 200,
        body: scene({ narrations: [moved] }),
      }),
    });
    render(<SessionWorkspace sessionId={ID} />);
    await screen.findByText("遥はコーヒーを飲みます。");
    const buttons = screen.getAllByRole("button", { name: "Delete this line" });
    expect(buttons).toHaveLength(2); // the partner's action and the move
    const user = userEvent.setup();
    await user.click(buttons[0]!);
    expect(screen.getByRole("button", { name: "Keep it" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(screen.queryByText("遥はコーヒーを飲みます。")).not.toBeInTheDocument(),
    );
    const list = screen.getByRole("list", { name: "Conversation turns" });
    expect(within(list).getByText("二人は外に出ます。")).toBeInTheDocument();
    const deleted = calls.find((c) => c.method === "DELETE")!;
    expect(Object.fromEntries(deleted.query)).toEqual({
      after_turn_id: "a1",
      kind: "character",
      text: "遥はコーヒーを飲みます。",
    });
  });
});

describe("a second partner (ADR 048)", () => {
  it("is shown under the first, by name", async () => {
    setup(
      scene({
        partner: {
          relationship: "friend",
          name: "健太",
          reading: "けんた",
          about: "Office worker",
        },
        companion: {
          relationship: "friend",
          name: "花子",
          reading: null,
          about: "My older sister.",
        },
      }),
    );
    const { container } = render(<SessionWorkspace sessionId={ID} />);
    const user = userEvent.setup();
    const pick = await screen.findByRole("group", { name: "Show partner" });
    const first = within(pick).getByRole("button", { name: "健太" });
    const second = within(pick).getByRole("button", { name: "花子" });
    expect(first).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { name: /Your partner:\s*健太/ })).toBeInTheDocument();
    expect(screen.getByText("Office worker")).toBeInTheDocument();
    expect(screen.queryByText("My older sister.")).toBeNull();
    expect((await axe.run(container)).violations).toEqual([]);

    await user.click(second);
    expect(second).toHaveAttribute("aria-pressed", "true");
    expect(
      screen.getByRole("heading", { name: /Your second partner:\s*花子/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("My older sister.")).toBeInTheDocument();
    expect(screen.queryByText("Office worker")).toBeNull();
    await user.click(first);
    expect(screen.getByText("Office worker")).toBeInTheDocument();
  });

  it("shows no switch with one partner", async () => {
    setup(scene({ companion: null }));
    render(<SessionWorkspace sessionId={ID} />);
    await screen.findByRole("heading", { level: 2, name: /partner/i });
    expect(screen.queryByRole("group", { name: "Show partner" })).toBeNull();
  });
});
