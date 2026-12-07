import { createMicVad } from "@/features/voice/vad";

/** The real wrapper around vad-web, with the library mocked: how the microphone stream is kept
 * open between turns and released only on request (ADR 005 amendment, 2026-12-07). */
type LibOptions = {
  getStream: () => Promise<MediaStream>;
  resumeStream: (s: MediaStream) => Promise<MediaStream>;
  pauseStream: (s: MediaStream) => Promise<void>;
};

const lib = vi.hoisted(() => ({ options: null as unknown, stream: null as unknown }));

vi.mock("@ricky0123/vad-web", () => ({
  MicVAD: {
    new: async (options: LibOptions) => {
      lib.options = options;
      let listening = false;
      return {
        start: async () => {
          if (listening) return;
          listening = true;
          lib.stream = lib.stream
            ? await options.resumeStream(lib.stream as MediaStream)
            : await options.getStream();
        },
        pause: async () => {
          if (!listening) return;
          listening = false;
          await options.pauseStream(lib.stream as MediaStream);
        },
        destroy: async () => {
          if (listening) {
            listening = false;
            await options.pauseStream(lib.stream as MediaStream);
          }
        },
        setOptions: () => {},
      };
    },
  },
}));

function fakeStream() {
  const track = { readyState: "live", stop: vi.fn(() => (track.readyState = "ended")) };
  return {
    track,
    stream: { getTracks: () => [track], getAudioTracks: () => [track] } as unknown as MediaStream,
  };
}

describe("createMicVad microphone stream", () => {
  let opened: ReturnType<typeof fakeStream>[];
  beforeEach(() => {
    lib.stream = null;
    opened = [];
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        getUserMedia: vi.fn(async () => {
          const s = fakeStream();
          opened.push(s);
          return s.stream;
        }),
      },
    });
  });

  const make = () =>
    createMicVad({
      audioContext: {} as AudioContext,
      deviceId: "",
      pauseMs: 1200,
      onSpeechStart: () => {},
      onMisfire: () => {},
      onSpeechEnd: () => {},
    });

  it("keeps the device open across pause and resume", async () => {
    const vad = await make();
    await vad.start();
    await vad.pause();
    await vad.start();
    await vad.pause();
    expect(opened).toHaveLength(1);
    expect(opened[0]!.track.stop).not.toHaveBeenCalled();
  });

  it("releases it when asked, and reopens on the next start", async () => {
    const vad = await make();
    await vad.start();
    await vad.pause({ release: true });
    expect(opened[0]!.track.stop).toHaveBeenCalled();
    await vad.start();
    expect(opened).toHaveLength(2);
  });

  it("releases it on destroy, even while paused", async () => {
    const vad = await make();
    await vad.start();
    await vad.pause();
    await vad.destroy();
    expect(opened[0]!.track.stop).toHaveBeenCalled();
  });

  it("releases it when muting after an earlier pause kept it open", async () => {
    const vad = await make();
    await vad.start();
    await vad.pause(); // AI answering
    await vad.pause({ release: true }); // then muted
    expect(opened[0]!.track.stop).toHaveBeenCalled();
  });
});
