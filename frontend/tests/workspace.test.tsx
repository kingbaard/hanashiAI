import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { SessionWorkspace } from "@/features/sessions/SessionWorkspace";
import { duration, learnerReplies, overview } from "@/features/workspace/aggregate";
import type { Turn, TurnAnalysis } from "@/lib/api/client";
import { SCENARIOS, mockApi, reply, session, turn } from "./apiMock";

const SID = session().id;
const T1 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const T2 = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const TEXT1 = "昨日、友達に映画を見ました。";
const TEXT2 = "マンションに住んでいます。";

const TURNS = [
  turn({ id: T1, sequence_no: 1, status: "completed", text: TEXT1 }),
  reply({ id: "a1a1a1a1-a1a1-4a1a-8a1a-a1a1a1a1a1a1", in_reply_to_turn_id: T1, audio: null }),
  turn({
    id: T2,
    sequence_no: 3,
    status: "completed",
    text: TEXT2,
    created_at: "2026-12-02T10:12:00Z",
  }),
  reply({
    id: "a2a2a2a2-a2a2-4a2a-8a2a-a2a2a2a2a2a2",
    sequence_no: 4,
    in_reply_to_turn_id: T2,
    audio: null,
  }),
] as Turn[];

const OK = { status: "ok", rationale: "fine" };

function item(o: Record<string, unknown>) {
  return {
    id: crypto.randomUUID(),
    key: "k",
    category: "grammar",
    disposition: "correction",
    verification_state: "accepted",
    start_cp: 0,
    end_cp: 1,
    original_text: "",
    suggestion: null,
    explanation: "why",
    lexical_kind: null,
    usage_status: null,
    dictionary_refs: [],
    partner_question: null,
    verification_note: null,
    ...o,
  };
}

const NI = item({
  id: "11111111-0000-4000-8000-000000000001",
  start_cp: 5,
  end_cp: 6,
  original_text: "に",
  suggestion: "と",
  explanation: "Use と for doing something together with someone.",
});
const MANSHON = item({
  id: "11111111-0000-4000-8000-000000000002",
  category: "loanword_usage",
  disposition: "correct",
  start_cp: 0,
  end_cp: 5,
  original_text: "マンション",
  explanation: "Normal Japanese for an apartment building.",
  lexical_kind: "established_loanword",
  usage_status: "appropriate",
});

function analysis(turnId: string, text: string, items: unknown[], o: Record<string, unknown> = {}) {
  return {
    turn_id: turnId,
    revision_no: 1,
    state: "completed",
    text,
    assessments: {
      grammar:
        items.length && turnId === T1 ? { status: "issues_found", rationale: "particle" } : OK,
      naturalness: OK,
      register: OK,
      loanword_usage: OK,
      responsiveness: OK,
    },
    items,
    withheld: [],
    provenance: {
      provider: "fake",
      model_id: "fake-analysis-v1",
      prompt_version: "fake-prompt-0",
      schema_version: "reply-analysis-1",
      dictionary_version: "fixture-1",
      is_fixture: true,
      analyzed_at: "2026-12-02T10:01:00Z",
    },
    error_code: null,
    ...o,
  };
}

const occ = (turnId: string, start: number, end: number, surface: string, revision_no = 1) => ({
  turn_id: turnId,
  revision_no,
  start_cp: start,
  end_cp: end,
  surface,
});

const sense = (glosses: string[]) => ({
  entry_id: "fixture:x",
  writing: null,
  reading: "x",
  senses: [{ sense_index: 1, glosses, part_of_speech: [], usage_tags: [] }],
  match_type: "lemma",
});

const VOCABULARY = {
  session_id: SID,
  tokenizer: "sudachipy",
  items: [
    {
      lemma: "映画",
      reading: "えいが",
      pos: ["名詞"],
      occurrences: [occ(T1, 6, 8, "映画")],
      entry: sense(["movie", "film"]),
      other_candidates: 0,
    },
    {
      lemma: "マンション",
      reading: "まんしょん",
      pos: ["名詞"],
      occurrences: [occ(T2, 0, 5, "マンション")],
      entry: sense(["apartment building"]),
      other_candidates: 0,
    },
  ],
  provenance: {
    name: "fixture",
    dataset_version: "fixture-1",
    license_name: "x",
    license_url: "https://example.org",
    attribution: "x",
    is_fixture: true,
  },
};

const GRAMMAR = {
  session_id: SID,
  tokenizer: "sudachipy",
  detector: "grammar-patterns-1",
  patterns: [
    {
      id: "masu-past",
      label: "Polite past",
      label_ja: "～ました",
      explanation: "Polite past tense.",
      occurrences: [occ(T1, 9, 13, "見ました")],
    },
    {
      id: "te-iru",
      label: "Ongoing action or state",
      label_ja: "～ている",
      explanation: "て form + いる.",
      occurrences: [occ(T2, 6, 10, "住んでい")],
    },
  ],
};

function routes(
  o: {
    analyses?: unknown[];
    turns?: Turn[];
    vocabulary?: unknown;
    ended?: boolean;
    summary?: () => { status: number; body?: unknown };
  } = {},
) {
  const analyses = o.analyses ?? [analysis(T1, TEXT1, [NI]), analysis(T2, TEXT2, [MANSHON])];
  const ok = (body: unknown) => () => ({ status: 200, body });
  return {
    "GET /api/v1/scenarios": ok(SCENARIOS),
    [`GET /api/v1/sessions/${SID}`]: ok(
      session({
        turn_count: 4,
        ...(o.ended ? { status: "ended", ended_at: "2026-12-02T10:20:00Z" } : {}),
      }),
    ),
    [`GET /api/v1/sessions/${SID}/summary`]: o.summary ?? ok(summary()),
    [`GET /api/v1/sessions/${SID}/turns`]: ok({ items: o.turns ?? TURNS }),
    [`GET /api/v1/sessions/${SID}/analyses`]: ok({ session_id: SID, replies: analyses }),
    [`GET /api/v1/turns/${T1}/analysis`]: ok(analyses[0]),
    [`GET /api/v1/turns/${T2}/analysis`]: ok(analyses[1]),
    [`GET /api/v1/sessions/${SID}/vocabulary`]: ok(o.vocabulary ?? VOCABULARY),
    [`GET /api/v1/sessions/${SID}/grammar`]: ok(GRAMMAR),
  };
}

function summary(o: Record<string, unknown> = {}) {
  const none = { corrections: [], suggestions: [], uncertain: [] };
  return {
    session_id: SID,
    state: "completed",
    recap: "You told your partner about a film you saw with a friend.",
    topics: ["a film with a friend", "where you live"],
    strengths: [{ text: "Described where you live clearly.", turn_ids: [T2] }],
    counts: [
      {
        category: "grammar",
        ...none,
        corrections: [{ turn_id: T1, revision_no: 1, item_id: NI.id }],
      },
      { category: "naturalness", ...none },
      { category: "register", ...none },
      { category: "loanword_usage", ...none },
      { category: "responsiveness", ...none },
    ],
    practice: ["grammar"],
    replies: 2,
    unanalyzed_turn_ids: [],
    provenance: {
      provider: "openai_compatible",
      model_id: "test-model",
      prompt_version: "session-summary-prompt-1",
      schema_version: "session-summary-1",
      is_fixture: false,
      generated_at: "2026-12-02T10:21:00Z",
    },
    error_code: null,
    ...o,
  };
}

const EMPTY_SUMMARY = {
  recap: null,
  topics: [],
  strengths: [],
  counts: [],
  practice: [],
  replies: 0,
  provenance: null,
};

async function workspace(
  o: Parameters<typeof routes>[0] = {},
  extra: Parameters<typeof mockApi>[0] = {},
) {
  const calls = mockApi({ ...routes(o), ...extra });
  const user = userEvent.setup();
  const view = render(<SessionWorkspace sessionId={SID} />);
  // While talking, the analysis is opened on request; an ended session shows it at once.
  if (!o.ended) await user.click(await screen.findByRole("button", { name: "Feedback" }));
  const panel = await screen.findByRole("region", { name: "Analysis" });
  if (o.ended) await user.click(tab("Reply Analysis"));
  await within(panel).findByRole("heading", { name: /Reply 2 of 2/ });
  return { user, panel, calls, ...view };
}

const tab = (name: string) => screen.getByRole("tab", { name });

describe("Analysis workspace (M7)", () => {
  it("shows the conversation and the analysis side by side, following the latest reply", async () => {
    const { panel } = await workspace();
    expect(screen.getByRole("region", { name: "Conversation" })).toBeInTheDocument();
    expect(tab("Reply Analysis")).toHaveAttribute("aria-selected", "true");
    expect(within(panel).getByRole("combobox", { name: "Reply" })).toHaveValue(T2);
    expect(await within(panel).findByText("Feedback: no problems found")).toBeInTheDocument();
    // In the conversation, the shown reply is marked and every reply links to its feedback.
    const turns = screen.getByRole("list", { name: "Conversation turns" });
    const current = within(turns)
      .getAllByRole("listitem")
      .find((li) => li.getAttribute("aria-current"));
    expect(current).toHaveTextContent(TEXT2);
    expect(
      await within(turns).findByRole("button", { name: "Feedback: 1 correction" }),
    ).toBeInTheDocument();
  });

  it("keeps the analysis out of the way while talking, until it is asked for", async () => {
    mockApi(routes());
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={SID} />);
    const turns = await screen.findByRole("list", { name: "Conversation turns" });
    const analysisRegion = () => screen.queryByRole("region", { name: "Analysis" });
    expect(analysisRegion()).not.toBeInTheDocument();
    expect(turns.querySelector("[aria-current]")).toBeNull();

    // A reply's feedback opens the panel at that reply; Esc closes it and returns the focus.
    await user.click(await within(turns).findByRole("button", { name: "Feedback: 1 correction" }));
    expect(within(analysisRegion()!).getByRole("heading", { name: /Reply 1 of 2/ })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(analysisRegion()).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Feedback" })).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Feedback" }));
    await user.click(screen.getByRole("button", { name: "Close analysis" }));
    expect(analysisRegion()).not.toBeInTheDocument();
  });

  it("opens an ended session as a review, starting with the conversation as a whole", async () => {
    mockApi(routes({ ended: true }));
    render(<SessionWorkspace sessionId={SID} />);
    expect(await screen.findByRole("region", { name: "Analysis" })).toBeInTheDocument();
    expect(tab("Conversation Analysis")).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByRole("button", { name: "Close analysis" })).not.toBeInTheDocument();
  });

  it("a weakness in Conversation Analysis opens exactly its reply with the finding selected", async () => {
    const { user, panel } = await workspace();
    await user.click(tab("Conversation Analysis"));
    const practice = await within(panel).findByRole("heading", { name: "Practice next" });
    expect(practice.nextElementSibling).toHaveTextContent("Grammar: 1 correction");
    await user.click(within(panel).getByRole("button", { name: "Reply 1: に → と" }));

    expect(tab("Reply Analysis")).toHaveAttribute("aria-selected", "true");
    expect(within(panel).getByRole("heading", { name: /Reply 1 of 2/ })).toBeInTheDocument();
    expect(within(panel).getByRole("combobox", { name: "Reply" })).toHaveValue(T1);
    const finding = await within(panel).findByRole("button", {
      name: /^Point 1: Correction, Grammar$/,
    });
    expect(finding).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(finding).toHaveFocus());
    // The matching span in the transcript is marked as selected, with its numbered marker.
    const marker = within(panel).getByRole("button", {
      name: "Point 1 in the transcript: Correction, Grammar",
    });
    expect(marker).toHaveAttribute("aria-pressed", "true");
    expect(panel.querySelector("mark.hl-selected")!.textContent).toBe("に");
    // And the conversation on the left marks that reply.
    const turns = screen.getByRole("list", { name: "Conversation turns" });
    const current = within(turns)
      .getAllByRole("listitem")
      .find((li) => li.getAttribute("aria-current"));
    expect(current).toHaveTextContent(TEXT1);
  });

  it("selecting in the transcript selects the finding and the reverse", async () => {
    const { user, panel } = await workspace();
    await user.click(within(panel).getByRole("button", { name: "Previous reply" }));
    const marker = await within(panel).findByRole("button", {
      name: "Point 1 in the transcript: Correction, Grammar",
    });
    expect(marker).toHaveAttribute("aria-pressed", "false");
    await user.click(marker);
    const finding = within(panel).getByRole("button", { name: /^Point 1: Correction, Grammar$/ });
    expect(finding).toHaveAttribute("aria-pressed", "true");
    expect(finding).toHaveFocus();
    await user.click(finding); // toggles off
    expect(marker).toHaveAttribute("aria-pressed", "false");
    expect(panel.querySelector("mark.hl-selected")).toBeNull();
  });

  it("switching scope updates vocabulary and grammar without mixing replies", async () => {
    const { user, panel } = await workspace();
    await user.click(tab("Vocabulary"));
    const table = await within(panel).findByRole("table", { name: "Words you used" });
    expect(within(table).getByRole("rowheader", { name: /^映画/ })).toBeInTheDocument();
    expect(within(table).getByRole("rowheader", { name: /^マンション/ })).toBeInTheDocument();

    await user.click(within(panel).getByRole("radio", { name: "Reply 2 only" }));
    expect(within(table).queryByRole("rowheader", { name: /^映画/ })).not.toBeInTheDocument();
    expect(within(table).getByRole("rowheader", { name: /^マンション/ })).toBeInTheDocument();

    await user.selectOptions(within(panel).getByRole("combobox", { name: "Reply" }), T1);
    expect(within(panel).getByRole("radio", { name: "Reply 1 only" })).toBeChecked();
    const words = within(panel).getByRole("table", { name: "Words you used" });
    expect(within(words).getByRole("rowheader", { name: /^映画/ })).toBeInTheDocument();
    expect(within(words).queryByRole("rowheader", { name: /^マンション/ })).not.toBeInTheDocument();

    // The scope is shared with Grammar: only reply 1's constructions and points.
    await user.click(tab("Grammar"));
    expect(
      await within(panel).findByRole("button", { name: "Reply 1: 見ました" }),
    ).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /住んでい/ })).not.toBeInTheDocument();
    expect(within(panel).getByRole("button", { name: "Reply 1: に → と" })).toBeInTheDocument();
    expect(within(panel).getByText("(no grammar point found)")).toBeInTheDocument();

    await user.click(within(panel).getByRole("radio", { name: "Whole session" }));
    expect(within(panel).getByRole("button", { name: "Reply 2: 住んでい" })).toBeInTheDocument();
  });

  it("a word links to its reply with the word marked there", async () => {
    const { user, panel } = await workspace();
    await user.click(tab("Vocabulary"));
    await user.click(await within(panel).findByRole("button", { name: "Reply 1: 映画" }));
    expect(tab("Reply Analysis")).toHaveAttribute("aria-selected", "true");
    expect(within(panel).getByRole("heading", { name: /Reply 1 of 2/ })).toHaveFocus();
    expect(panel.querySelector("mark.hl-linked")!.textContent).toBe("映画");
  });

  it("never counts or links feedback and words of an older revision", async () => {
    const edited = TURNS.map((t) =>
      t.id === T1 ? { ...t, revision_no: 2, text: "昨日、友達と映画を見ました。" } : t,
    );
    const { user, panel } = await workspace({
      turns: edited,
      // The session still has the revision-1 analysis and word positions.
      analyses: [analysis(T1, TEXT1, [NI]), analysis(T2, TEXT2, [MANSHON])],
    });
    await user.click(tab("Conversation Analysis"));
    expect(await within(panel).findByText(/1 still being checked/)).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: /に → と/ })).not.toBeInTheDocument();
    await user.click(tab("Vocabulary"));
    const table = await within(panel).findByRole("table", { name: "Words you used" });
    expect(within(table).queryByRole("rowheader", { name: /^映画/ })).not.toBeInTheDocument();
  });

  it("with word annotations, the mark covers the word and the word still opens the dictionary", async () => {
    const word = (start: number, end: number, surface: string, lookup = true) => ({
      start_cp: start,
      end_cp: end,
      surface,
      lemma: surface,
      reading: "",
      pos: ["名詞"],
      lookup,
      ruby: [{ text: surface, reading: null }],
      components: [],
    });
    const calls = mockApi({
      ...routes(),
      [`GET /api/v1/turns/${T1}/tokens`]: () => ({
        status: 200,
        body: {
          turn_id: T1,
          revision_no: 1,
          current: true,
          text: TEXT1,
          tokenizer: "sudachipy",
          words: [
            word(0, 2, "昨日"),
            word(2, 3, "、", false),
            word(3, 5, "友達"),
            word(5, 6, "に"),
            word(6, 8, "映画"),
            word(8, 9, "を"),
            word(9, 13, "見ました"),
            word(13, 14, "。", false),
          ],
        },
      }),
    });
    const user = userEvent.setup();
    render(<SessionWorkspace sessionId={SID} />);
    await user.click(await screen.findByRole("button", { name: "Feedback" }));
    const panel = await screen.findByRole("region", { name: "Analysis" });
    await user.click(await within(panel).findByRole("button", { name: "Previous reply" }));
    const ni = await within(panel).findByRole("button", { name: "に" });
    expect(ni.querySelector("mark.hl-correction")).not.toBeNull();
    expect(within(panel).getByRole("button", { name: "映画" }).querySelector("mark")).toBeNull();
    // The marker follows the marked word.
    expect(ni.nextElementSibling).toHaveAccessibleName(
      "Point 1 in the transcript: Correction, Grammar",
    );
    expect(calls.some((c) => c.path.endsWith(`${T1}/tokens`))).toBe(true);
  });

  it("tabs follow the keyboard pattern: arrows, Home and End move and select", async () => {
    const { user } = await workspace();
    tab("Reply Analysis").focus();
    await user.keyboard("{ArrowRight}");
    expect(tab("Vocabulary")).toHaveFocus();
    expect(tab("Vocabulary")).toHaveAttribute("aria-selected", "true");
    expect(tab("Vocabulary")).toHaveAttribute("tabindex", "0");
    expect(tab("Reply Analysis")).toHaveAttribute("tabindex", "-1");
    await user.keyboard("{End}");
    expect(tab("Grammar")).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(tab("Conversation Analysis")).toHaveFocus();
    await user.keyboard("{ArrowLeft}{Home}");
    expect(tab("Conversation Analysis")).toHaveAttribute("aria-selected", "true");
  });

  it("opens the dictionary in its own panel and keeps a search", async () => {
    const { user } = await workspace(
      {},
      {
        "GET /api/v1/dictionary/search": () => ({
          status: 200,
          body: {
            query: "猫",
            language: "ja",
            candidates: [],
            provenance: { source: "JMdict", version: "test", license: "CC BY-SA 4.0" },
          },
        }),
      },
    );
    const button = screen.getByRole("button", { name: "Dictionary" });
    await user.click(button);
    expect(screen.queryByRole("region", { name: "Analysis" })).not.toBeInTheDocument();
    const dictionary = screen.getByRole("region", { name: "Dictionary" });
    expect(within(dictionary).queryByRole("tab")).not.toBeInTheDocument();
    expect(button).toHaveAttribute("aria-pressed", "true");
    await user.type(within(dictionary).getByRole("searchbox"), "猫{Enter}");
    await user.click(screen.getByRole("button", { name: "Feedback" }));
    expect(screen.getByRole("region", { name: "Analysis" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Dictionary" })).not.toBeInTheDocument();
    await user.click(button);
    expect(screen.getByRole("searchbox")).toHaveValue("猫");
    await user.click(screen.getByRole("searchbox"));
    await user.keyboard("{Escape}");
    expect(button).toHaveFocus();
    expect(screen.queryByRole("region", { name: "Dictionary" })).not.toBeInTheDocument();
  });

  it("previous/next move through the replies in order", async () => {
    const { user, panel } = await workspace();
    const next = within(panel).getByRole("button", { name: "Next reply" });
    const prev = within(panel).getByRole("button", { name: "Previous reply" });
    expect(next).toBeDisabled();
    await user.click(prev);
    expect(within(panel).getByRole("heading", { name: /Reply 1 of 2/ })).toBeInTheDocument();
    expect(prev).toBeDisabled();
    await user.click(next);
    const heading = within(panel).getByRole("heading", { name: /Reply 2 of 2/ });
    // Moving between replies (and loading the page) keeps focus where it is.
    expect(heading).not.toHaveFocus();
    expect(next).toHaveFocus();
  });

  it("has no automatically detectable accessibility problems in any tab", async () => {
    const { user, container } = await workspace();
    for (const name of ["Reply Analysis", "Conversation Analysis", "Vocabulary", "Grammar"]) {
      await user.click(tab(name));
      await screen.findAllByRole("tabpanel");
      await waitFor(() => expect(screen.queryByText(/Loading/)).not.toBeInTheDocument());
      const result = await axe.run(container, {
        rules: { "color-contrast": { enabled: false } }, // jsdom has no layout or colours
      });
      expect(result.violations.map((v) => `${name}: ${v.id} ${v.nodes[0]?.html}`)).toEqual([]);
    }
  });
});

describe("overview counts", () => {
  const turns = TURNS.filter((t) => t.speaker === "learner");
  const replies = learnerReplies(TURNS);

  it("counts only verified findings of current analyses and keeps their sources", () => {
    const map = new Map<string, TurnAnalysis>([
      [T1, analysis(T1, TEXT1, [NI]) as TurnAnalysis],
      [T2, analysis(T2, TEXT2, [MANSHON]) as TurnAnalysis],
    ]);
    const o = overview(replies, map);
    expect([o.replies, o.analyzed, o.waiting]).toEqual([2, 2, 0]);
    const grammar = o.categories.find((c) => c.category === "grammar")!;
    expect(grammar.corrections.map((f) => [f.reply.turn.id, f.item.id])).toEqual([[T1, NI.id]]);
    expect(o.practice.map((c) => c.category)).toEqual(["grammar"]);
    // マンション is accepted as correct: the loanword category has nothing to point out.
    expect(o.clear).toEqual(["naturalness", "register", "loanword_usage", "responsiveness"]);
    expect(turns).toHaveLength(2);
  });

  it("ignores failed and outdated analyses and caps practice areas at three", () => {
    const many = ["grammar", "naturalness", "register", "loanword_usage"].map((category) =>
      item({ category, disposition: "suggestion" }),
    );
    const map = new Map<string, TurnAnalysis>([
      [T1, analysis(T1, TEXT1, many) as TurnAnalysis],
      [T2, analysis(T2, "別の文", [NI]) as TurnAnalysis],
    ]);
    const o = overview(replies, map);
    expect([o.analyzed, o.waiting]).toEqual([1, 1]);
    expect(o.practice).toHaveLength(3);
    const failed = new Map<string, TurnAnalysis>([
      [T1, analysis(T1, TEXT1, [], { state: "failed", assessments: null }) as TurnAnalysis],
    ]);
    expect(overview(replies, failed)).toMatchObject({ analyzed: 0, failed: 1, waiting: 1 });
  });

  it("formats durations", () => {
    expect(duration("2026-12-02T10:00:00Z", "2026-12-02T10:00:20Z")).toBe("under a minute");
    expect(duration("2026-12-02T10:00:00Z", "2026-12-02T10:12:00Z")).toBe("12 min");
    expect(duration("2026-12-02T10:00:00Z", "2026-12-02T11:05:00Z")).toBe("1 h 5 min");
  });
});

describe("Conversation summary, export and deletion (M8)", () => {
  async function conversationTab(
    o: Parameters<typeof routes>[0] = {},
    extra: Parameters<typeof mockApi>[0] = {},
  ) {
    const w = await workspace(o, extra);
    await w.user.click(tab("Conversation Analysis"));
    const section = await within(w.panel).findByRole("region", { name: "Conversation summary" });
    return { ...w, section };
  }

  it("makes no summary before the session ends", async () => {
    const { section, calls } = await conversationTab();
    expect(section).toHaveTextContent("A written summary is made when you end the session.");
    expect(calls.some((c) => c.path.endsWith("/summary"))).toBe(false);
  });

  it("shows the summary of an ended session, with topics and strengths linked to replies", async () => {
    const { section, panel, user } = await conversationTab({ ended: true });
    expect(
      await within(section).findByText("You told your partner about a film you saw with a friend."),
    ).toBeInTheDocument();
    expect(within(section).getByText(/Written by test-model/)).toBeInTheDocument();
    const facts = within(panel).getByText("Topics").closest("div")!;
    expect(facts).toHaveTextContent("a film with a friend, where you live");
    // The cited reply opens in Reply Analysis.
    await user.click(within(section).getByRole("button", { name: "Reply 2" }));
    expect(tab("Reply Analysis")).toHaveAttribute("aria-selected", "true");
    expect(within(panel).getByRole("combobox", { name: "Reply" })).toHaveValue(T2);
    await new Promise((r) => setTimeout(r, 0));
    expect(await axe.run(panel, { rules: { "color-contrast": { enabled: false } } })).toMatchObject(
      { violations: [] },
    );
  });

  it("never shows a summary made for replies that have changed since", async () => {
    const { section } = await conversationTab({
      ended: true,
      summary: () => ({ status: 200, body: summary({ state: "stale", ...EMPTY_SUMMARY }) }),
    });
    expect(
      await within(section).findByText("Updating the summary for your changed replies…"),
    ).toHaveAttribute("role", "status");
    expect(section).not.toHaveTextContent("film");
    expect(screen.queryByText("Topics")).not.toBeInTheDocument();
  });

  it("says which replies the summary could not judge", async () => {
    const { section } = await conversationTab({
      ended: true,
      summary: () => ({
        status: 200,
        body: summary({
          unanalyzed_turn_ids: [T1],
          provenance: { ...summary().provenance, is_fixture: true },
        }),
      }),
    });
    expect(
      await within(section).findByText(
        "The analysis of reply 1 was not ready, so the summary does not comment on its accuracy.",
      ),
    ).toBeInTheDocument();
    expect(within(section).getByText(/fixture analyzer, not a language model/)).toBeInTheDocument();
  });

  it("offers to try again after a failed summary", async () => {
    let failed = true;
    const { section, user, calls } = await conversationTab(
      {
        ended: true,
        summary: () => ({
          status: 200,
          body: failed
            ? summary({ state: "failed", ...EMPTY_SUMMARY, error_code: "timeout" })
            : summary(),
        }),
      },
      {
        [`POST /api/v1/sessions/${SID}/summary/retry`]: () => {
          failed = false;
          return { status: 200, body: summary({ state: "pending", ...EMPTY_SUMMARY }) };
        },
      },
    );
    expect(await within(section).findByRole("alert")).toHaveTextContent(
      "The summary could not be made.",
    );
    await user.click(within(section).getByRole("button", { name: "Try again" }));
    expect(await within(section).findByText(/film you saw/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([
      `/api/v1/sessions/${SID}/summary/retry`,
    ]);
  });

  it("exports the session as a JSON download", async () => {
    await workspace();
    const link = screen.getByRole("link", { name: "Export JSON" });
    expect(link).toHaveAttribute("href", `/api/v1/sessions/${SID}/export`);
    expect(link).toHaveAttribute("download");
  });

  it("deletes the session after confirmation and says so", async () => {
    const deleted: string[] = [];
    const { user } = await workspace(
      {},
      {
        [`DELETE /api/v1/sessions/${SID}`]: () => {
          deleted.push(SID);
          return { status: 204 };
        },
      },
    );
    const confirm = vi
      .spyOn(window, "confirm")
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    await user.click(screen.getByRole("button", { name: "Delete session" }));
    expect(deleted).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Delete session" }));
    const heading = await screen.findByRole("heading", { name: "Session deleted" });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(deleted).toEqual([SID]);
    expect(screen.getByRole("link", { name: "Back to home" })).toHaveAttribute("href", "/");
    confirm.mockRestore();
  });

  it("keeps the session and reports a failed deletion", async () => {
    const { user } = await workspace(
      {},
      {
        [`DELETE /api/v1/sessions/${SID}`]: () => ({
          status: 503,
          body: { error: { code: "not_ready", message: "Database unavailable." } },
        }),
      },
    );
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    await user.click(screen.getByRole("button", { name: "Delete session" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Database unavailable.");
    expect(screen.getByRole("region", { name: "Analysis" })).toBeInTheDocument();
    confirm.mockRestore();
  });
});
