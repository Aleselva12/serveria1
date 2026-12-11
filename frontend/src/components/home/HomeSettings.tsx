import { ArrowDown, ArrowUp, ArrowUpRight, RotateCcw } from "lucide-react";
import { useState } from "react";
import { arrangeHomeItems, DEFAULT_HOME_PREFERENCES, type HomePreferences } from "../../services/homePreferences";
import { HOME_LINKS, HOME_PROGRAM_LINKS } from "./homeLinks";
import { HOME_WIDGETS } from "./homeWidgets";
import "./home-settings.css";

function HomeListSettings({
  title, items, value, onChange,
}: {
  title: string;
  items: readonly { id: string; label: string }[];
  value: HomePreferences["links"];
  onChange: (value: HomePreferences["links"]) => void;
}) {
  const ordered = arrangeHomeItems(items, value);

  function move(index: number, offset: number) {
    const order = ordered.map(item => item.id);
    const next = index + offset;
    [order[index], order[next]] = [order[next], order[index]];
    onChange({ ...value, order });
  }

  return (
    <fieldset className="home-settings-list">
      <legend>{title}</legend>
      <ul>
        {ordered.map(({ id, label }, index) => {
          const hidden = value.hidden.includes(id);
          return (
            <li key={id}>
              <label>
                <input type="checkbox" checked={!hidden}
                  onChange={() => onChange({
                    ...value,
                    hidden: hidden ? value.hidden.filter(item => item !== id) : [...value.hidden, id],
                  })}
                />
                {label}
              </label>
              <div className="home-settings-order">
                <button type="button" className="v2-control" disabled={index === 0}
                  aria-label={`Sposta ${label} in alto`} onClick={() => move(index, -1)}>
                  <ArrowUp size={16} aria-hidden="true" />
                </button>
                <button type="button" className="v2-control" disabled={index === ordered.length - 1}
                  aria-label={`Sposta ${label} in basso`} onClick={() => move(index, 1)}>
                  <ArrowDown size={16} aria-hidden="true" />
                </button>
              </div>
            </li>
          );
        })}
      </ul>
    </fieldset>
  );
}

export default function HomeSettings({
  value, onChange,
}: {
  value: HomePreferences;
  onChange: (value: HomePreferences) => boolean;
}) {
  const [message, setMessage] = useState("");
  function update(next: HomePreferences, success: string) {
    setMessage(onChange(next) ? success : "Preferenze applicate. Questo browser non ha potuto salvarle.");
  }

  return (
    <section className="cora-v2 home-settings" aria-labelledby="home-settings-title">
      <header className="v2-panel-heading home-settings-heading">
        <div>
          <h2 id="home-settings-title">Home</h2>
          <p>Mostra, nascondi e riordina gli elementi. Le modifiche si applicano subito e si salvano in questo browser.</p>
        </div>
        <a className="v2-control" href="#home">Apri Home <ArrowUpRight size={16} aria-hidden="true" /></a>
      </header>
      <div className="home-settings-grid">
        <HomeListSettings title="Collegamenti" items={[...HOME_LINKS, ...HOME_PROGRAM_LINKS]} value={value.links}
          onChange={links => update({ ...value, links }, "Collegamenti aggiornati.")}
        />
        <div className="home-settings-widgets">
          {(["left", "right"] as const).map(side => {
            const items = HOME_WIDGETS.filter(item => item.side === side);
            const ids = new Set(items.map(item => item.id));
            return <HomeListSettings key={side} title={side === "left" ? "Workspace e server" : "Priorità e attività"}
              items={items} value={value.widgets}
              onChange={widgets => update({
                ...value,
                widgets: { hidden: widgets.hidden, order: [...value.widgets.order.filter(id => !ids.has(id)), ...widgets.order] },
              }, "Riquadri aggiornati.")}
            />;
          })}
        </div>
      </div>
      <p className="v2-muted">I programmi esterni si aprono quando Cora ha un indirizzo configurato.</p>
      <footer className="home-settings-footer">
        <button type="button" className="v2-control"
          onClick={() => update(DEFAULT_HOME_PREFERENCES, "Home ripristinata.")}>
          <RotateCcw size={16} aria-hidden="true" /> Ripristina Home
        </button>
        <span role="status">{message}</span>
      </footer>
    </section>
  );
}
