"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useId } from "react";
import { useTheme, type Theme } from "@/lib/theme";

const THEMES: { id: Theme; label: string; Icon: typeof Sun }[] = [
  { id: "system", label: "Same as device", Icon: Monitor },
  { id: "light", label: "Light", Icon: Sun },
  { id: "dark", label: "Dark", Icon: Moon },
];

/** Light or dark, kept in this browser; follows the device unless chosen here. */
export function AppearanceForm() {
  const id = useId();
  const [theme, setTheme] = useTheme();
  return (
    <section className="panel" aria-labelledby={`${id}-h`}>
      <h2 id={`${id}-h`}>Appearance</h2>
      <fieldset className="segmented">
        <legend>Theme</legend>
        {THEMES.map(({ id: value, label, Icon }) => (
          <label key={value}>
            <input
              type="radio"
              name={`${id}-theme`}
              value={value}
              checked={theme === value}
              onChange={() => setTheme(value)}
            />
            <span>
              <Icon aria-hidden="true" size={18} />
              {label}
            </span>
          </label>
        ))}
      </fieldset>
    </section>
  );
}
