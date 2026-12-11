"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState, type Ref } from "react";

/** One button to replay a turn. (The Reply Analysis tab has the browser's full player.) */
export function TurnAudio({
  audioRef,
  src,
  label,
  onPlaying,
}: {
  audioRef?: Ref<HTMLAudioElement>;
  src: string;
  label: string;
  onPlaying: (playing: boolean) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);

  // Removed while playing (e.g. "Edit" pressed): no pause event arrives, so say it stopped.
  const stopped = useRef<(() => void) | null>(null);
  useEffect(() => {
    stopped.current = playing ? () => onPlaying(false) : null;
  });
  useEffect(() => () => stopped.current?.(), []);

  function changed(now: boolean) {
    setPlaying(now);
    onPlaying(now);
  }

  return (
    <>
      <button
        type="button"
        className="turn-action"
        aria-label={`${playing ? "Pause" : "Play"}: ${label}`}
        onClick={(event) => {
          const audio = event.currentTarget.nextElementSibling as HTMLAudioElement;
          setFailed(false);
          if (playing) audio.pause();
          else void audio.play()?.catch(() => setFailed(true));
        }}
      >
        {playing ? <Pause aria-hidden="true" size={15} /> : <Play aria-hidden="true" size={15} />}
        {playing ? "Pause" : "Play"}
      </button>
      <audio
        ref={audioRef}
        preload="none"
        src={src}
        onPlay={() => changed(true)}
        onPause={() => changed(false)}
        onEnded={() => changed(false)}
        aria-label={label}
      />
      {failed && (
        <span role="alert" className="turn-state turn-error">
          Could not play this recording.
        </span>
      )}
    </>
  );
}
