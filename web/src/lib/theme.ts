/** Theme and accent colour, remembered per browser. */
export type Theme = "dark" | "light";
export type Accent = "red" | "violet" | "blue" | "teal" | "green" | "amber" | "rose";
export const ACCENTS: Accent[] = ["red", "violet", "blue", "teal", "green", "amber", "rose"];

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function currentTheme(): Theme {
  const saved = read("trove.theme");
  if (saved === "dark" || saved === "light") return saved;
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function currentAccent(): Accent {
  const saved = read("trove.accent") as Accent | null;
  return saved && ACCENTS.includes(saved) ? saved : "red";
}

export function applyTheme(theme = currentTheme(), accent = currentAccent()) {
  const html = document.documentElement;
  html.dataset.theme = theme;
  if (accent === "violet") delete html.dataset.accent;
  else html.dataset.accent = accent;
  try {
    localStorage.setItem("trove.theme", theme);
    localStorage.setItem("trove.accent", accent);
  } catch {
    /* private mode: fine, just not remembered */
  }
}
