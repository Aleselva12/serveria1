export const HOME_PREFERENCES_KEY = "cora.home.preferences";

type HomeListPreferences = { order: string[]; hidden: string[] };
export type HomePreferences = {
  links: HomeListPreferences;
  widgets: HomeListPreferences;
};

export const DEFAULT_HOME_PREFERENCES: HomePreferences = {
  links: { order: [], hidden: [] },
  widgets: { order: [], hidden: [] },
};

function uniqueIds(value: unknown): string[] {
  return Array.isArray(value)
    ? [...new Set(value.filter((id): id is string => typeof id === "string" && id.length > 0))]
    : [];
}

function readList(value: unknown): HomeListPreferences {
  const list = value as Partial<HomeListPreferences> | null;
  return { order: uniqueIds(list?.order), hidden: uniqueIds(list?.hidden) };
}

export function parseHomePreferences(value: string | null): HomePreferences {
  try {
    const settings = value ? JSON.parse(value) : null;
    return { links: readList(settings?.links), widgets: readList(settings?.widgets) };
  } catch {
    return DEFAULT_HOME_PREFERENCES;
  }
}

export function loadHomePreferences() {
  try {
    return parseHomePreferences(window.localStorage.getItem(HOME_PREFERENCES_KEY));
  } catch {
    return DEFAULT_HOME_PREFERENCES;
  }
}

export function saveHomePreferences(settings: HomePreferences) {
  try {
    window.localStorage.setItem(HOME_PREFERENCES_KEY, JSON.stringify(settings));
    return true;
  } catch {
    return false;
  }
}

export function arrangeHomeItems<T extends { id: string }>(catalog: readonly T[], preferences: HomeListPreferences) {
  const itemsById = new Map(catalog.map(item => [item.id, item]));
  const arranged: T[] = [];
  for (const id of preferences.order) {
    const item = itemsById.get(id);
    if (!item) continue;
    arranged.push(item);
    itemsById.delete(id);
  }
  return [...arranged, ...itemsById.values()];
}
