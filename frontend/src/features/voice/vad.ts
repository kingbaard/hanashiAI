/**
 * Browser voice activity detection (ADR 005): Silero VAD v5 via @ricky0123/vad-web, with its
 * model, worklet and ONNX Runtime files served by this app from /vad/ (copied at build time by
 * scripts/copy-vad-assets.mjs). Audio is analysed locally; only detected utterances are sent.
 *
 * Kept behind this small interface so the UI can be tested without WebAssembly or a microphone.
 */
export type VadOptions = {
  /** Created in the user's click handler so browsers let it run. Owned and closed by the caller. */
  audioContext: AudioContext;
  deviceId: string;
  /** Silence that ends a turn. */
  pauseMs: number;
  /** Speech may have started (first frames above the threshold; not yet confirmed). */
  onSpeechMaybe?: () => void;
  /** Speech confirmed (at least MIN_SPEECH_MS of speech frames). */
  onSpeechStart: () => void;
  onMisfire: () => void;
  /** 16 kHz mono samples of one utterance, including a short lead-in before speech onset. */
  onSpeechEnd: (audio: Float32Array) => void;
};

export interface Vad {
  /** Opens the microphone if it is not open (asks permission the first time) and listens. */
  start(): Promise<void>;
  /**
   * Stops listening; speech in progress is discarded. With `release` the microphone is also
   * closed; without it the device stays open but nothing is analysed or recorded. Keeping it open
   * between turns matters for Bluetooth headsets: opening and closing their microphone switches
   * the headset between headset and music modes, and each switch drops a second or two of the
   * reply being played (ADR 005 amendment, 2026-12-07).
   */
  pause(options?: { release?: boolean }): Promise<void>;
  /** Stops listening and releases the microphone and the detector. */
  destroy(): Promise<void>;
  setPauseMs(ms: number): void;
  /** Stricter detection while the AI is speaking, so its echo is less likely to count. */
  setStrict(strict: boolean): void;
}

/** Discards blips shorter than this (also keeps uploads above the server's MIN_TURN_MS). */
export const MIN_SPEECH_MS = 400;
const LEAD_IN_MS = 800;
/** Silero speech-probability thresholds: library defaults, and stricter while the AI speaks. */
const NORMAL = { positiveSpeechThreshold: 0.3, negativeSpeechThreshold: 0.25 };
const STRICT = { positiveSpeechThreshold: 0.6, negativeSpeechThreshold: 0.45 };

export async function createMicVad(options: VadOptions): Promise<Vad> {
  const { MicVAD } = await import("@ricky0123/vad-web");
  let stream: MediaStream | null = null;
  let releaseOnPause = false;
  const live = (s: MediaStream | null): s is MediaStream =>
    s !== null && s.getAudioTracks().some((t) => t.readyState === "live");
  const releaseStream = () => {
    stream?.getTracks().forEach((t) => t.stop());
    stream = null;
  };
  const openStream = () =>
    navigator.mediaDevices.getUserMedia({
      audio: {
        ...(options.deviceId ? { deviceId: { exact: options.deviceId } } : {}),
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
  // The library releases the stream on every pause; here only an explicit release does.
  const getStream = async () => {
    if (!live(stream)) stream = await openStream();
    return stream;
  };
  const vad = await MicVAD.new({
    model: "v5",
    baseAssetPath: "/vad/",
    onnxWASMBasePath: "/vad/",
    startOnLoad: false,
    audioContext: options.audioContext,
    redemptionMs: options.pauseMs,
    minSpeechMs: MIN_SPEECH_MS,
    preSpeechPadMs: LEAD_IN_MS,
    submitUserSpeechOnPause: false,
    getStream,
    resumeStream: getStream,
    pauseStream: async () => {
      if (releaseOnPause) releaseStream();
    },
    ...NORMAL,
    onSpeechStart: () => options.onSpeechMaybe?.(),
    onSpeechRealStart: options.onSpeechStart,
    onVADMisfire: options.onMisfire,
    onSpeechEnd: options.onSpeechEnd,
  });
  return {
    start: () => vad.start(),
    pause: async ({ release = false } = {}) => {
      releaseOnPause = release;
      try {
        await vad.pause(); // no-op if already paused
      } finally {
        releaseOnPause = false;
      }
      if (release) releaseStream(); // also when the detector was already paused
    },
    destroy: async () => {
      // Throws if the microphone was never opened (e.g. permission denied); nothing to release then.
      await vad.destroy().catch(() => undefined);
      releaseStream();
    },
    setPauseMs: (ms) => vad.setOptions({ redemptionMs: ms }),
    setStrict: (strict) => vad.setOptions(strict ? STRICT : NORMAL),
  };
}
