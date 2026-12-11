"use client";

import { useSyncExternalStore } from "react";
import { THEME_KEY } from "./themeScript";

export type Theme = "system" | "light" | "dark";
const listeners = new Set<() => void>();

function current(): Theme {
  const stored = window.localStorage.getItem(THEME_KEY);
  return stored === "light" || stored === "dark" ? stored : "system";
}

function setTheme(theme: Theme) {
  if (theme === "system") {
    window.localStorage.removeItem(THEME_KEY);
    document.documentElement.removeAttribute("data-theme");
  } else {
    window.localStorage.setItem(THEME_KEY, theme);
    document.documentElement.setAttribute("data-theme", theme);
  }
  listeners.forEach((notify) => notify());
}

function subscribe(notify: () => void) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export function useTheme(): [Theme, (theme: Theme) => void] {
  return [useSyncExternalStore(subscribe, current, () => "system" as Theme), setTheme];
}
