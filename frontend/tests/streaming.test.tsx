import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { ReplyPlayer } from "@/features/conversation/replyPlayer";
import { mockApi, reply, turn } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const RID = "33333333-3333-4333-8333-333333333333";
const RID2 = "44444444-4444-4444-8444-444444444444";

// --- fakes --------------------------------------------------------------------------------

class FakeEventSource {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static instances: FakeEventSource[] = [];
  readyState = FakeEventSource.OPEN;
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>();
  constructor(public url: string) {
    FakeEventSource.instances.push(this);
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn]);
  }
  close() {
    this.readyState = FakeEventSource.CLOSED;
  }
  emit(type: string, data: unknown = {}) {
    const event = new MessageEvent(type, { data: JSON.stringify(data) });
    act(() => this.listeners.get(type)?.forEach((fn) => fn(event)));
  }
  fail() {
    this.readyState = FakeEventSource.CLOSED;
    act(() => this.listeners.get("error")?.forEach((fn) => fn(new MessageEvent("error"))));
  }
}

type FakeSource = {
  buffer: { duration: number; tag: string } | null;
  startAt?: number;
  stopped: boolean;
  onended: (() => void) | null;
  connect: () => void;
  start: (at: number) => void;
  stop: () => void;
};

class FakeAudioContext {
  static instances: FakeAudioContext[] = [];
  state: AudioContextState = "running";
  currentTime = 0;
  destination = {};
  gain = {
    value: 1,
    setTargetAtTime: (v: number) => (this.gain.value = v),
    setValueAtTime: () => {},
    linearRampToValueAtTime: () => {},
  };
  createGain() {
    return { gain: this.gain, connect: () => {} };
  }
  oscillators: { frequency: { value: number }; startAt?: number }[] = [];
  createOscillator() {
    const osc = {
      type: "",
      frequency: { value: 0 },
      startAt: undefined as number | undefined,
      connect: () => {},
      start(at: number) {
        this.startAt = at;
      },
      stop: () => {},
    };
    this.oscillators.push(osc);
    return osc;
  }
  sources: FakeSource[] = [];
  constructor() {
    FakeAudioContext.instances.push(this);
  }
  async decodeAudioData(data: ArrayBuffer) {
    const tag = new TextDecoder().decode(data);
    if (tag === "broken") throw new Error("decode");
    return { duration: 1.5, tag };
  }
  createBufferSource(): FakeSource {
    const source: FakeSource = {
      buffer: null,
      stopped: false,
      onended: null,
      connect: () => {},
      start(at) {
        this.startAt = at;
      },
      stop() {
        this.stopped = true;
      },
    };
    this.sources.push(source);
    return source;
  }
  async resume() {
    this.state = "running";
  }
  async close() {
    this.state = "closed";
  }
}

const ctx = () => FakeAudioContext.instances.at(-1)!;
const stream = () => FakeEventSource.instances.at(-1)!;

function chunk(seq: number, replyId = RID, status = "ready") {
  return {
    reply_id: replyId,
    seq,
    text: `文${seq}。`,
    status,
    url: status === "ready" ? `/api/v1/turns/${replyId}/chunks/${seq}/audio` : null,
    duration_ms: 1500,
  };
}

beforeEach(() => {
  FakeEventSource.instances = [];
  FakeAudioContext.instances = [];
  window.localStorage.setItem("hanashi.input-mode", "push-to-talk");
  window.localStorage.removeItem("hanashi.autoplay-replies");
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.stubGlobal("AudioContext", FakeAudioContext);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

// --- ReplyPlayer ----------------------------------------------------------------------------

describe("ReplyPlayer", () => {
  function player(fetchAudio: (url: string) => Promise<ArrayBuffer>) {
    const busy: boolean[] = [];
    const p = new ReplyPlayer(
      (b) => busy.push(b),
      () => new FakeAudioContext() as unknown as AudioContext,
      fetchAudio,
    );
    return { p, busy };
  }
  const bytes = (s: string) => new TextEncoder().encode(s).buffer as ArrayBuffer;

  it("plays the thinking cue only when unlocked and not already speaking", async () => {
    const { p } = player(async () => bytes("a"));
    expect(p.cue()).toBe(false);
    p.unlock();
    expect(p.cue()).toBe(true);
    expect(ctx().oscillators.map((o) => o.frequency.value)).toEqual([523.25, 659.25]);
    p.play(chunk(0));
    await waitFor(() => expect(ctx().sources).toHaveLength(1));
    expect(p.cue()).toBe(false);
  });

  it("plays nothing until a user gesture unlocks it", () => {
    const { p } = player(async () => bytes("a"));
    expect(p.play(chunk(0))).toBe(false);
    p.unlock();
    expect(p.play(chunk(0))).toBe(true);
  });

  it("schedules sentences back-to-back in order, even if a later one loads first", async () => {
    const resolvers: Record<string, (b: ArrayBuffer) => void> = {};
    const { p, busy } = player((url) => new Promise((resolve) => (resolvers[url] = resolve)));
    p.unlock();
    p.play(chunk(0));
    p.play(chunk(1));
    resolvers[chunk(1).url!]!(bytes("second"));
    resolvers[chunk(0).url!]!(bytes("first"));
    await waitFor(() => expect(ctx().sources).toHaveLength(2));
    const [a, b] = ctx().sources as [FakeSource, FakeSource];
    expect(a.buffer?.tag).toBe("first");
    expect(b.buffer?.tag).toBe("second");
    expect(b.startAt).toBeCloseTo(a.startAt! + 1.5); // no gap between sentences
    expect(busy).toEqual([true]);
    a.onended?.();
    b.onended?.();
    expect(busy).toEqual([true, false]);
  });

  it("skips a sentence that cannot be decoded and keeps going", async () => {
    const { p, busy } = player(async (url) => bytes(url.includes("/0/") ? "broken" : "ok"));
    p.unlock();
    p.play(chunk(0));
    p.play(chunk(1));
    await waitFor(() => expect(busy).toEqual([true]));
    await waitFor(() => expect(ctx().sources).toHaveLength(1));
    expect(ctx().sources[0]!.buffer?.tag).toBe("ok");
  });

  it("stops the current reply when a chunk of another reply arrives", async () => {
    const { p } = player(async () => bytes("x"));
    p.unlock();
    p.play(chunk(0, RID));
    await waitFor(() => expect(ctx().sources).toHaveLength(1));
    p.play(chunk(0, RID2));
    expect(ctx().sources[0]!.stopped).toBe(true);
    expect(p.currentReply).toBe(RID2);
    await waitFor(() => expect(ctx().sources).toHaveLength(2));
  });

  it("knows how many sentences have started playing and can duck the reply", async () => {
    const { p } = player(async () => bytes("x"));
    p.unlock();
    expect(p.heardChunks()).toBe(0);
    p.play(chunk(0));
    p.play(chunk(1));
    await waitFor(() => expect(ctx().sources).toHaveLength(2));
    expect(p.heardChunks()).toBe(0); // scheduled, not yet audible
    ctx().currentTime = 1; // first sentence (0.03 s → 1.53 s) is playing
    expect(p.heardChunks()).toBe(1);
    ctx().currentTime = 2;
    expect(p.heardChunks()).toBe(2);
    p.duck(true);
    expect(ctx().gain.value).toBe(0.25);
    p.duck(false);
    expect(ctx().gain.value).toBe(1);
    p.duck(true);
    p.stop(); // the next reply starts at full volume
    expect(ctx().gain.value).toBe(1);
    expect(p.heardChunks()).toBe(0);
  });

  it("stop() silences everything and drops queued sentences", async () => {
    let release: (b: ArrayBuffer) => void = () => {};
    const { p, busy } = player(() => new Promise((resolve) => (release = resolve)));
    p.unlock();
    p.play(chunk(0));
    p.stop();
    release(bytes("late"));
    await new Promise((r) => setTimeout(r, 0));
    expect(ctx().sources).toHaveLength(0);
    expect(busy).toEqual([true, false]);
  });
});

// --- ConversationPanel over the event stream -------------------------------------------------

function routes(extra: Record<string, () => { status: number; body?: unknown }> = {}) {
  return mockApi({
    [`GET /api/v1/sessions/${SID}/turns`]: () => ({ status: 200, body: { items: [] } }),
    [`POST /api/v1/sessions/${SID}/turns`]: () => ({
      status: 202,
      body: { turn: turn(), reply: null, chunks: [], done: false, poll_after_ms: 10 },
    }),
    [`GET /api/v1/turns/${RID}/chunks/0/audio`]: () => ({ status: 200, body: "a" }),
    [`GET /api/v1/turns/${RID}/chunks/1/audio`]: () => ({ status: 200, body: "b" }),
    [`GET /api/v1/turns/${RID2}/chunks/0/audio`]: () => ({ status: 200, body: "c" }),
    ...extra,
  });
}

async function sendTyped() {
  const user = userEvent.setup();
  render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
  await user.click(await screen.findByRole("button", { name: "Type instead" }));
  await user.type(screen.getByRole("textbox"), "メニューをください。");
  await user.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
  return user;
}

const streaming = (text: string | null, id = RID) =>
  reply({
    id,
    status: "processing",
    text,
    audio: { ...(reply().audio as unknown as object), status: "pending", url: null },
  });

describe("ConversationPanel streaming", () => {
  it("shows the reply as it is written and plays each sentence as soon as it is ready", async () => {
    const calls = routes();
    await sendTyped();
    expect(stream().url).toBe(`/api/v1/turns/${TID}/stream`);

    stream().emit("turn", turn({ status: "processing", stage: "replying" }));
    stream().emit("reply", streaming("文0。"));
    expect(await screen.findByText("文0。")).toHaveAttribute("lang", "ja");
    expect(screen.getByText("Still replying…")).toBeInTheDocument();
    // Not announced until complete (a screen reader would read every partial update).
    expect(screen.queryByText(/^Reply:/)).not.toBeInTheDocument();

    stream().emit("chunk", chunk(0));
    await waitFor(() => expect(ctx().sources).toHaveLength(1));
    stream().emit("reply", streaming("文0。文1。"));
    stream().emit("chunk", chunk(1));
    await waitFor(() => expect(ctx().sources).toHaveLength(2));
    expect(calls.filter((c) => c.path.includes("/chunks/")).map((c) => c.path)).toEqual([
      `/api/v1/turns/${RID}/chunks/0/audio`,
      `/api/v1/turns/${RID}/chunks/1/audio`,
    ]);

    const done = reply({ text: "文0。文1。" });
    stream().emit("done", {
      turn: turn({ status: "completed" }),
      reply: done,
      chunks: [],
      done: true,
      poll_after_ms: null,
    });
    expect(stream().readyState).toBe(FakeEventSource.CLOSED);
    expect(await screen.findByText("Reply: 文0。文1。")).toHaveAttribute("role", "status");
    // Already heard sentence by sentence: the full reply audio is not autoplayed again.
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    expect(screen.getByLabelText("AI reply audio, turn 2")).toBeInTheDocument();
  });

  it("drops a discarded reply and plays its regenerated replacement", async () => {
    routes();
    await sendTyped();
    stream().emit("reply", streaming("文0。", RID));
    stream().emit("chunk", chunk(0, RID));
    await waitFor(() => expect(ctx().sources).toHaveLength(1));

    stream().emit("reply", streaming("別の返事。", RID2));
    expect(await screen.findByText("別の返事。")).toBeInTheDocument();
    expect(screen.queryByText("文0。")).not.toBeInTheDocument();
    expect(ctx().sources[0]!.stopped).toBe(true);
    stream().emit("chunk", chunk(0, RID2));
    await waitFor(() => expect(ctx().sources).toHaveLength(2));
  });

  it("plays the whole reply instead when its sentences cannot be loaded", async () => {
    const calls = routes({
      [`GET /api/v1/turns/${RID}/chunks/0/audio`]: () => ({ status: 404 }),
    });
    await sendTyped();
    stream().emit("reply", streaming("文0。"));
    stream().emit("chunk", chunk(0));
    await waitFor(() => expect(calls.some((c) => c.path.includes("/chunks/0/"))).toBe(true));
    await new Promise((r) => setTimeout(r, 10));
    stream().emit("done", {
      turn: turn({ status: "completed" }),
      reply: reply({ text: "文0。" }),
      chunks: [chunk(0)],
      done: true,
      poll_after_ms: null,
    });
    await waitFor(() => expect(HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1));
    expect(ctx().sources).toHaveLength(0);
  });

  it("does not play sentences when automatic playback is off", async () => {
    window.localStorage.setItem("hanashi.autoplay-replies", "0");
    routes();
    await sendTyped();
    stream().emit("reply", streaming("文0。"));
    stream().emit("chunk", chunk(0));
    await screen.findByText("文0。");
    await new Promise((r) => setTimeout(r, 10));
    expect(ctx().sources).toHaveLength(0);
  });

  it("falls back to polling when the live connection fails", async () => {
    const calls = routes({
      [`GET /api/v1/turns/${TID}/events`]: () => ({
        status: 200,
        body: {
          turn: turn({ status: "completed" }),
          reply: reply(),
          chunks: [],
          done: true,
          poll_after_ms: null,
        },
      }),
    });
    await sendTyped();
    stream().fail();
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(calls.some((c) => c.path === `/api/v1/turns/${TID}/events`)).toBe(true);
    // Not streamed, so the finished reply autoplays the classic way.
    await waitFor(() => expect(HTMLMediaElement.prototype.play).toHaveBeenCalled());
  });

  it("falls back to polling when the server ends the stream early", async () => {
    const calls = routes({
      [`GET /api/v1/turns/${TID}/events`]: () => ({
        status: 200,
        body: {
          turn: turn({ status: "completed" }),
          reply: reply(),
          chunks: [],
          done: true,
          poll_after_ms: null,
        },
      }),
    });
    await sendTyped();
    stream().emit("timeout");
    expect(stream().readyState).toBe(FakeEventSource.CLOSED);
    await waitFor(() => expect(calls.some((c) => c.path.endsWith("/events"))).toBe(true));
  });
});
