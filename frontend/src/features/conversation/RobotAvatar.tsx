/**
 * The AI partner as a small robot that reacts to the conversation. Purely visual: every state
 * it shows is also given as text by the conversation controls, so it is hidden from screen
 * readers apart from a short label, and it can be switched off. Motion is CSS only and stops
 * under ``prefers-reduced-motion`` (the pose still changes).
 */

export type RobotMood =
  "idle" | "ready" | "listening" | "thinking" | "speaking" | "laughing" | "confused" | "sleeping";

/** How the partner feels after their latest reply (ADR 030), judged from their words. */
export type RobotFeeling =
  "neutral" | "happy" | "excited" | "surprised" | "sad" | "embarrassed" | "annoyed" | "worried";

const FEELING_LABELS: Record<RobotFeeling, string> = {
  neutral: "",
  happy: "looks happy",
  excited: "looks excited",
  surprised: "looks surprised",
  sad: "looks sad",
  embarrassed: "looks embarrassed",
  annoyed: "looks annoyed",
  worried: "looks worried",
};

const LABELS: Record<RobotMood, string> = {
  idle: "waiting",
  ready: "ready to listen",
  listening: "listening to you",
  thinking: "thinking",
  speaking: "speaking",
  laughing: "laughing",
  confused: "something went wrong",
  sleeping: "session not active",
};

export function RobotAvatar({
  mood,
  feeling = "neutral",
  decorative = false,
}: {
  mood: RobotMood;
  /** Shown by the brows, eyes and cheeks, and by the mouth while the robot is not busy. */
  feeling?: RobotFeeling;
  /** A picture that says nothing about a conversation (home page). */
  decorative?: boolean;
}) {
  // Asleep or confused, the robot shows only that.
  const felt = mood === "sleeping" || mood === "confused" ? "neutral" : feeling;
  const calm = mood === "idle" || mood === "ready";
  const label = [LABELS[mood], FEELING_LABELS[felt]].filter(Boolean).join(", ");
  return (
    <div
      className={`robot robot-${mood} robot-feel-${felt}${calm ? " robot-calm" : ""}`}
      data-mood={mood}
      data-feeling={felt}
    >
      <svg
        viewBox="0 0 120 120"
        role={decorative ? undefined : "img"}
        aria-hidden={decorative || undefined}
        aria-label={decorative ? undefined : `AI partner: ${label}`}
      >
        {/* thought bubbles (thinking) and z's (sleeping) */}
        <g className="robot-thought">
          <circle cx="84" cy="14" r="3" />
          <circle cx="94" cy="9" r="4" />
          <circle cx="106" cy="6" r="5" />
        </g>
        <g className="robot-zzz">
          <text x="86" y="22">
            z
          </text>
          <text x="96" y="12">
            z
          </text>
        </g>

        <g className="robot-figure">
          {/* antenna */}
          <line x1="60" y1="30" x2="60" y2="16" className="robot-stroke" />
          <circle cx="60" cy="13" r="5" className="robot-bulb" />

          {/* sound waves beside the head (listening) */}
          <g className="robot-waves robot-stroke-thin">
            <path d="M14 52 q-6 10 0 20" />
            <path d="M8 47 q-9 15 0 30" />
            <path d="M106 52 q6 10 0 20" />
            <path d="M112 47 q9 15 0 30" />
          </g>

          {/* ears */}
          <rect x="18" y="52" width="8" height="20" rx="3" className="robot-ear" />
          <rect x="94" y="52" width="8" height="20" rx="3" className="robot-ear" />

          {/* head */}
          <rect x="24" y="30" width="72" height="60" rx="18" className="robot-head" />
          <rect x="32" y="40" width="56" height="40" rx="12" className="robot-face" />

          {/* eyes: open, closed (sleeping) or squeezed shut (laughing) */}
          <g className="robot-eyes">
            <g className="robot-eyes-open">
              <ellipse cx="48" cy="56" rx="5" ry="6" className="robot-eye" />
              <ellipse cx="72" cy="56" rx="5" ry="6" className="robot-eye" />
              <circle cx="49.5" cy="54" r="1.6" className="robot-glint" />
              <circle cx="73.5" cy="54" r="1.6" className="robot-glint" />
            </g>
            <g className="robot-eyes-closed robot-stroke-face">
              <path d="M43 57 q5 4 10 0" />
              <path d="M67 57 q5 4 10 0" />
            </g>
            <g className="robot-eyes-laugh robot-stroke-face">
              <path d="M42 58 q6 -8 12 0" />
              <path d="M66 58 q6 -8 12 0" />
            </g>
          </g>

          {/* brows: shown only for some feelings */}
          <g className="robot-brows robot-stroke-face">
            <g className="robot-brow-sad">
              <path d="M42 48 L53 45" />
              <path d="M67 45 L78 48" />
            </g>
            <g className="robot-brow-annoyed">
              <path d="M42 45 L53 48" />
              <path d="M67 48 L78 45" />
            </g>
            <g className="robot-brow-up">
              <path d="M42 47 q5.5 -5 11 0" />
              <path d="M67 47 q5.5 -5 11 0" />
            </g>
          </g>

          {/* mouths: one is shown per mood, or per feeling while calm */}
          <path d="M52 73 q8 -6 16 0" className="robot-mouth robot-mouth-frown robot-stroke-face" />
          <ellipse cx="60" cy="71" rx="3.5" ry="4.5" className="robot-mouth robot-mouth-o" />
          <path d="M52 69 q8 6 16 0" className="robot-mouth robot-mouth-smile robot-stroke-face" />
          <ellipse cx="60" cy="70" rx="6" ry="4" className="robot-mouth robot-mouth-talk" />
          <path d="M50 65 h20 q-1 11 -10 11 t-10 -11 z" className="robot-mouth robot-mouth-laugh" />
          <path d="M53 70 h14" className="robot-mouth robot-mouth-flat robot-stroke-face" />
          <path
            d="M51 71 q3 -3 6 0 t6 0 t6 0"
            className="robot-mouth robot-mouth-wavy robot-stroke-face"
          />

          {/* cheeks */}
          <circle cx="40" cy="66" r="3" className="robot-cheek" />
          <circle cx="80" cy="66" r="3" className="robot-cheek" />

          {/* body */}
          <rect x="40" y="92" width="40" height="22" rx="8" className="robot-body" />
          <circle cx="60" cy="103" r="4" className="robot-heart" />
        </g>
      </svg>
    </div>
  );
}
