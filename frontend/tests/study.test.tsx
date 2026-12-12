import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Flashcards } from "@/features/study/Flashcards";
import { StudySuggestions } from "@/features/study/StudySuggestions";
import { StudyView } from "@/features/study/StudyView";
import { interval } from "@/features/study/useStudyLists";
import { CandidateList } from "@/features/dictionary/CandidateList";
import { mockApi } from "./apiMock";

const LIST = { id: "list-1", name: "My words", kind: "vocabulary", total: 1, due: 0, new: 1 };
const GRAMMAR = { id: "list-2", name: "My grammar", kind: "grammar", total: 1, due: 1, new: 0 };

function item(extra: Record<string, unknown> = {}) {
  return {
    id: "item-1",
    list_id: "list-1",
    entry_id: "jmdict:1173720",
    sense_index: 1,
    expression: "映画",
    reading: "えいが",
    ruby: [{ text: "映画", reading: "えいが" }],
    meaning: "movie; film",
    note: null,
    source_sentence: "週末に映画を見ました。",
    source_session_id: "s-1",
    due_at: new Date().toISOString(),
    reviews: 0,
    lapses: 0,
    ...extra,
  };
}

const INTERVALS = { again: 60, hard: 330, good: 600, easy: 8 * 86400 };

describe("interval", () => {
  it("says waits in plain words", () => {
    expect([20, 60, 600, 7200, 86400, 8 * 86400, 60 * 86400].map(interval)).toEqual([
      "now",
      "1 min",
      "10 min",
      "2 h",
      "1 day",
      "8 days",
      "2 months",
    ]);
  });
});

describe("Flashcards", () => {
  it("shows the answer with Space and rates with a number key, once per answer", async () => {
    let reviewed = 0;
    const calls = mockApi({
      "GET /api/v1/study/review": () =>
        reviewed
          ? { status: 200, body: { items: [], due_total: 0 } }
          : {
              status: 200,
              body: { items: [{ item: item(), intervals: INTERVALS }], due_total: 1 },
            },
      "POST /api/v1/study/items/item-1/review": () => {
        reviewed += 1;
        const later = new Date(Date.now() + 2 * 86400 * 1000).toISOString();
        return {
          status: 200,
          body: { item: item({ reviews: 1, due_at: later }), intervals: INTERVALS },
        };
      },
    });
    const user = userEvent.setup();
    render(<Flashcards listId={null} furigana onDone={() => undefined} />);
    expect(await screen.findByText("映画")).toBeInTheDocument();
    expect(screen.queryByText("movie; film")).not.toBeInTheDocument();
    await user.keyboard(" ");
    expect(screen.getByText("movie; film")).toBeInTheDocument();
    expect(screen.getByText("週末に映画を見ました。")).toBeInTheDocument();
    const rate = screen.getByRole("group", { name: "How well did you know it?" });
    expect(within(rate).getByRole("button", { name: /Good 3 10 min/ })).toBeInTheDocument();
    expect(within(rate).getByRole("button", { name: /Easy 4 8 days/ })).toBeInTheDocument();
    await user.keyboard("3");
    expect(await screen.findByText(/Done: 1 review\. Nothing is due now\./)).toBeInTheDocument();
    const posts = calls.filter((c) => c.method === "POST");
    expect(posts).toHaveLength(1);
    expect(posts[0]!.body).toMatchObject({ rating: "good" });
    expect((posts[0]!.body as { client_review_id: string }).client_review_id).toMatch(/-/);
  });

  it("can show furigana before the answer, and remembers it", async () => {
    window.localStorage.clear();
    mockApi({
      "GET /api/v1/study/review": () => ({
        status: 200,
        body: { items: [{ item: item(), intervals: INTERVALS }], due_total: 1 },
      }),
    });
    const user = userEvent.setup();
    const { container, unmount } = render(
      <Flashcards listId={null} furigana onDone={() => undefined} />,
    );
    await screen.findByText("映画");
    expect(container.querySelector(".flashcard-front rt")).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: "Show furigana before the answer" }));
    expect(container.querySelector(".flashcard-front rt")).toHaveTextContent("えいが");
    expect(screen.queryByText("movie; film")).not.toBeInTheDocument();
    unmount();
    const again = render(<Flashcards listId={null} furigana onDone={() => undefined} />);
    await screen.findByText("映画");
    expect(again.container.querySelector(".flashcard-front rt")).toHaveTextContent("えいが");
    window.localStorage.clear();
  });

  it("keeps the card and the same answer ID when saving fails", async () => {
    let tries = 0;
    const calls = mockApi({
      "GET /api/v1/study/review": () => ({
        status: 200,
        body: { items: [{ item: item(), intervals: INTERVALS }], due_total: 1 },
      }),
      "POST /api/v1/study/items/item-1/review": () => {
        tries += 1;
        if (tries === 1) throw new Error("offline");
        return { status: 200, body: { item: item({ reviews: 1 }), intervals: INTERVALS } };
      },
    });
    const user = userEvent.setup();
    render(<Flashcards listId="list-1" furigana={false} onDone={() => undefined} />);
    await screen.findByText("映画");
    expect(calls[0]!.query.get("list_id")).toBe("list-1");
    await user.click(screen.getByRole("button", { name: /Show answer/ }));
    await user.click(screen.getByRole("button", { name: /Hard/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not saved/);
    await user.click(screen.getByRole("button", { name: /Hard/ }));
    await waitFor(() => expect(tries).toBe(2));
    const ids = calls
      .filter((c) => c.method === "POST")
      .map((c) => (c.body as { client_review_id: string }).client_review_id);
    expect(ids[0]).toBe(ids[1]);
  });
});

const SUGGESTED = {
  state: "ready",
  items: [
    {
      kind: "vocabulary",
      entry_id: "jmdict:1173720",
      sense_index: 1,
      expression: "映画",
      reading: "えいが",
      ruby: [{ text: "映画", reading: "えいが" }],
      meaning: "movie; film",
      reason: "You used it to talk about the weekend.",
      source_turn_id: "t-1",
      source_sentence: "週末に映画を見ました。",
      saved_in: [],
    },
    {
      kind: "vocabulary",
      entry_id: "jmdict:2",
      sense_index: 2,
      expression: "週末",
      reading: "しゅうまつ",
      ruby: [{ text: "週末", reading: "しゅうまつ" }],
      meaning: "weekend",
      reason: "Useful for plans.",
      source_turn_id: null,
      source_sentence: null,
      saved_in: ["list-1"],
    },
  ],
  dropped: 1,
  model_id: "m",
  prompt_version: "p",
  is_fixture: false,
};

describe("StudySuggestions", () => {
  it("says nothing before the session has ended", () => {
    const calls = mockApi({});
    const { container } = render(<StudySuggestions sessionId="s-1" ended={false} furigana />);
    expect(container).toBeEmptyDOMElement();
    expect(calls).toHaveLength(0);
  });

  it("saves the chosen words with their sentence", async () => {
    const calls = mockApi({
      "GET /api/v1/sessions/s-1/study-suggestions": () => ({ status: 200, body: SUGGESTED }),
      "GET /api/v1/study/lists": () => ({ status: 200, body: { items: [LIST] } }),
      "POST /api/v1/study/items": () => ({ status: 201, body: item() }),
    });
    const user = userEvent.setup();
    render(<StudySuggestions sessionId="s-1" ended furigana />);
    expect(await screen.findByText("You used it to talk about the weekend.")).toBeInTheDocument();
    expect(screen.getByText(/1 more suggestion was left out/)).toBeInTheDocument();
    const boxes = screen.getAllByRole("checkbox");
    expect(boxes[1]).toBeChecked();
    expect(boxes[1]).toBeDisabled(); // already in My words
    await user.click(boxes[0]!);
    await user.click(screen.getByRole("button", { name: "Save 1 to My words" }));
    expect(await screen.findByText("1 saved to My words.")).toBeInTheDocument();
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({
      list_id: "list-1",
      entry_id: "jmdict:1173720",
      sense_index: 1,
      source_turn_id: "t-1",
      note: "You used it to talk about the weekend.",
    });
  });

  it("saves grammar points to the grammar list", async () => {
    const point = {
      kind: "grammar",
      entry_id: "te-iru",
      sense_index: 1,
      expression: "～ている",
      reading: "",
      ruby: [{ text: "～ている", reading: null }],
      meaning: "Ongoing action or state: て form + いる.",
      reason: "You said 住みます; 住んでいます fits here.",
      source_turn_id: "t-1",
      source_sentence: "東京に住みます。",
      saved_in: [],
    };
    const calls = mockApi({
      "GET /api/v1/sessions/s-1/study-suggestions": () => ({
        status: 200,
        body: { ...SUGGESTED, items: [SUGGESTED.items[0], point] },
      }),
      "GET /api/v1/study/lists": () => ({ status: 200, body: { items: [LIST, GRAMMAR] } }),
      "POST /api/v1/study/items": () => ({ status: 201, body: item() }),
    });
    const user = userEvent.setup();
    render(<StudySuggestions sessionId="s-1" ended furigana />);
    expect(await screen.findByRole("heading", { name: "Grammar" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Choose all" }));
    await user.click(screen.getByRole("button", { name: "Save 2" }));
    expect(
      await screen.findByText("1 saved to My words. 1 saved to My grammar."),
    ).toBeInTheDocument();
    const lists = calls
      .filter((c) => c.method === "POST")
      .map((c) => (c.body as { list_id: string }).list_id);
    expect(lists).toEqual(["list-1", "list-2"]);
  });

  it("offers to try again after a failure", async () => {
    const calls = mockApi({
      "GET /api/v1/sessions/s-1/study-suggestions": () => ({
        status: 200,
        body: { ...SUGGESTED, state: "failed", items: [], dropped: 0 },
      }),
      "GET /api/v1/study/lists": () => ({ status: 200, body: { items: [LIST] } }),
      "POST /api/v1/sessions/s-1/study-suggestions": () => ({
        status: 202,
        body: { ...SUGGESTED, state: "pending", items: [] },
      }),
    });
    const user = userEvent.setup();
    render(<StudySuggestions sessionId="s-1" ended furigana />);
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/Choosing words/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST")).toBe(true);
  });
});

describe("StudyView", () => {
  it("lists the word lists and opens one", async () => {
    mockApi({
      "GET /api/v1/study/lists": () => ({ status: 200, body: { items: [LIST, GRAMMAR] } }),
      "GET /api/v1/study/lists/list-1/items": () => ({ status: 200, body: { items: [item()] } }),
    });
    const user = userEvent.setup();
    render(<StudyView />);
    expect(await screen.findByText("1 card to review.")).toBeInTheDocument();
    expect(screen.getByText("1 grammar point to practise.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Practise grammar" })).toBeEnabled();
    expect(screen.getByText(/1 word · 0 due · 1 new/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "My words" }));
    expect(await screen.findByRole("table")).toHaveTextContent("movie; film");
    expect(screen.getByRole("button", { name: "Remove 映画" })).toBeInTheDocument();
  });
});

describe("Saving from the dictionary", () => {
  it("saves a sense to the list", async () => {
    const calls = mockApi({ "POST /api/v1/study/items": () => ({ status: 201, body: item() }) });
    const user = userEvent.setup();
    render(
      <CandidateList
        saveTo={{ id: "list-1", name: "My words" }}
        candidates={[
          {
            entry_id: "jmdict:1173720",
            writing: "映画",
            reading: "えいが",
            match_type: "writing",
            senses: [
              { sense_index: 1, glosses: ["movie", "film"], part_of_speech: [], usage_tags: [] },
            ],
          } as never,
        ]}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Save sense 1 to My words" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved to My words");
    expect(calls[0]!.body).toMatchObject({
      list_id: "list-1",
      entry_id: "jmdict:1173720",
      sense_index: 1,
    });
  });
});
