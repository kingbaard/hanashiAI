import { ChevronDown } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { PlaceArt } from "@/components/ui/PlaceArt";
import type { SessionScene } from "@/lib/api/client";
import { SettingCard } from "@/features/scene/SettingCard";
import { RobotAvatar, type RobotFeeling, type RobotMood } from "./RobotAvatar";

/** Who the partner plays, in general terms, until the session's partner is loaded. */
const ROLES: Record<string, string> = {
  free_conversation: "Someone to chat with",
  restaurant: "Restaurant staff",
  travel: "Someone you meet on your trip",
  work_school: "Someone from work or school",
  storytelling: "A friend who wants to hear your story",
};

const STATUS: Record<RobotMood, string> = {
  idle: "Ready when you are",
  ready: "Ready to listen",
  listening: "Listening to you",
  thinking: "Thinking",
  speaking: "Speaking",
  laughing: "Laughing",
  confused: "Something went wrong",
  sleeping: "Taking a break",
};

export type SessionPartner = SessionScene["partner"];

/** The partner's side of the conversation: the robot in its setting, then goals and the menu. */
export function PartnerStage({
  scenario = "free_conversation",
  mood,
  feeling,
  avatar,
  partner,
  companion,
  setting,
  situation,
  furigana = true,
  children,
}: {
  scenario?: string;
  mood: RobotMood;
  feeling?: RobotFeeling;
  avatar: boolean;
  /** What the learner knows about them; a stranger's name only once they have said it. */
  partner?: SessionPartner;
  /** The second partner in a group scene (ADR 027, 048): known by name from the start. */
  companion?: SessionPartner | null;
  /** Where the two are (ADR 022): null if not known yet, undefined to leave it out. */
  setting?: SessionScene["setting"];
  /** The scene the learner described (ADR 017). */
  situation?: string | null;
  furigana?: boolean;
  children?: ReactNode;
}) {
  const id = useId();
  // On a narrow screen the scene folds away so the conversation has room; wide screens show it.
  const [open, setOpen] = useState(false);
  // With two partners (ADR 048) the learner chooses whose name, words and robot are shown.
  const [viewing, setViewing] = useState<"partner" | "second">("partner");
  const second = !!companion?.name && viewing === "second";
  const shown = second ? companion : partner;
  const details = setting !== undefined || !!situation || !!children;
  return (
    <div
      className={`stage${open ? " stage-open" : ""}${second ? " stage-second" : ""}`}
      data-scenario={scenario}
    >
      <div className="stage-scene">
        {/* Where the partner is, once known (ADR 022); else the scenario's own art. */}
        <PlaceArt place={setting?.partner} scenario={scenario} />
        {/* The feeling (ADR 030) is the first partner's alone; the second shows only the mood. */}
        {avatar && <RobotAvatar mood={mood} feeling={second ? undefined : feeling} />}
      </div>
      <div className="stage-who">
        {companion?.name && (
          <div className="stage-pick" role="group" aria-label="Show partner">
            <button
              type="button"
              className="quiet"
              aria-pressed={!second}
              onClick={() => setViewing("partner")}
            >
              <span lang="ja">{partner?.name || "Your partner"}</span>
            </button>
            <button
              type="button"
              className="quiet"
              aria-pressed={second}
              onClick={() => setViewing("second")}
            >
              <span lang="ja">{companion.name}</span>
            </button>
          </div>
        )}
        <h2 className="stage-name" aria-live="polite">
          {shown?.name ? (
            <>
              <span className="visually-hidden">
                {second ? "Your second partner: " : "Your partner: "}
              </span>
              <span lang="ja">
                {furigana && shown.reading ? (
                  <ruby>
                    {shown.name}
                    <rt>{shown.reading}</rt>
                  </ruby>
                ) : (
                  shown.name
                )}
              </span>
            </>
          ) : (
            "Your partner"
          )}
        </h2>
        {!second && partner && !partner.name && (
          <p className="stage-unnamed muted">Name not known yet</p>
        )}
        <p className="stage-about muted">
          {second
            ? companion?.about
            : (partner?.about ?? ROLES[scenario] ?? ROLES.free_conversation)}
        </p>
        {/* The status line by the microphone is the one screen readers hear. */}
        <p className={`stage-status stage-${mood}`} aria-hidden="true">
          <span className="status-dot" />
          {STATUS[mood]}
        </p>
      </div>
      {details && (
        <button
          type="button"
          className="quiet stage-toggle"
          aria-expanded={open}
          aria-controls={`${id}-details`}
          onClick={() => setOpen((v) => !v)}
        >
          <span>Scene</span>
          <ChevronDown aria-hidden="true" size={16} />
        </button>
      )}
      <div id={`${id}-details`} className="stage-details">
        {setting !== undefined && <SettingCard setting={setting} furigana={furigana} />}
        {situation && (
          <div className="stage-situation">
            <h3>Your scene</h3>
            <p>{situation}</p>
          </div>
        )}
        {children && <div className="stage-more">{children}</div>}
      </div>
    </div>
  );
}
