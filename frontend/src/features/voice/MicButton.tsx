import { Mic, MicOff, Square, type LucideIcon } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

/** How the button looks. The text around it always says the same thing (design.md §7.4). */
export type MicLook = "ready" | "live" | "hearing" | "waiting" | "muted";

/** The one large round control of the conversation. Its label is always visible below it. */
export function MicButton({
  look,
  icon = "mic",
  children,
  ...button
}: {
  look: MicLook;
  icon?: "mic" | "mic-off" | "send";
  children: ReactNode;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  const Icon: LucideIcon = { mic: Mic, "mic-off": MicOff, send: Square }[icon];
  return (
    <button type="button" className={`mic mic-${look}`} {...button}>
      <span className="mic-circle" aria-hidden="true">
        <Icon size={30} strokeWidth={2} fill={icon === "send" ? "currentColor" : "none"} />
      </span>
      <span className="mic-label">{children}</span>
    </button>
  );
}
