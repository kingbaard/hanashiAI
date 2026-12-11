import type { ReactNode } from "react";
import { ScenarioArt } from "@/components/ui/ScenarioArt";
import { RobotAvatar, type RobotMood } from "./RobotAvatar";

/** Who the partner plays, in general terms. Their name comes up in the conversation itself. */
const ROLES: Record<string, string> = {
  free_conversation: "Someone to chat with",
  restaurant: "Restaurant staff",
  travel: "Someone you meet on your trip",
  work_school: "Someone from work or school",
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

/** The partner's side of the conversation: the robot in its setting, then goals and the menu. */
export function PartnerStage({
  scenario = "free_conversation",
  mood,
  avatar,
  children,
}: {
  scenario?: string;
  mood: RobotMood;
  avatar: boolean;
  children?: ReactNode;
}) {
  return (
    <div className="stage" data-scenario={scenario}>
      <div className="stage-scene">
        <ScenarioArt scenario={scenario} />
        {avatar && <RobotAvatar mood={mood} />}
      </div>
      <div className="stage-who">
        <h2 className="stage-name">Your partner</h2>
        <p className="muted">{ROLES[scenario] ?? ROLES.free_conversation}</p>
        {/* The status line by the microphone is the one screen readers hear. */}
        <p className={`stage-status stage-${mood}`} aria-hidden="true">
          <span className="status-dot" />
          {STATUS[mood]}
        </p>
      </div>
      {children && <div className="stage-more">{children}</div>}
    </div>
  );
}
