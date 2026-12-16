import { ArrowRight, Volume2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { PartnerStage, type SessionPartner } from "@/features/conversation/PartnerStage";
import { api, errorMessage, type Session, type SessionVoices } from "@/lib/api/client";

const POLL_MS = 500;
// Matching takes under a second; after this the learner can choose without waiting for it.
const SLOW_MS = 4000;

type Voice = SessionVoices["items"][number];

/**
 * Before the conversation (ADR 019): the partner's voice is matched to them, and the learner
 * hears it, keeps it or picks another, then begins. Only new sessions pass through here.
 */
export function VoiceStage({
  session,
  partner,
  furigana,
  onChosen,
}: {
  session: Session;
  partner?: SessionPartner;
  furigana: boolean;
  /** The voice is confirmed: the session as it is now. */
  onChosen: (session: Session) => void;
}) {
  const id = useId();
  const [offer, setOffer] = useState<SessionVoices | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  // The second partner's voice in a group scene (ADR 048).
  const [friendPicked, setFriendPicked] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const audio = useRef<HTMLAudioElement>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      const { data, error } = await api
        .GET("/api/v1/sessions/{session_id}/voices", {
          params: { path: { session_id: session.id } },
        })
        .catch(() => ({ data: undefined, error: undefined }));
      if (cancelled) return;
      if (data) {
        setOffer(data);
        setError(null);
      } else setError(errorMessage(error, "The voices could not be loaded. Trying again…"));
      if (data?.state !== "ready") timer = setTimeout(load, data ? POLL_MS : POLL_MS * 4);
    }
    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [session.id]);

  const ready = offer?.state === "ready";
  useEffect(() => {
    if (ready) return;
    const timer = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(timer);
  }, [ready]);
  const selected = picked ?? offer?.suggested ?? null;
  const voice = offer?.items.find((v) => v.id === selected);
  const friend = offer?.friend ?? null;
  const friendVoice = offer?.items.find(
    (v) => v.id === (friendPicked ?? friend?.chosen ?? friend?.suggested),
  );
  // The one that fits comes first, unless the list is already shown: it must not move then.
  const first = slow ? null : offer?.suggested;
  const voices =
    ready || slow
      ? [...(offer?.items ?? [])].sort((a, b) => Number(b.id === first) - Number(a.id === first))
      : [];

  function listen(to: Voice) {
    const player = audio.current;
    if (!player) return;
    setError(null);
    player.src = to.sample_url;
    void player.play()?.catch((reason: unknown) => {
      // Picking another voice while this one loads is not a failure.
      if (!(reason instanceof DOMException && reason.name === "AbortError")) {
        setPlaying(false);
        setError("This voice could not be played. You can still choose it.");
      }
    });
  }

  async function begin() {
    if (!voice) return;
    audio.current?.pause();
    setStarting(true);
    setError(null);
    const { data, error } = await api
      .POST("/api/v1/sessions/{session_id}/voice", {
        params: { path: { session_id: session.id } },
        body:
          friend && friendVoice
            ? { voice: voice.id, friend_voice: friendVoice.id }
            : { voice: voice.id },
      })
      .catch(() => ({ data: undefined, error: undefined }));
    if (data) onChosen(data);
    else {
      setStarting(false);
      setError(errorMessage(error, "Could not begin. Check your connection and try again."));
    }
  }

  return (
    <div className="voice-stage">
      <PartnerStage
        scenario={session.scenario}
        mood={playing ? "speaking" : ready ? "idle" : "thinking"}
        avatar
        partner={partner}
        situation={session.setup?.situation}
        furigana={furigana}
      />
      <section className="voice-choice" aria-labelledby={`${id}-h`}>
        <h2 id={`${id}-h`}>How should your partner sound?</h2>
        <p role="status" className="muted">
          {ready
            ? "We picked a voice that fits. Choose another to hear it."
            : "Finding a voice that fits your partner…"}
        </p>
        {voices.length > 0 && (
          <div className="voice-list" role="radiogroup" aria-label="Voices">
            {voices.map((v) => (
              <label
                key={v.id}
                className={`voice-option${v.id === first ? " voice-suggested" : ""}`}
              >
                <input
                  type="radio"
                  name={`${id}-voice`}
                  value={v.id}
                  checked={v.id === selected}
                  onChange={() => {
                    setPicked(v.id);
                    listen(v);
                  }}
                />
                <span>
                  <span className="style-name">{v.description}</span>
                  <span className="option-note">
                    {v.id === offer?.suggested && "Fits your partner · "}
                    {v.gender === "female" ? "Female" : "Male"} · <span lang="ja">{v.credit}</span>
                  </span>
                </span>
              </label>
            ))}
          </div>
        )}
        {friend && voices.length > 0 && (
          <div className="friend-voice">
            <label className="field">
              <span>
                And <span lang="ja">{friend.name}</span>?
              </span>
              <select
                value={friendVoice?.id ?? ""}
                onChange={(e) => {
                  setFriendPicked(e.target.value);
                  const next = offer?.items.find((v) => v.id === e.target.value);
                  if (next) listen(next);
                }}
              >
                {offer?.items.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.description}
                    {v.id === friend.suggested ? " (fits them)" : ""}
                    {v.id === selected ? " (same as your partner)" : ""}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              disabled={!friendVoice || playing}
              onClick={() => friendVoice && listen(friendVoice)}
            >
              <Volume2 aria-hidden="true" size={18} />
              <span>
                Listen to <span lang="ja">{friend.name}</span>
              </span>
            </button>
          </div>
        )}
        {error && <p role="alert">{error}</p>}
        <div className="voice-begin">
          <button
            type="button"
            className="primary large"
            disabled={!voice || starting}
            onClick={() => void begin()}
          >
            {starting ? "Starting…" : "Begin conversation"}
            <ArrowRight aria-hidden="true" size={18} />
          </button>
          <button type="button" disabled={!voice || playing} onClick={() => voice && listen(voice)}>
            <Volume2 aria-hidden="true" size={18} />
            Listen
          </button>
        </div>
        <audio
          ref={audio}
          preload="none"
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => setPlaying(false)}
          aria-label="Voice sample"
        />
      </section>
    </div>
  );
}
