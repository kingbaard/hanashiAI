/**
 * Plays a streamed reply sentence by sentence (ADR 005 slice 2): each chunk is fetched and
 * decoded as soon as it arrives and scheduled right after the previous one on one Web Audio
 * clock, so sentences join without gaps. One reply plays at a time; a chunk of another reply
 * stops the current one (a reply that was discarded and regenerated).
 *
 * The audio context must be created or resumed during a user gesture (autoplay policy), so
 * `unlock()` is called from the conversation's own click/key handlers.
 */

import { laughterAt } from "./laughter";

export type PlayableChunk = {
  reply_id: string;
  seq: number;
  url?: string | null;
  text?: string;
};

/** How long the partner is shown laughing. */
export const LAUGH_MS = 1600;

type Fetcher = (url: string) => Promise<ArrayBuffer>;

/** Small lead so the first sentence is not clipped while the context starts. */
const LEAD_S = 0.03;
/** Volume while the learner may be starting to talk over the reply (ADR 005 slice 3). */
export const DUCKED_VOLUME = 0.25;
const DUCK_TIME_CONSTANT_S = 0.03;
/** The thinking cue (ADR 005 slice 4): two soft rising notes, well below the voice's level. */
const CUE_NOTES_HZ = [523.25, 659.25];
const CUE_NOTE_S = 0.12;
const CUE_GAIN = 0.06;

function defaultContext(): AudioContext | null {
  if (typeof window === "undefined") return null;
  const Ctor =
    window.AudioContext ??
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  return Ctor ? new Ctor() : null;
}

async function defaultFetch(url: string): Promise<ArrayBuffer> {
  const response = await fetch(new URL(url, window.location.href).href);
  if (!response.ok) throw new Error(`audio ${response.status}`);
  return response.arrayBuffer();
}

export class ReplyPlayer {
  private ctx: AudioContext | null = null;
  private replyId: string | null = null;
  private generation = 0;
  private chain: Promise<void> = Promise.resolve();
  private loading = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private endAt = 0;
  private scheduled = 0;
  private busy = false;
  private gain: GainNode | null = null;
  private ducked = false;
  /** When each scheduled sentence starts, to tell how much of the reply has been heard. */
  private starts: { seq: number; at: number }[] = [];
  private laughTimers = new Set<ReturnType<typeof setTimeout>>();
  private laughEnd: ReturnType<typeof setTimeout> | null = null;

  constructor(
    private readonly onBusyChange: (busy: boolean) => void,
    private readonly createContext: () => AudioContext | null = defaultContext,
    private readonly fetchAudio: Fetcher = defaultFetch,
    private readonly onLaugh: (laughing: boolean) => void = () => {},
  ) {}

  /** Call from a user gesture. Safe to call repeatedly. */
  unlock(): void {
    if (!this.ctx) {
      try {
        this.ctx = this.createContext();
      } catch {
        this.ctx = null;
      }
    }
    if (this.ctx?.state === "suspended") void this.ctx.resume().catch(() => {});
  }

  /** True when chunks can be played (the context exists, i.e. a gesture unlocked it). */
  get ready(): boolean {
    return this.ctx !== null && this.ctx.state !== "closed";
  }

  get currentReply(): string | null {
    return this.replyId;
  }

  /** Whether this reply is being (or was) heard here: a sentence is scheduled or still loading.
   * False when every sentence failed to load, so the caller can play the full reply instead. */
  handles(replyId: string): boolean {
    return replyId === this.replyId && (this.scheduled > 0 || this.loading > 0);
  }

  /** Sentences of the current reply that have started playing (for barge-in). */
  heardChunks(): number {
    const now = this.ctx?.currentTime ?? 0;
    const started = this.starts.filter((s) => s.at <= now).map((s) => s.seq + 1);
    return started.length ? Math.max(...started) : 0;
  }

  /** Lower the volume while the learner may be starting to speak, or restore it. */
  duck(on: boolean): void {
    this.ducked = on;
    const ctx = this.ctx;
    if (!ctx || !this.gain) return;
    this.gain.gain.setTargetAtTime(on ? DUCKED_VOLUME : 1, ctx.currentTime, DUCK_TIME_CONSTANT_S);
  }

  /**
   * Queues one sentence. Chunks must be passed in order (the event stream sends them in order).
   * Returns false if it cannot play (not unlocked, or the chunk has no audio).
   */
  play(chunk: PlayableChunk): boolean {
    const ctx = this.ctx;
    if (!ctx || ctx.state === "closed" || !chunk.url) return false;
    if (chunk.reply_id !== this.replyId) {
      this.stop();
      this.replyId = chunk.reply_id;
    }
    const generation = this.generation;
    const decoded = this.fetchAudio(chunk.url).then((data) => ctx.decodeAudioData(data));
    decoded.catch(() => {}); // handled in the chain; avoid an unhandled rejection meanwhile
    this.loading++;
    this.update();
    this.chain = this.chain
      .then(async () => {
        const buffer = await decoded.catch(() => null); // a broken sentence is skipped
        if (buffer && generation === this.generation) this.schedule(ctx, buffer, chunk);
      })
      .finally(() => {
        if (generation !== this.generation) return;
        this.loading--;
        this.update();
      });
    return true;
  }

  /**
   * A short, quiet "still thinking" sound while the learner waits for a slow reply. Not played
   * while a reply is playing or before a user gesture unlocked the audio. Returns whether it played.
   */
  cue(): boolean {
    const ctx = this.ctx;
    if (!ctx || ctx.state !== "running" || this.busy) return false;
    const start = ctx.currentTime + LEAD_S;
    CUE_NOTES_HZ.forEach((hz, i) => {
      const at = start + i * CUE_NOTE_S;
      const osc = ctx.createOscillator();
      const env = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = hz;
      // Fade in and out so the notes do not click.
      env.gain.setValueAtTime(0, at);
      env.gain.linearRampToValueAtTime(CUE_GAIN, at + 0.02);
      env.gain.linearRampToValueAtTime(0, at + CUE_NOTE_S);
      osc.connect(env);
      env.connect(ctx.destination);
      osc.start(at);
      osc.stop(at + CUE_NOTE_S);
    });
    return true;
  }

  /** Stops playback at once and forgets queued sentences. */
  stop(): void {
    this.generation++;
    for (const source of this.sources) {
      source.onended = null;
      try {
        source.stop();
      } catch {
        // already stopped
      }
    }
    this.sources.clear();
    this.loading = 0;
    this.scheduled = 0;
    this.starts = [];
    for (const timer of this.laughTimers) clearTimeout(timer);
    this.laughTimers.clear();
    if (this.laughEnd) clearTimeout(this.laughEnd);
    this.onLaugh(false);
    this.endAt = 0;
    this.replyId = null;
    this.chain = Promise.resolve();
    if (this.ducked) this.duck(false);
    this.update();
  }

  close(): void {
    this.stop();
    void this.ctx?.close().catch(() => {});
    this.ctx = null;
    this.gain = null;
  }

  private schedule(ctx: AudioContext, buffer: AudioBuffer, { seq, text }: PlayableChunk) {
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.output(ctx));
    const startAt = Math.max(ctx.currentTime + LEAD_S, this.endAt);
    source.start(startAt);
    this.endAt = startAt + buffer.duration;
    this.scheduled++;
    this.starts.push({ seq, at: startAt });
    // Where in the audio the laugh falls is estimated from its place in the text.
    const laugh = text ? laughterAt(text) : null;
    if (laugh !== null) {
      this.laughIn((startAt - ctx.currentTime + laugh * buffer.duration) * 1000);
    }
    this.sources.add(source);
    if (seq === 0 && typeof performance !== "undefined") {
      // For end-to-end latency measurement: when the first sentence becomes audible.
      const delayMs = Math.max(0, (startAt - ctx.currentTime) * 1000);
      setTimeout(
        () => performance.mark?.("hanashi:reply-audible", { detail: this.replyId }),
        delayMs,
      );
    }
    source.onended = () => {
      this.sources.delete(source);
      this.update();
    };
  }

  private laughIn(delayMs: number) {
    const start = setTimeout(() => {
      this.laughTimers.delete(start);
      this.onLaugh(true);
      if (this.laughEnd) clearTimeout(this.laughEnd); // a second laugh prolongs the first
      this.laughEnd = setTimeout(() => this.onLaugh(false), LAUGH_MS);
    }, delayMs);
    this.laughTimers.add(start);
  }

  /** All sentences go through one gain node, so the whole reply can be ducked at once. */
  private output(ctx: AudioContext): AudioNode {
    if (!this.gain) {
      this.gain = ctx.createGain();
      this.gain.gain.value = this.ducked ? DUCKED_VOLUME : 1;
      this.gain.connect(ctx.destination);
    }
    return this.gain;
  }

  private update() {
    const busy = this.loading > 0 || this.sources.size > 0;
    if (busy !== this.busy) {
      this.busy = busy;
      this.onBusyChange(busy);
    }
  }
}
