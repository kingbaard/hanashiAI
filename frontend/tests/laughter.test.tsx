import { render, screen } from "@testing-library/react";
import { laughterAt } from "@/features/conversation/laughter";
import { LAUGH_MS, ReplyPlayer } from "@/features/conversation/replyPlayer";
import { RobotAvatar } from "@/features/conversation/RobotAvatar";

describe("laughterAt", () => {
  it.each(["あはは、わかる。", "すごいね（笑）。", "え？笑", "すごいねwww", "ふふ、そうだね。"])(
    "finds the laugh in %s",
    (text) => expect(laughterAt(text)).not.toBeNull(),
  );
  it.each([
    "よく笑う人だね。",
    "笑顔がいいね。",
    "みんな爆笑。",
    "家のWi-Fiが遅い。",
    "母は元気です。",
  ])("finds none in %s", (text) => expect(laughterAt(text)).toBeNull());
  it("says how far into the text it is", () => {
    expect(laughterAt("あはは、わかる。")).toBe(0);
    expect(laughterAt("いいね！笑")).toBeCloseTo(0.8);
  });
});

describe("the robot laughs with the voice", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  function setup() {
    const laughing: boolean[] = [];
    const node = { connect: () => {}, start: () => {}, stop: () => {}, gain: { value: 1 } };
    const ctx = {
      state: "running",
      currentTime: 0,
      createGain: () => node,
      createBufferSource: () => ({ ...node }),
      decodeAudioData: async () => ({ duration: 2 }),
      close: async () => {},
    } as unknown as AudioContext;
    const player = new ReplyPlayer(
      () => {},
      () => ctx,
      async () => new ArrayBuffer(1),
      (on) => laughing.push(on),
    );
    player.unlock();
    const say = (text: string) => player.play({ reply_id: "r", seq: 0, url: "/a", text });
    return { player, say, last: () => laughing.at(-1) };
  }

  it("starts at the laugh, not at the start of the sentence, and ends", async () => {
    const { say, last } = setup();
    say("そうなんだ笑"); // 5 of 6 characters in: about 1.7 s of 2 s
    await vi.advanceTimersByTimeAsync(1500);
    expect(last()).toBe(false);
    await vi.advanceTimersByTimeAsync(300);
    expect(last()).toBe(true);
    await vi.advanceTimersByTimeAsync(LAUGH_MS);
    expect(last()).toBe(false);
  });

  it("does not laugh later when the reply is interrupted first", async () => {
    const { player, say, last } = setup();
    say("そうなんだ笑");
    await vi.advanceTimersByTimeAsync(500);
    player.stop();
    await vi.advanceTimersByTimeAsync(5000);
    expect(last()).toBe(false);
  });

  it("names the state for assistive technology", () => {
    render(<RobotAvatar mood="laughing" />);
    expect(screen.getByRole("img", { name: "AI partner: laughing" })).toBeInTheDocument();
  });
});
