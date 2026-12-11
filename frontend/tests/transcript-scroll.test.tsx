import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";

/** jsdom has no layout: give the transcript a height and a position. */
function layout(box: HTMLElement, scrollHeight: number, scrollTop: number) {
  Object.defineProperty(box, "scrollHeight", { configurable: true, value: scrollHeight });
  Object.defineProperty(box, "clientHeight", { configurable: true, value: 400 });
  box.scrollTop = scrollTop;
  fireEvent.scroll(box);
}

it("offers the way back only after the learner scrolls up, not when the text grows", async () => {
  mockApi({
    [`GET /api/v1/sessions/${SID}/turns`]: () => ({
      status: 200,
      body: { items: [turn({ status: "completed" }), reply()] },
    }),
  });
  render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
  await screen.findAllByRole("listitem");
  const box = screen.getByRole("group", { name: "Transcript" });
  const latest = () => screen.queryByRole("button", { name: "Latest" });

  layout(box, 1000, 600); // at the end
  expect(latest()).not.toBeInTheDocument();
  layout(box, 1300, 600); // furigana arrived: the end moved, the learner did not
  expect(latest()).not.toBeInTheDocument();

  layout(box, 1300, 200); // scrolled up to read
  await userEvent.click(latest()!);
  expect(box.scrollTop).toBe(1300);
  expect(latest()).not.toBeInTheDocument();
});
