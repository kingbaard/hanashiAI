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
  const details = setting !== undefined || !!situation || !!children;
  return (
    <div className={`stage${open ? " stage-open" : ""}`} data-scenario={scenario}>
      <div className="stage-scene">
        {/* Where the partner is, once known (ADR 022); else the scenario's own art. */}
        <PlaceArt place={setting?.partner} scenario={scenario} />
        {avatar && <RobotAvatar mood={mood} feeling={feeling} />}
      </div>
      <div className="stage-who">
        <h2 className="stage-name" aria-live="polite">
          {partner?.name ? (
            <>
              <span className="visually-hidden">Your partner: </span>
              <span lang="ja">
                {furigana && partner.reading ? (
                  <ruby>
                    {partner.name}
                    <rt>{partner.reading}</rt>
                  </ruby>
                ) : (
                  partner.name
                )}
              </span>
            </>
          ) : (
            "Your partner"
          )}
        </h2>
        {partner && !partner.name && <p className="stage-unnamed muted">Name not known yet</p>}
        <p className="stage-about muted">
          {partner?.about ?? ROLES[scenario] ?? ROLES.free_conversation}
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
