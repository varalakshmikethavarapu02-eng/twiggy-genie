export type Theme = "light" | "dark";

const THEME_KEY = "twiggy-genie:theme";

export function readTheme(): Theme {
  try {
    return window.localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

export function storeTheme(theme: Theme): void {
  try {
    window.localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Theme still works for this session if browser storage is unavailable.
  }
}
