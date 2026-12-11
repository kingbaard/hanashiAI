import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { useState } from "react";
import { ConversationPanel, type WorkspaceLink } from "@/features/conversation/ConversationPanel";
import type { Turn } from "@/lib/api/client";
import type { VadOptions } from "@/features/voice/vad";
import { encodeWav } from "@/features/voice/wav";
import { mockApi, reply, turn, type UploadedFile } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const LIST = `GET /api/v1/sessions/${SID}/turns`;
const VOICE = `POST /api/v1/sessions/${SID}/turns/voice`;
const EVENTS = `GET /api/v1/turns/${TID}/events`;

/** Stand-in for the Silero VAD: tests drive speech events directly. */
const fake = vi.hoisted(() => {
  class FakeVad {
    listening = false;
    /** Whether the microphone device is open (it stays open between turns; ADR 005). */
    micOpen = false;
    destroyed = false;
    pauseMs: number;
    constructor(public options: VadOptions) {
      this.pauseMs = options.pauseMs;
    }
    start = vi.fn(async () => {
      if (fake.startError) throw fake.startError;
      this.listening = true;
      this.micOpen = true;
    });
    pause = vi.fn(async ({ release = false }: { release?: boolean } = {}) => {
      this.listening = false;
      if (release) this.micOpen = false;
    });
    destroy = vi.fn(async () => {
      this.destroyed = true;
      this.listening = false;
      this.micOpen = false;
    });
    setPauseMs = vi.fn((ms: number) => {
      this.pauseMs = ms;
    });
    strict = false;
    setStrict = vi.fn((strict: boolean) => {
      this.strict = strict;
    });
    /** Speech that may be starting, then confirmed (barge-in steps). */
    maybe() {
      this.options.onSpeechMaybe?.();
    }
    confirm() {
      this.options.onSpeechStart();
    }
    end(seconds: number) {
      this.options.onSpeechEnd(new Float32Array(Math.round(16000 * seconds)));
    }
    /** Speech of the given length followed by the end-of-turn pause. */
    say(seconds: number) {
      this.options.onSpeechStart();
      this.options.onSpeechEnd(new Float32Array(Math.round(16000 * seconds)));
    }
  }
  return { FakeVad, vads: [] as InstanceType<typeof FakeVad>[], startError: null as unknown };
});

vi.mock("@/features/voice/vad", () => ({
  MIN_SPEECH_MS: 400,
  createMicVad: vi.fn(async (options: VadOptions) => {
    const vad = new fake.FakeVad(options);
    fake.vads.push(vad);
    return vad;
  }),
}));

const closeContext = vi.fn(async () => undefined);

beforeEach(() => {
  fake.vads = [];
  fake.startError = null;
  window.localStorage.setItem("hanashi.recording-notice-v1", "1");
  // Slice 1/2 behaviour (half-duplex); barge-in tests turn it on.
  window.localStorage.setItem("hanashi.barge-in", "0");
  vi.stubGlobal(
    "AudioContext",
    class {
      close = closeContext;
    },
  );
  vi.stubGlobal("AudioWorkletNode", class {});
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: vi.fn(), enumerateDevices: vi.fn(async () => []) },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  closeContext.mockClear();
});

const voiceTurn = (o: Record<string, unknown> = {}) =>
  turn({
    input_mode: "voice",
    text: null,
    revision_no: null,
    confirmed: false,
    stage: "transcribing",
    ...o,
  });

const accepted = {
  status: 202,
  body: { turn: voiceTurn({ status: "processing" }), reply: null, done: false, poll_after_ms: 10 },
};

function events(done: boolean) {
  return {
    status: 200,
    body: done
      ? {
          turn: voiceTurn({ status: "completed", stage: null, text: "メニューをください。" }),
          reply: reply(),
          done: true,
          poll_after_ms: null,
        }
      : { turn: voiceTurn({ status: "processing" }), reply: null, done: false, poll_after_ms: 50 },
  };
}

const vad = () => fake.vads.at(-1)!;
const status = () =>
  screen.getByText(
    /Listening|Hearing|Thinking|Speaking|Sending|muted|Transcribing|Preparing|Start the conversation/,
    { selector: "p[role=status]" },
  );

async function startConversation(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Start conversation" }));
  await waitFor(() => expect(vad().listening).toBe(true));
}

describe("hands-free conversation", () => {
  it("shows the recording notice before first use", async () => {
    window.localStorage.clear();
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Start conversation" }));
    expect(screen.getByRole("note")).toHaveTextContent("Before your first recording");
    expect(fake.vads).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Continue and start" }));
    await waitFor(() => expect(vad().listening).toBe(true));
    expect(window.localStorage.getItem("hanashi.recording-notice-v1")).toBe("1");
  });

  it("sends each utterance without a button and keeps the mic closed until the reply has played", async () => {
    let polls = 0;
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [VOICE]: () => accepted,
      [EVENTS]: () => events(++polls > 2),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);
    expect(status()).toHaveTextContent("Listening — speak when you're ready.");

    act(() => vad().say(1.5));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    const post = calls.find((c) => c.method === "POST")!;
    const body = post.body as { client_turn_id: string; audio: UploadedFile };
    expect(body.audio.type).toBe("audio/wav");
    expect(post.headers.get("Idempotency-Key")).toMatch(/[0-9a-f-]{36}/);
    expect(body.client_turn_id).toMatch(/[0-9a-f-]{36}/);

    // Released while the turn is processed (after the upload was accepted)...
    expect(
      await screen.findByText("Transcribing your speech…", { selector: "p[role=status]" }),
    ).toBeInTheDocument();
    expect(vad().listening).toBe(false);
    // ...and while the reply plays.
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    await waitFor(() => expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalledTimes(1));
    expect(status()).toHaveTextContent("Speaking");
    expect(vad().listening).toBe(false);

    fireEvent.ended(screen.getByLabelText("AI reply audio, turn 2"));
    await waitFor(() => expect(vad().listening).toBe(true));
    expect(status()).toHaveTextContent("Listening");
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  describe("thinking cue", () => {
    /** An audio context that can play the cue; records each note's frequency. */
    function cueContext() {
      const notes: number[] = [];
      const ramp = () => {};
      vi.stubGlobal(
        "AudioContext",
        class {
          state = "running";
          currentTime = 0;
          destination = {};
          close = closeContext;
          async resume() {}
          createGain() {
            return {
              gain: { value: 1, setValueAtTime: ramp, linearRampToValueAtTime: ramp },
              connect: () => {},
            };
          }
          createOscillator() {
            const osc = {
              type: "",
              frequency: { value: 0 },
              connect: () => {},
              start: () => notes.push(osc.frequency.value),
              stop: () => {},
            };
            return osc;
          }
        },
      );
      return notes;
    }

    async function waitForSlowReply(user: ReturnType<typeof userEvent.setup>) {
      mockApi({
        [LIST]: () => ({ status: 200, body: { items: [] } }),
        [VOICE]: () => accepted,
        [EVENTS]: () => events(false), // the reply never arrives in this test
      });
      render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
      await startConversation(user);
      act(() => vad().say(1.5));
      expect(await screen.findByRole("img", { name: "Thinking of a reply…" })).toBeInTheDocument();
    }

    it("shows dots and plays a soft sound when the reply is slow to start", async () => {
      const notes = cueContext();
      await waitForSlowReply(userEvent.setup());
      expect(notes).toHaveLength(0); // not at once: most replies start sooner
      await waitFor(() => expect(notes).toHaveLength(2), { timeout: 3000 });
      expect(vad().listening).toBe(false); // the cue is never heard as the learner
    });

    it("stays silent when the learner switched the sound off", async () => {
      const notes = cueContext();
      const user = userEvent.setup();
      mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
      const { unmount } = render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
      await user.click(
        await screen.findByRole("checkbox", { name: "Play a soft sound while the AI is thinking" }),
      );
      expect(window.localStorage.getItem("hanashi.thinking-sound")).toBe("0");
      unmount();
      await waitForSlowReply(user);
      await act(() => new Promise((resolve) => setTimeout(resolve, 1800)));
      expect(notes).toHaveLength(0);
      window.localStorage.removeItem("hanashi.thinking-sound");
    });
  });

  it("streams the reply: speaks sentence by sentence and reopens the mic after the last one", async () => {
    const sources: { onended: (() => void) | null; stopped: boolean }[] = [];
    vi.stubGlobal(
      "AudioContext",
      class {
        state = "running";
        currentTime = 0;
        destination = {};
        createGain = () => ({ gain: { value: 1, setTargetAtTime() {} }, connect() {} });
        close = closeContext;
        resume = async () => {};
        decodeAudioData = async () => ({ duration: 1 });
        createBufferSource() {
          const source = {
            onended: null,
            stopped: false,
            connect() {},
            start() {},
            stop() {
              this.stopped = true;
            },
          };
          sources.push(source);
          return source;
        }
      },
    );
    const streams: { emit: (type: string, data: unknown) => void }[] = [];
    vi.stubGlobal(
      "EventSource",
      class {
        static CLOSED = 2;
        readyState = 1;
        listeners: Record<string, ((e: MessageEvent) => void)[]> = {};
        constructor() {
          streams.push({
            emit: (type, data) =>
              act(() =>
                this.listeners[type]?.forEach((fn) =>
                  fn(new MessageEvent(type, { data: JSON.stringify(data) })),
                ),
              ),
          });
        }
        addEventListener(type: string, fn: (e: MessageEvent) => void) {
          (this.listeners[type] ??= []).push(fn);
        }
        close() {
          this.readyState = 2;
        }
      },
    );
    const RID = "33333333-3333-4333-8333-333333333333";
    const chunk = (seq: number) => ({
      reply_id: RID,
      seq,
      text: `文${seq}。`,
      status: "ready",
      url: `/api/v1/turns/${RID}/chunks/${seq}/audio`,
      duration_ms: 1000,
    });
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [VOICE]: () => accepted,
      [`GET /api/v1/turns/${RID}/chunks/0/audio`]: () => ({ status: 200, body: "a" }),
      [`GET /api/v1/turns/${RID}/chunks/1/audio`]: () => ({ status: 200, body: "b" }),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);
    act(() => vad().say(1.5));
    await waitFor(() => expect(streams).toHaveLength(1));
    const live = streams[0]!;

    live.emit("chunk", chunk(0));
    await waitFor(() => expect(sources).toHaveLength(1)); // first sentence plays mid-stream
    live.emit("chunk", chunk(1));
    live.emit("done", {
      turn: voiceTurn({ status: "completed", stage: null, text: "メニューをください。" }),
      reply: reply({ text: "文0。文1。" }),
      chunks: [chunk(0), chunk(1)],
      done: true,
      poll_after_ms: null,
    });
    await waitFor(() => expect(sources).toHaveLength(2));
    // The reply is complete, but its sentences are still playing: nothing is listened to, but
    // the device stays open, so a Bluetooth headset does not switch modes mid-reply (ADR 005).
    expect(status()).toHaveTextContent("Speaking");
    expect(vad().listening).toBe(false);
    expect(vad().micOpen).toBe(true);
    expect(vad().pause).not.toHaveBeenCalledWith({ release: true });
    expect(window.HTMLMediaElement.prototype.play).not.toHaveBeenCalled();

    act(() => sources[0]!.onended?.());
    expect(vad().listening).toBe(false);
    act(() => sources[1]!.onended?.());
    await waitFor(() => expect(vad().listening).toBe(true));

    // Ending the conversation silences the AI at once (next turn, mid-reply).
    act(() => vad().say(1.5));
    await waitFor(() => expect(streams).toHaveLength(2));
    streams[1]!.emit("chunk", chunk(0));
    await waitFor(() => expect(sources).toHaveLength(3));
    await user.click(screen.getByRole("button", { name: "Stop conversation" }));
    await waitFor(() => expect(sources[2]!.stopped).toBe(true));
  });

  describe("barge-in", () => {
    const RID = "33333333-3333-4333-8333-333333333333";
    type Source = { onended: (() => void) | null; stopped: boolean };

    /** Fake Web Audio and EventSource: sentences "play" until the test ends them. */
    function liveAudio() {
      const live = {
        sources: [] as Source[],
        gains: [] as { value: number }[],
        contexts: [] as { currentTime: number }[],
        streams: [] as { emit: (type: string, data: unknown) => void }[],
      };
      vi.stubGlobal(
        "AudioContext",
        class {
          state = "running";
          currentTime = 0;
          destination = {};
          close = closeContext;
          resume = async () => {};
          decodeAudioData = async () => ({ duration: 1 });
          constructor() {
            live.contexts.push(this);
          }
          createGain() {
            const gain = {
              value: 1,
              setTargetAtTime(v: number) {
                gain.value = v;
              },
            };
            live.gains.push(gain);
            return { gain, connect() {} };
          }
          createBufferSource() {
            const source = {
              onended: null,
              stopped: false,
              connect() {},
              start() {},
              stop() {
                this.stopped = true;
              },
            };
            live.sources.push(source);
            return source;
          }
        },
      );
      vi.stubGlobal(
        "EventSource",
        class {
          static CLOSED = 2;
          readyState = 1;
          listeners: Record<string, ((e: MessageEvent) => void)[]> = {};
          constructor() {
            live.streams.push({
              emit: (type, data) =>
                act(() =>
                  this.listeners[type]?.forEach((fn) =>
                    fn(new MessageEvent(type, { data: JSON.stringify(data) })),
                  ),
                ),
            });
          }
          addEventListener(type: string, fn: (e: MessageEvent) => void) {
            (this.listeners[type] ??= []).push(fn);
          }
          close() {
            this.readyState = 2;
          }
        },
      );
      return live;
    }

    const chunk = (seq: number) => ({
      reply_id: RID,
      seq,
      text: `文${seq}。`,
      status: "ready",
      url: `/api/v1/turns/${RID}/chunks/${seq}/audio`,
      duration_ms: 1000,
    });
    const streamingReply = reply({
      status: "processing",
      text: "文0。文1。",
      audio: { ...(reply().audio as unknown as object), status: "pending", url: null },
    });

    async function aiSpeaking(live: ReturnType<typeof liveAudio>, calls: { method: string }[]) {
      const user = userEvent.setup();
      render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
      await startConversation(user);
      act(() => vad().say(1.5));
      await waitFor(() => expect(live.streams).toHaveLength(1));
      live.streams[0]!.emit("turn", voiceTurn({ status: "processing", stage: "replying" }));
      live.streams[0]!.emit("reply", streamingReply);
      live.streams[0]!.emit("chunk", chunk(0));
      live.streams[0]!.emit("chunk", chunk(1));
      await waitFor(() => expect(live.sources).toHaveLength(2));
      expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
      return user;
    }

    it("lets the learner talk over the AI: ducks, stops it, records what was heard, sends the words", async () => {
      window.localStorage.setItem("hanashi.barge-in", "1");
      const live = liveAudio();
      let answered = false;
      let uploads = 0;
      const calls = mockApi({
        [LIST]: () => ({ status: 200, body: { items: [] } }),
        [VOICE]: () =>
          ++uploads === 1
            ? accepted
            : {
                status: 202,
                body: {
                  turn: voiceTurn({
                    id: "55555555-5555-4555-8555-555555555555",
                    sequence_no: 3,
                    status: "processing",
                  }),
                  reply: null,
                  done: false,
                  poll_after_ms: 10,
                },
              },
        [`GET /api/v1/turns/${RID}/chunks/0/audio`]: () => ({ status: 200, body: "a" }),
        [`GET /api/v1/turns/${RID}/chunks/1/audio`]: () => ({ status: 200, body: "b" }),
        [`POST /api/v1/turns/${RID}/interrupt`]: () => {
          answered = true;
          return {
            status: 200,
            body: {
              turn: voiceTurn({ status: "completed", stage: null, text: "メニューをください。" }),
              reply: {
                ...streamingReply,
                interruption: { heard_chunks: 1, heard_text: "文0。" },
              },
              chunks: [chunk(0), chunk(1)],
              done: false,
              poll_after_ms: 100,
            },
          };
        },
      });
      await aiSpeaking(live, calls);

      // The mic stays open while the AI speaks, with stricter detection.
      await waitFor(() => expect(vad().listening).toBe(true));
      expect(vad().strict).toBe(true);
      expect(status()).toHaveTextContent("Speaking… talk to interrupt.");

      // The first sentence is playing, the second not yet.
      live.contexts[0]!.currentTime = 0.5;
      act(() => vad().maybe());
      expect(live.gains[0]!.value).toBe(0.25);
      expect(live.sources.every((s) => !s.stopped)).toBe(true);

      act(() => vad().confirm());
      expect(live.sources.every((s) => s.stopped)).toBe(true);
      await waitFor(() => expect(answered).toBe(true));
      const interrupt = calls.find((c) => c.path.endsWith("/interrupt"))!;
      expect(interrupt.body).toEqual({ heard_chunks: 1 });
      expect(vad().listening).toBe(true); // still hearing the learner

      act(() => vad().end(1.4));
      await waitFor(() =>
        expect(calls.filter((c) => c.path.endsWith("/turns/voice"))).toHaveLength(2),
      );
      const order = calls.map((c) => c.path).filter((p) => /interrupt|turns\/voice/.test(p));
      expect(order.slice(-2)).toEqual([`/api/v1/turns/${RID}/interrupt`, VOICE.split(" ")[1]]);

      // The transcript shows what was heard and marks the rest.
      expect(
        screen.getByText("You interrupted here; the faded part was not heard."),
      ).toBeInTheDocument();
      expect(document.querySelector(".unheard")).toHaveTextContent("文1。");
    });

    it("a false start only ducks the AI for a moment", async () => {
      window.localStorage.setItem("hanashi.barge-in", "1");
      const live = liveAudio();
      const calls = mockApi({
        [LIST]: () => ({ status: 200, body: { items: [] } }),
        [VOICE]: () => accepted,
        [`GET /api/v1/turns/${RID}/chunks/0/audio`]: () => ({ status: 200, body: "a" }),
        [`GET /api/v1/turns/${RID}/chunks/1/audio`]: () => ({ status: 200, body: "b" }),
      });
      await aiSpeaking(live, calls);
      await waitFor(() => expect(vad().listening).toBe(true));
      act(() => vad().maybe());
      expect(live.gains[0]!.value).toBe(0.25);
      act(() => vad().options.onMisfire());
      expect(live.gains[0]!.value).toBe(1);
      expect(live.sources.some((s) => s.stopped)).toBe(false);
      expect(calls.some((c) => c.path.endsWith("/interrupt"))).toBe(false);
    });

    it("with barge-in off the mic stays released while the AI speaks", async () => {
      const live = liveAudio();
      const calls = mockApi({
        [LIST]: () => ({ status: 200, body: { items: [] } }),
        [VOICE]: () => accepted,
        [`GET /api/v1/turns/${RID}/chunks/0/audio`]: () => ({ status: 200, body: "a" }),
        [`GET /api/v1/turns/${RID}/chunks/1/audio`]: () => ({ status: 200, body: "b" }),
      });
      const user = await aiSpeaking(live, calls);
      expect(vad().listening).toBe(false);
      expect(status()).toHaveTextContent("Speaking… the microphone reopens");

      await user.click(
        screen.getByRole("checkbox", { name: "Let me interrupt the AI by speaking" }),
      );
      expect(window.localStorage.getItem("hanashi.barge-in")).toBe("1");
      await waitFor(() => expect(vad().listening).toBe(true));
    });
  });

  it("reopens the mic when the browser blocks autoplay", async () => {
    vi.mocked(window.HTMLMediaElement.prototype.play).mockRejectedValueOnce(
      new DOMException("blocked", "NotAllowedError"),
    );
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [VOICE]: () => accepted,
      [EVENTS]: () => events(true),
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);
    act(() => vad().say(1));
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    await waitFor(() => expect(vad().listening).toBe(true));
  });

  it("does not send a turn longer than the limit", async () => {
    const calls = mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);
    act(() => vad().say(61));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "longer than 60 seconds and was not sent",
    );
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    expect(vad().listening).toBe(true);
  });

  it("stops on Esc, but not when Esc closed something else on the page", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);
    // In the app React's own listener is on the document, so stopPropagation is not enough.
    const closeMenu = (event: Event) => event.preventDefault();
    document.addEventListener("keydown", closeMenu, { capture: true });
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: "Stop conversation" })).toBeInTheDocument();
    document.removeEventListener("keydown", closeMenu, { capture: true });
    await user.keyboard("{Escape}");
    expect(await screen.findByRole("button", { name: "Start conversation" })).toBeEnabled();
  });

  it("mute releases the mic; ending the conversation destroys the detector", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);

    await user.click(screen.getByRole("button", { name: "Mute" }));
    await waitFor(() => expect(vad().listening).toBe(false));
    expect(vad().micOpen).toBe(false);
    expect(screen.getByRole("button", { name: "Unmute" })).toHaveAttribute("aria-pressed", "true");
    expect(status()).toHaveTextContent("Microphone muted");

    await user.click(screen.getByRole("button", { name: "Unmute" }));
    await waitFor(() => expect(vad().listening).toBe(true));

    await user.click(screen.getByRole("button", { name: "Stop conversation" }));
    await waitFor(() => expect(vad().destroyed).toBe(true));
    expect(vad().micOpen).toBe(false);
    expect(closeContext).toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Start conversation" })).toBeEnabled();
  });

  it("Esc ends the conversation", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(vad().destroyed).toBe(true));
  });

  it("applies and remembers the end-of-turn pause", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    const select = await screen.findByRole("combobox", { name: "End my turn after a pause of" });
    expect(select).toHaveValue("1200");
    await startConversation(user);
    expect(vad().pauseMs).toBe(1200);
    await user.selectOptions(select, "2000");
    expect(vad().setPauseMs).toHaveBeenCalledWith(2000);
    expect(window.localStorage.getItem("hanashi.pause-ms")).toBe("2000");
  });

  it.each([
    ["NotAllowedError", "Microphone access was denied"],
    ["NotFoundError", "No microphone was found"],
  ])("explains %s and returns to the start state", async (name, message) => {
    fake.startError = new DOMException("no", name);
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Start conversation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    await waitFor(() => expect(vad().destroyed).toBe(true));
    expect(screen.getByRole("button", { name: "Start conversation" })).toBeEnabled();

    fake.startError = null; // permission granted on the next attempt
    await user.click(screen.getByRole("button", { name: "Start conversation" }));
    await waitFor(() => expect(vad().listening).toBe(true));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("reports browsers that cannot run the detector", async () => {
    vi.stubGlobal("AudioWorkletNode", undefined);
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Start conversation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This browser cannot record audio");
  });

  it("switching to push-to-talk ends hands-free", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await startConversation(user);
    await user.click(screen.getByRole("button", { name: "Use push-to-talk instead" }));
    await waitFor(() => expect(vad().destroyed).toBe(true));
    expect(screen.getByRole("button", { name: "Record" })).toBeInTheDocument();
    expect(window.localStorage.getItem("hanashi.input-mode")).toBe("push-to-talk");
  });
});

describe("encodeWav", () => {
  it("writes a 16-bit mono PCM header and clamps samples", async () => {
    const blob = encodeWav(new Float32Array([0, 1, -1, 2]), 16000);
    const view = new DataView(await blob.arrayBuffer());
    const text = (o: number) => String.fromCharCode(...new Uint8Array(view.buffer, o, 4));
    expect(blob.type).toBe("audio/wav");
    expect([text(0), text(8), text(12), text(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
    expect(view.getUint16(22, true)).toBe(1); // mono
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint16(34, true)).toBe(16);
    expect(view.getUint32(40, true)).toBe(8);
    expect([1, 2, 3, 4].map((i) => view.getInt16(42 + i * 2, true))).toEqual([
      0, 32767, -32768, 32767,
    ]);
  });
});

describe("partner wrap-up (ADR 009)", () => {
  function Panel({ wrapUp }: { wrapUp: boolean }) {
    const [turns, setTurns] = useState<Turn[] | null>(null);
    const link: WorkspaceLink = {
      turns,
      setTurns,
      furigana: false,
      setFurigana: () => {},
      selectedTurnId: null,
      onOpenFeedback: () => {},
      feedbackLabel: () => "Feedback",
      wrapUp: wrapUp ? { onEnd: () => {}, onKeepTalking: () => {}, busy: false } : null,
    };
    return <ConversationPanel sessionId={SID} sessionStatus="active" workspace={link} />;
  }

  it("holds listening while the offer is open and resumes after", async () => {
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    const user = userEvent.setup();
    const { rerender } = render(<Panel wrapUp={false} />);
    await startConversation(user);
    rerender(<Panel wrapUp />);
    expect(screen.getByRole("region", { name: "Conversation finished" })).toBeInTheDocument();
    await waitFor(() => expect(vad().listening).toBe(false));
    rerender(<Panel wrapUp={false} />);
    await waitFor(() => expect(vad().listening).toBe(true));
    expect(screen.queryByRole("region", { name: "Conversation finished" })).not.toBeInTheDocument();
  });
});
