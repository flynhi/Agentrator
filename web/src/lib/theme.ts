import { useSyncExternalStore } from "react";

/** Theme choice: follow the system, or always light / dark. Kept in this browser. */
export type ThemeChoice = "system" | "light" | "dark";

const KEY = "agentrator.theme";
const media = window.matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();

export function themeChoice(): ThemeChoice {
  const v = localStorage.getItem(KEY);
  return v === "light" || v === "dark" ? v : "system";
}

export function isDark(): boolean {
  const c = themeChoice();
  return c === "dark" || (c === "system" && media.matches);
}

function apply() {
  const dark = isDark();
  document.documentElement.classList.toggle("dark", dark);
  document.documentElement.style.colorScheme = dark ? "dark" : "light";
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#16181f" : "#f8f9fb");
  listeners.forEach((l) => l());
}

type DesktopBridge = { setTheme?: (choice: ThemeChoice) => Promise<boolean> };
const desktop = (window as { agentratorDesktop?: DesktopBridge }).agentratorDesktop;

export function setTheme(choice: ThemeChoice): void {
  if (choice === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, choice);
  desktop?.setTheme?.(choice).catch(() => {}); // Desktop App: its title bar and own screens follow
  apply();
}

export function initTheme(): void {
  desktop?.setTheme?.(themeChoice()).catch(() => {});
  apply();
  media.addEventListener("change", apply);
  // Another window (or the Desktop App's other page) changed it.
  window.addEventListener("storage", (e) => e.key === KEY && apply());
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** Re-renders when the theme changes. Returns [choice, dark]. */
export function useTheme(): [ThemeChoice, boolean] {
  const choice = useSyncExternalStore(subscribe, themeChoice);
  const dark = useSyncExternalStore(subscribe, isDark);
  return [choice, dark];
}
