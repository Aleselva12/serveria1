import { Check } from "lucide-react";
import { useState, useSyncExternalStore, type CSSProperties } from "react";
import { activeTheme, selectTheme, subscribeTheme, THEME_PRESETS, themeProperties } from "../../services/themePreferences";
import "./appearance-settings.css";

export default function AppearanceSettings() {
  const selected = useSyncExternalStore(subscribeTheme, activeTheme);
  const [storageFailed, setStorageFailed] = useState(false);

  return (
    <section className="cora-v2 appearance-settings" aria-labelledby="appearance-title">
      <header className="v2-panel-heading">
        <div>
          <h2 id="appearance-title">Aspetto</h2>
          <p className="v2-muted">Scegli una palette. I colori cambiano subito e la scelta si salva nel browser.</p>
        </div>
      </header>
      <fieldset className="appearance-options">
        <legend>Palette colori</legend>
        <div className="appearance-grid">
          {THEME_PRESETS.map(theme => (
            <label key={theme.id} className="appearance-option">
              <input type="radio" name="cora-palette" value={theme.id} checked={selected.id === theme.id} aria-label={theme.name}
                onChange={() => setStorageFailed(!selectTheme(theme.id))}
              />
              <span className="appearance-name">
                {theme.name}
                {selected.id === theme.id && <Check size={17} aria-hidden="true" />}
              </span>
              <span className="appearance-preview" style={themeProperties(theme) as CSSProperties} aria-hidden="true">
                <span className="appearance-preview-panel">Il tuo server<span>.</span></span>
                <span className="appearance-preview-action">Apri Chat</span>
              </span>
              <span className="v2-muted">{theme.scheme === "dark" ? "Scura" : "Chiara"}</span>
            </label>
          ))}
        </div>
      </fieldset>
      {storageFailed && <p role="status">Palette applicata. Il browser non ha potuto salvarla.</p>}
    </section>
  );
}
