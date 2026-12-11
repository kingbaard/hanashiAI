"use client";

import { useEffect, useRef, type ReactNode } from "react";

/** A button that opens a small panel. Esc, a click outside or the button close it. */
export function Popover({
  label,
  icon,
  align = "end",
  side = "down",
  hideLabel = false,
  children,
}: {
  label: string;
  icon: ReactNode;
  align?: "start" | "end";
  side?: "up" | "down";
  hideLabel?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    function onPointerDown(event: PointerEvent) {
      const details = ref.current;
      if (details?.open && !details.contains(event.target as Node)) details.open = false;
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, []);

  return (
    <details
      ref={ref}
      className={`popover popover-${align} popover-${side}`}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !ref.current?.open) return;
        event.preventDefault();
        event.stopPropagation(); // Esc here must not stop a hands-free conversation
        ref.current.open = false;
        ref.current.querySelector("summary")?.focus();
      }}
    >
      <summary className="button quiet" aria-label={hideLabel ? label : undefined} title={label}>
        {icon}
        {!hideLabel && <span>{label}</span>}
      </summary>
      <div className="popover-body">{children}</div>
    </details>
  );
}
