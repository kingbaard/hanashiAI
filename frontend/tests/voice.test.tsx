import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { ConversationPanel } from "@/features/conversation/ConversationPanel";
import { mockApi, reply, turn, type UploadedFile } from "./apiMock";

const SID = "11111111-1111-4111-8111-111111111111";
const TID = "22222222-2222-4222-8222-222222222222";
const RID = "33333333-3333-4333-8333-333333333333";
const LIST = `GET /api/v1/sessions/${SID}/turns`;
const VOICE = `POST /api/v1/sessions/${SID}/turns/voice`;
const EVENTS = `GET /api/v1/turns/${TID}/events`;

const voiceTurn = (o: Record<string, unknown> = {}) =>
  turn({
    input_mode: "voice",
    text: null,
    revision_no: null,
    confirmed: false, // what the API reports once speech recognition has produced text
    stage: "transcribing",
    audio: {
      status: "ready",
      url: `/api/v1/turns/${TID}/audio`,
      mime_type: "audio/webm",
      duration_ms: 1500,
      voice: null,
      credit: null,
      model: null,
      error: null,
    },
    ...o,
  });

const doneEvents = {
  status: 200,
  body: {
    turn: voiceTurn({
      status: "completed",
      stage: null,
      text: "メニューをください。",
      revision_no: 1,
    }),
    reply: reply(),
    done: true,
    poll_after_ms: null,
  },
};

class FakeRecorder {
  static instances: FakeRecorder[] = [];
  static isTypeSupported = (type: string) => type === "audio/webm;codecs=opus";
  state = "inactive";
  mimeType: string;
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(
    public stream: MediaStream,
    options: { mimeType: string },
  ) {
    this.mimeType = options.mimeType;
    FakeRecorder.instances.push(this);
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["opus-bytes"], { type: this.mimeType }) });
    this.onstop?.();
  }
}

let track: { stop: ReturnType<typeof vi.fn> };
let getUserMedia: ReturnType<typeof vi.fn>;

beforeEach(() => {
  window.localStorage.setItem("hanashi.input-mode", "push-to-talk");
  FakeRecorder.instances = [];
  track = { stop: vi.fn() };
  getUserMedia = vi.fn(async () => ({ getTracks: () => [track] }));
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia,
      enumerateDevices: vi.fn(async () => [
        { kind: "audioinput", deviceId: "builtin", label: "Built-in microphone" },
        { kind: "audioinput", deviceId: "usb", label: "USB headset" },
        { kind: "audiooutput", deviceId: "spk", label: "Speakers" },
      ]),
    },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("voice turns", () => {
  it("notifies once, records, uploads with idempotency ids and plays the spoken reply", async () => {
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [VOICE]: () => ({
        status: 202,
        body: { turn: voiceTurn(), reply: null, done: false, poll_after_ms: 10 },
      }),
      [EVENTS]: () => doneEvents,
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);

    await user.click(await screen.findByRole("button", { name: "Record" }));
    expect(screen.getByRole("note")).toHaveTextContent("stored on this hanashiAI server");
    expect(getUserMedia).not.toHaveBeenCalled(); // nothing before the notice is acknowledged
    await user.click(screen.getByRole("button", { name: "Continue and record" }));

    const stop = await screen.findByRole("button", { name: "Stop and send" });
    expect(stop).toHaveAttribute("aria-pressed", "true");
    // The robot avatar listens while the learner records.
    expect(document.querySelector("[data-mood]")).toHaveAttribute("data-mood", "listening");
    expect(screen.getByText(/Recording\. Speak now/)).toHaveAttribute("role", "status");
    await user.click(stop);

    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(track.stop).toHaveBeenCalled(); // mic released
    const post = calls.find((c) => c.method === "POST")!;
    const body = post.body as { client_turn_id: string; audio: UploadedFile };
    expect(body.client_turn_id).toMatch(/^[0-9a-f-]{36}$/);
    // Vitest's jsdom->Node Request conversion drops the file name and bytes, so only the part's
    // type is checked here; upload bytes are covered by backend tests with real Opus files.
    expect(body.audio.type).toBe("audio/webm;codecs=opus");
    expect(post.headers.get("Idempotency-Key")).toBeTruthy();

    const replyAudio = screen.getByLabelText("AI reply audio, turn 2");
    expect(replyAudio).toHaveAttribute("src", `/api/v1/turns/${RID}/audio`);
    expect(screen.getByText("Voice: VOICEVOX:冥鳴ひまり")).toBeInTheDocument();
    await waitFor(() => expect(window.HTMLMediaElement.prototype.play).toHaveBeenCalled());
    expect(screen.getByLabelText("Your recording, turn 1")).toHaveAttribute(
      "src",
      `/api/v1/turns/${TID}/audio`,
    );
    expect(screen.getByText(/transcript \(speech recognition, unconfirmed\)/)).toBeInTheDocument();

    // The notice is not shown again.
    await user.click(screen.getByRole("button", { name: "Record" }));
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(getUserMedia).toHaveBeenCalledTimes(2);
  });

  it("explains a denied permission and recovers when it is granted", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    getUserMedia.mockRejectedValueOnce(new DOMException("denied", "NotAllowedError"));
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Record" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Microphone access was denied/);

    await user.click(screen.getByRole("button", { name: "Record" }));
    expect(await screen.findByRole("button", { name: "Stop and send" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    [new DOMException("none", "NotFoundError"), /No microphone was found/],
    [new DOMException("busy", "NotReadableError"), /could not be started/],
  ])("explains microphone failure %#", async (error, message) => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    getUserMedia.mockRejectedValueOnce(error);
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Record" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("reports browsers without MediaRecorder", async () => {
    vi.stubGlobal("MediaRecorder", undefined);
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Record" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/cannot record audio/);
    expect(getUserMedia).not.toHaveBeenCalled();
  });

  it("Esc cancels a recording without uploading", async () => {
    const calls = mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Record" }));
    await screen.findByRole("button", { name: "Stop and send" });
    await user.keyboard("{Escape}");
    expect(await screen.findByRole("button", { name: "Record" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByText("Recording cancelled.")).toBeInTheDocument();
    expect(track.stop).toHaveBeenCalled();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("offers microphone choice after permission and uses the selected device", async () => {
    mockApi({ [LIST]: () => ({ status: 200, body: { items: [] } }) });
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Record" }));
    await user.click(await screen.findByRole("button", { name: "Cancel" }));
    await user.selectOptions(await screen.findByLabelText("Microphone"), "USB headset");
    await user.click(screen.getByRole("button", { name: "Record" }));
    await screen.findByRole("button", { name: "Stop and send" });
    expect(getUserMedia).toHaveBeenLastCalledWith({
      audio: expect.objectContaining({ deviceId: { exact: "usb" } }),
    });
  });

  it("keeps a recording whose upload failed and resends it with the same ids", async () => {
    let attempts = 0;
    const calls = mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [VOICE]: () => {
        attempts += 1;
        if (attempts <= 3) throw new TypeError("offline");
        return {
          status: 202,
          body: { turn: voiceTurn(), reply: null, done: false, poll_after_ms: 10 },
        };
      },
      [EVENTS]: () => doneEvents,
    });
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("button", { name: "Record" }));
    await user.click(await screen.findByRole("button", { name: "Stop and send" }));
    const resend = await screen.findByRole(
      "button",
      { name: "Retry sending the recording" },
      { timeout: 6000 },
    );
    expect(screen.getByRole("alert")).toHaveTextContent(/not confirmed/);
    await user.click(resend);
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();

    const posts = calls.filter((c) => c.method === "POST");
    expect(posts).toHaveLength(4);
    const ids = posts.map((p) => (p.body as { client_turn_id: string }).client_turn_id);
    expect(new Set(ids).size).toBe(1);
    expect(new Set(posts.map((p) => p.headers.get("Idempotency-Key"))).size).toBe(1);
  }, 10_000);

  it("retries a failed turn and shows the reply", async () => {
    const calls = mockApi({
      [LIST]: () => ({
        status: 200,
        body: {
          items: [
            voiceTurn({
              status: "failed",
              stage: null,
              retryable: true,
              error: {
                code: "unavailable",
                message: "Speech recognition is unavailable. Is its server running?",
                stage: "asr",
              },
            }),
          ],
        },
      }),
      [`POST /api/v1/turns/${TID}/retry`]: () => ({
        status: 200,
        body: {
          turn: voiceTurn({ status: "queued" }),
          reply: null,
          done: false,
          poll_after_ms: 10,
        },
      }),
      [EVENTS]: () => doneEvents,
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    expect(await screen.findByText(/Speech recognition is unavailable/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/retry"))).toBe(true);
  });

  it("shows the transcribing stage and retries failed speech only", async () => {
    const audioFailed = {
      status: "failed",
      url: null,
      mime_type: null,
      duration_ms: null,
      voice: null,
      credit: null,
      model: null,
      error: { code: "unavailable", message: "Speech synthesis is unavailable.", stage: "tts" },
    };
    const failedAudio = reply({ retryable: true, audio: audioFailed });
    const calls = mockApi({
      [LIST]: () => ({
        status: 200,
        body: { items: [voiceTurn({ status: "completed", text: "はい" }), failedAudio] },
      }),
      [`POST /api/v1/turns/${RID}/retry`]: () => ({
        status: 200,
        body: {
          turn: voiceTurn({ status: "completed", text: "はい" }),
          reply: reply({
            audio: { ...audioFailed, status: "pending", error: null },
          }),
          done: false,
          poll_after_ms: 10,
        },
      }),
      [EVENTS]: () => doneEvents,
    });
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    expect(await screen.findByText(/Speech synthesis is unavailable/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry speech" }));
    expect(await screen.findByLabelText("AI reply audio, turn 2")).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([
      `/api/v1/turns/${RID}/retry`,
    ]);
  });

  it("resumes a pending turn after reload without autoplaying", async () => {
    let polls = 0;
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [voiceTurn({ status: "processing" })] } }),
      [EVENTS]: () =>
        ++polls > 2
          ? doneEvents
          : {
              status: 200,
              body: {
                turn: voiceTurn({ status: "processing" }),
                reply: null,
                done: false,
                poll_after_ms: 200,
              },
            },
    });
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    expect(await screen.findByText("Transcribing your speech…")).toBeInTheDocument();
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(window.HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });

  it("does not autoplay a live reply when the learner turned it off", async () => {
    mockApi({
      [LIST]: () => ({ status: 200, body: { items: [] } }),
      [VOICE]: () => ({
        status: 202,
        body: { turn: voiceTurn(), reply: null, done: false, poll_after_ms: 10 },
      }),
      [EVENTS]: () => doneEvents,
    });
    window.localStorage.setItem("hanashi.recording-notice-v1", "1");
    const user = userEvent.setup();
    render(<ConversationPanel sessionId={SID} sessionStatus="active" />);
    await user.click(await screen.findByRole("checkbox", { name: "Play replies automatically" }));
    await user.click(screen.getByRole("button", { name: "Record" }));
    await user.click(await screen.findByRole("button", { name: "Stop and send" }));
    expect(await screen.findByText("はい、どうぞ。")).toBeInTheDocument();
    expect(window.HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
    expect(window.localStorage.getItem("hanashi.autoplay-replies")).toBe("0");
  });
});
