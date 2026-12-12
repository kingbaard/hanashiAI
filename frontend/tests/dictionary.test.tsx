import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { AnnotatedJapaneseText, cpSlice } from "@/features/dictionary/AnnotatedJapaneseText";
import { DictionarySearch } from "@/features/dictionary/DictionarySearch";
import { DictionarySources } from "@/features/dictionary/DictionarySources";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const TOKENS = `GET /api/v1/turns/${TID}/tokens`;
const LOOKUP = "GET /api/v1/dictionary/lookup";

const JMDICT = {
  name: "JMdict (English)",
  dataset_version: "2026-12-06",
  license_name: "Creative Commons Attribution-ShareAlike 4.0 (EDRDG licence)",
  license_url: "https://www.edrdg.org/edrdg/licence.html",
  attribution:
    "This application uses the JMdict dictionary files. … Electronic Dictionary Research and Development Group …",
  is_fixture: false,
  upstream_url: "https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project",
  source_sha256: "3d0acf5f",
};

function word(o: Record<string, unknown>) {
  return {
    lookup: true,
    pos: ["名詞"],
    components: [],
    ruby: [{ text: o.surface, reading: null }],
    ...o,
  };
}

// 😀 is one code point but two UTF-16 units: offsets after it must still line up.
const TEXT = "😀映画を食べました。";
const TOKENS_BODY = {
  turn_id: TID,
  revision_no: 1,
  current: true,
  text: TEXT,
  tokenizer: "sudachipy test",
  words: [
    word({ start_cp: 0, end_cp: 1, surface: "😀", lemma: "😀", reading: "", lookup: false }),
    word({
      start_cp: 1,
      end_cp: 3,
      surface: "映画",
      lemma: "映画",
      reading: "えいが",
      ruby: [{ text: "映画", reading: "えいが" }],
    }),
    word({ start_cp: 3, end_cp: 4, surface: "を", lemma: "を", reading: "を", pos: ["助詞"] }),
    word({
      start_cp: 4,
      end_cp: 9,
      surface: "食べました",
      lemma: "食べる",
      reading: "たべました",
      pos: ["動詞"],
      ruby: [
        { text: "食", reading: "た" },
        { text: "べました", reading: null },
      ],
    }),
    word({ start_cp: 9, end_cp: 10, surface: "。", lemma: "。", reading: "", lookup: false }),
  ],
};

function candidate(entry_id: string, writing: string | null, reading: string, glosses: string[]) {
  return {
    entry_id,
    writing,
    reading,
    match_type: "reading",
    senses: [
      { sense_index: 1, glosses, part_of_speech: ["noun (common) (futsuumeishi)"], usage_tags: [] },
    ],
  };
}

function lookup(candidates: unknown[], o: Record<string, unknown> = {}) {
  return {
    status: 200,
    body: {
      surface: "x",
      lemma: null,
      reading: null,
      candidates,
      ambiguous: candidates.length > 1,
      provenance: JMDICT,
      ...o,
    },
  };
}

describe("cpSlice", () => {
  it("slices by code point, not UTF-16 unit", () => {
    expect(cpSlice("😀映画", 1, 3)).toBe("映画");
    expect("😀映画".slice(1, 3)).not.toBe("映画");
  });
});

describe("AnnotatedJapaneseText", () => {
  it("shows furigana over kanji only, and none when switched off", async () => {
    mockApi({ [TOKENS]: () => ({ status: 200, body: TOKENS_BODY }) });
    const { container, rerender } = render(
      <AnnotatedJapaneseText turnId={TID} text={TEXT} revisionNo={1} furigana />,
    );
    await screen.findByRole("button", { name: "映画" });
    expect([...container.querySelectorAll("rt")].map((rt) => rt.textContent)).toEqual([
      "えいが",
      "た",
    ]);
    expect(container.querySelector("p")!.textContent).toContain("😀");
    expect(screen.queryByRole("button", { name: "。" })).not.toBeInTheDocument();
    rerender(<AnnotatedJapaneseText turnId={TID} text={TEXT} revisionNo={1} furigana={false} />);
    expect(container.querySelectorAll("rt")).toHaveLength(0);
    expect(container.querySelector("p")!.textContent).toBe(TEXT);
  });

  it("never shows annotations made for different text (an outdated revision)", async () => {
    const calls = mockApi({ [TOKENS]: () => ({ status: 200, body: TOKENS_BODY }) });
    render(<AnnotatedJapaneseText turnId={TID} text="違う文です。" revisionNo={2} furigana />);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]!.path).toBe(`/api/v1/turns/${TID}/tokens`);
    expect(screen.getByText("違う文です。")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("looks up an inflected word by its dictionary form; Esc closes and returns focus", async () => {
    const calls = mockApi({
      [TOKENS]: () => ({ status: 200, body: TOKENS_BODY }),
      [LOOKUP]: () =>
        lookup([
          { ...candidate("jmdict:1358280", "食べる", "たべる", ["to eat"]), match_type: "lemma" },
        ]),
    });
    const user = userEvent.setup();
    render(<AnnotatedJapaneseText turnId={TID} text={TEXT} revisionNo={1} furigana />);
    const button = await screen.findByRole("button", { name: "食べました" });
    await user.click(button);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveFocus();
    expect(within(dialog).getByText("食べる", { selector: "h3 span" })).toBeInTheDocument();
    expect(await within(dialog).findByText("to eat")).toBeInTheDocument();
    expect(within(dialog).getByText(/release 2026-12-06/)).toBeInTheDocument();
    const sent = calls.find((c) => c.path === "/api/v1/dictionary/lookup")!.query;
    expect(Object.fromEntries(sent)).toEqual({
      surface: "食べました",
      lemma: "食べる",
      reading: "たべました",
    });
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(button).toHaveFocus();
  });

  it("shows every meaning of an ambiguous word without choosing one (AT-04)", async () => {
    mockApi({
      [TOKENS]: () => ({
        status: 200,
        body: {
          ...TOKENS_BODY,
          text: "はし",
          words: [
            word({ start_cp: 0, end_cp: 2, surface: "はし", lemma: "はし", reading: "はし" }),
          ],
        },
      }),
      [LOOKUP]: () =>
        lookup([
          candidate("jmdict:1", "橋", "はし", ["bridge"]),
          candidate("jmdict:2", "端", "はし", ["end", "edge"]),
          candidate("jmdict:3", "箸", "はし", ["chopsticks"]),
        ]),
    });
    const user = userEvent.setup();
    render(<AnnotatedJapaneseText turnId={TID} text="はし" revisionNo={1} furigana />);
    await user.click(await screen.findByRole("button", { name: "はし" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/3 dictionary words match/)).toBeInTheDocument();
    for (const gloss of ["bridge", "end; edge", "chopsticks"]) {
      expect(within(dialog).getByText(gloss)).toBeInTheDocument();
    }
  });

  it("offers the parts of a compound that has no entry", async () => {
    const seen: string[] = [];
    mockApi({
      [TOKENS]: () => ({
        status: 200,
        body: {
          ...TOKENS_BODY,
          text: "取り扱い説明書",
          words: [
            word({
              start_cp: 0,
              end_cp: 7,
              surface: "取り扱い説明書",
              lemma: "取り扱い説明書",
              reading: "とりあつかいせつめいしょ",
              components: [
                { surface: "取り扱い", lemma: "取り扱い", reading: "とりあつかい" },
                { surface: "説明", lemma: "説明", reading: "せつめい" },
              ],
            }),
          ],
        },
      }),
      [LOOKUP]: () => {
        seen.push("lookup");
        return seen.length === 1
          ? lookup([])
          : lookup([candidate("jmdict:9", "説明", "せつめい", ["explanation"])]);
      },
    });
    const user = userEvent.setup();
    render(<AnnotatedJapaneseText turnId={TID} text="取り扱い説明書" revisionNo={1} furigana />);
    await user.click(await screen.findByRole("button", { name: "取り扱い説明書" }));
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByText(/does not mean it is wrong Japanese/),
    ).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "説明" }));
    expect(await within(dialog).findByText("explanation")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: /Back to/ })).toBeInTheDocument();
  });
});

describe("conversation furigana", () => {
  it("annotates learner and AI text and the toggle hides readings", async () => {
    window.localStorage.setItem("hanashi.input-mode", "push-to-talk");
    window.localStorage.removeItem("hanashi.furigana");
    const replyText = "映画ですね。";
    mockApi({
      [`GET /api/v1/sessions/${SID}/turns`]: () => ({
        status: 200,
        body: { items: [turn({ status: "completed", text: TEXT }), reply({ text: replyText })] },
      }),
      [TOKENS]: () => ({ status: 200, body: TOKENS_BODY }),
      [`GET /api/v1/turns/33333333-3333-4333-8333-333333333333/tokens`]: () => ({
        status: 200,
        body: {
          ...TOKENS_BODY,
          turn_id: "33333333-3333-4333-8333-333333333333",
          revision_no: null,
          text: replyText,
          words: [
            word({
              start_cp: 0,
              end_cp: 2,
              surface: "映画",
              lemma: "映画",
              reading: "えいが",
              ruby: [{ text: "映画", reading: "えいが" }],
            }),
            word({
              start_cp: 2,
              end_cp: 6,
              surface: "ですね。",
              lemma: "です",
              reading: "ですね",
              lookup: false,
            }),
          ],
        },
      }),
    });
    const user = userEvent.setup();
    const { container } = render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "映画" })).toHaveLength(2));
    expect(container.querySelectorAll("rt").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("checkbox", { name: "Furigana" }));
    expect(container.querySelectorAll("rt")).toHaveLength(0);
    expect(window.localStorage.getItem("hanashi.furigana")).toBe("0");
    window.localStorage.removeItem("hanashi.furigana");
  });
});

describe("DictionarySources", () => {
  it("shows the EDRDG attribution, licence link, release and checksum (AT-11)", async () => {
    mockApi({ "GET /api/v1/dictionary/version": () => ({ status: 200, body: JMDICT }) });
    render(<DictionarySources />);
    expect(
      await screen.findByText(/Electronic Dictionary Research and Development Group …/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: JMDICT.license_name })).toHaveAttribute(
      "href",
      JMDICT.license_url,
    );
    expect(screen.getByText("2026-12-06")).toBeInTheDocument();
    expect(screen.getByText("3d0acf5f")).toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("warns when the server runs the test fixture instead of JMdict", async () => {
    mockApi({
      "GET /api/v1/dictionary/version": () => ({
        status: 200,
        body: { ...JMDICT, name: "fake fixture (NOT JMdict)", is_fixture: true },
      }),
    });
    render(<DictionarySources />);
    expect(await screen.findByRole("note")).toHaveTextContent("test data, not JMdict");
  });
});

describe("DictionarySearch", () => {
  it("searches in English and lists entries with their source", async () => {
    const calls = mockApi({
      "GET /api/v1/dictionary/search": () => ({
        status: 200,
        body: {
          query: "movie",
          language: "en",
          candidates: [candidate("jmdict:1173720", "映画", "えいが", ["movie", "film"])],
          provenance: JMDICT,
        },
      }),
    });
    const user = userEvent.setup();
    render(<DictionarySearch />);
    await user.type(screen.getByRole("searchbox"), "movie{Enter}");
    expect(await screen.findByText("movie; film")).toBeInTheDocument();
    expect(screen.getByText(/1 entry for “movie” \(English\)/)).toBeInTheDocument();
    expect(calls.map((c) => c.path)).toContain("/api/v1/dictionary/search");
  });
});
