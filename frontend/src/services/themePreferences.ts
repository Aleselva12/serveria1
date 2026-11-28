type ThemePreset = {
  id: string;
  name: string;
  scheme: "dark" | "light";
  colors: { background: string; panel: string; text: string; accent: string; link: string };
};

export const THEME_PRESETS = [
  { id: "studio-v2", name: "Studio V2", scheme: "dark", colors: {
    background: "#0B0A08", panel: "#171510", text: "#E0DCD3", accent: "#FF8A2A", link: "#56D6C3",
  } },
  { id: "oceano", name: "Oceano", scheme: "dark", colors: {
    background: "#071B2B", panel: "#102B3F", text: "#ECF6FC", accent: "#69CDF9", link: "#73DFD2",
  } },
  { id: "terracotta", name: "Terracotta", scheme: "light", colors: {
    background: "#FCF1EB", panel: "#FFF9F5", text: "#372519", accent: "#A54329", link: "#765239",
  } },
  { id: "ghiaccio", name: "Ghiaccio", scheme: "light", colors: {
    background: "#EEF4FC", panel: "#FFFFFF", text: "#182E4F", accent: "#235EB7", link: "#475E79",
  } },
  { id: "cora-classica", name: "Cora classica", scheme: "light", colors: {
    background: "#F7FAF8", panel: "#FFFFFF", text: "#182922", accent: "#087759", link: "#235C4D",
  } },
  { id: "salvia", name: "Salvia", scheme: "light", colors: {
    background: "#EDF2E9", panel: "#FBFCF8", text: "#243429", accent: "#466844", link: "#6A5F38",
  } },
  { id: "carta", name: "Carta", scheme: "light", colors: {
    background: "#F5EFE3", panel: "#FFFBF2", text: "#34291E", accent: "#815414", link: "#60554A",
  } },
] as const satisfies readonly ThemePreset[];

export const THEME_STORAGE_KEY = "cora.theme.preset";
const THEME_CHANGED = "cora:theme-changed";

export function getThemePreset(id: string | null | undefined) {
  return THEME_PRESETS.find(theme => theme.id === id) ?? THEME_PRESETS[0];
}

export function themeProperties({ scheme, colors }: ThemePreset) {
  return {
    "--v2-color-scheme": scheme,
    "--v2-bg": colors.background,
    "--v2-panel": colors.panel,
    "--v2-text": colors.text,
    "--v2-accent": colors.accent,
    "--v2-link": colors.link,
  };
}

function applyTheme(id: string | null) {
  const theme = getThemePreset(id);
  const root = document.documentElement;
  for (const [key, value] of Object.entries(themeProperties(theme))) {
    root.style.setProperty(key, value);
  }
  root.dataset.coraTheme = theme.id;
  root.dataset.coraScheme = theme.scheme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme.colors.panel);
  window.dispatchEvent(new Event(THEME_CHANGED));
}

function applySavedTheme() {
  let id = null;
  try {
    id = window.localStorage.getItem(THEME_STORAGE_KEY);
  } catch {
    // A browser can deny access to storage and still display the default preset.
  }
  applyTheme(id);
}

export function initializeTheme() {
  applySavedTheme();
  window.addEventListener("storage", event => {
    if (event.storageArea === window.localStorage && (event.key === THEME_STORAGE_KEY || event.key === null)) {
      applySavedTheme();
    }
  });
}

export function activeTheme() {
  return getThemePreset(document.documentElement.dataset.coraTheme);
}

export function subscribeTheme(listener: () => void) {
  window.addEventListener(THEME_CHANGED, listener);
  return () => window.removeEventListener(THEME_CHANGED, listener);
}

export function selectTheme(id: typeof THEME_PRESETS[number]["id"]) {
  applyTheme(id);
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, id);
    return true;
  } catch {
    return false;
  }
}
