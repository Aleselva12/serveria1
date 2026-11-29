import { ArrowRight, ArrowUpRight, GitBranch, LayoutGrid, MessageSquare, Pause, Play, RefreshCw, SlidersHorizontal } from "lucide-react";
import { useState } from "react";
import CurrentCommit from "./CurrentCommit";
import { HOME_LINKS, serviceLink } from "./home/homeLinks";
import HomeSphere from "./home/HomeSphere";
import { HOME_WIDGETS } from "./home/homeWidgets";
import { arrangeHomeItems, type HomePreferences } from "../services/homePreferences";
import { serviceSummary } from "../services/homeStatus";
import { useHomeMonitoring } from "../services/useHomeMonitoring";
import type { BackendHealth, BackendRegistry, ServiceStatus } from "../types/contracts";
import "./home/home-v2.css";

export default function Home({
  health, registry, checking, preferences, onRefresh, onOpenChat,
}: {
  health: BackendHealth | null;
  registry: BackendRegistry | null;
  checking: boolean;
  preferences: HomePreferences;
  onRefresh: () => void;
  onOpenChat: (message: string) => void;
}) {
  const [paused, setPaused] = useState(false);
  const [message, setMessage] = useState("");
  const monitoring = useHomeMonitoring();
  const { services, servicesError, refresh } = monitoring;
  const serviceById = new Map(services.map(service => [service.id, service]));
  const links = arrangeHomeItems(HOME_LINKS, preferences.links)
    .filter(item => !preferences.links.hidden.includes(item.id))
    .flatMap(item => {
      const service = item.serviceId ? serviceById.get(item.serviceId) : undefined;
      const href = item.href ?? serviceLink(service?.browserUrl);
      if (!href) return [];
      return [{ ...item, href, label: service?.label ?? item.label }];
    });
  const widgets = arrangeHomeItems(HOME_WIDGETS, preferences.widgets)
    .filter(item => !preferences.widgets.hidden.includes(item.id));

  const displayedServices: ServiceStatus[] = [];
  if (!serviceById.has("fastapi")) {
    displayedServices.push({ id: "fastapi", label: "Cora / FastAPI", status: health ? "ready" : "unknown", checkedAt: "" });
  }
  if (!serviceById.has("ollama")) {
    displayedServices.push({ id: "ollama", label: "Ollama locale", status: health ? health.ollama_online ? "ready" : "offline" : "unknown", checkedAt: "" });
  }
  displayedServices.push(...services);
  const widgetProps = { ...monitoring, services: displayedServices, connected: Boolean(health), registry };

  const architecture = links.find(link => link.id === "architecture");
  const satellites = links.filter(link => !link.serviceId && link.id !== "architecture");
  const roadmapVisible = widgets.some(widget => widget.id === "roadmap");
  const orbit = roadmapVisible
    ? [...satellites.slice(0, 10), { id: "roadmap", label: "Roadmap", href: "#homepage-schema-albero", icon: GitBranch }]
    : satellites.slice(0, 11);

  const shortcutRows = links.map(({ id, href, icon: Icon, label, caption, serviceId }) => (
    <li key={id}>
      <a href={href} target={serviceId ? "_blank" : undefined} rel={serviceId ? "noopener noreferrer" : undefined}>
        <Icon size={18} aria-hidden="true" />
        <span><strong>{label}</strong>{caption && <small>{caption}</small>}</span>
        <ArrowUpRight size={14} aria-hidden="true" />
      </a>
    </li>
  ));

  return (
    <section className="cora-v2 home-v2" aria-labelledby="home-title">
      <div className="home-statusbar">
        <p className="home-v2-connection" data-online={Boolean(health)} role="status">
          {health ? "Cora raggiungibile · " + serviceSummary(services, servicesError)
            : checking ? "Verifica della connessione…" : "Cora non raggiungibile."}
        </p>
        <div className="home-v2-actions">
          <a href="#system/aggiornamenti">Aggiornamenti di Cora <ArrowUpRight size={15} aria-hidden="true" /></a>
          <a href="#settings/personalizzazione"><SlidersHorizontal size={15} aria-hidden="true" /> Personalizza Home</a>
          <button type="button" disabled={checking} onClick={() => { onRefresh(); refresh(); }} aria-label="Aggiorna stato del server">
            <RefreshCw size={15} aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="home-ops-layout">
        <section className="home-ops-center" aria-labelledby="home-title">
          <header className="home-ops-welcome">
            <h1 id="home-title">Ciao, Alessandro<span>.</span></h1>
            <p>Il tuo server, i tuoi programmi e Cora, in un unico posto.</p>
          </header>
          <div className="home-ops-map">
            <div className="home-orbit" aria-hidden="true" />
            <div className="home-orbit home-orbit-inner" aria-hidden="true" />
            <HomeSphere paused={paused} />
            {architecture && <a href={architecture.href} className="home-orbit-architecture">
              <architecture.icon size={14} aria-hidden="true" /> Architettura
            </a>}
            <span className="home-map-label">Cora Workspace</span>
            {Array.from({ length: 15 }, (_, index) => {
              const position = index < 12 ? index : index + 1;
              const theta = position * Math.PI / 8;
              const style = { left: `${50 + 45 * Math.cos(theta)}%`, top: `${50 + 45 * Math.sin(theta)}%` };
              const item = orbit[index];
              return item
                ? <a className="home-satellite" key={item.id} href={item.href} style={style} title={item.label} aria-label={`Apri ${item.label}`}>
                  <item.icon size={17} aria-hidden="true" />
                </a>
                : <span className="home-satellite home-satellite-empty" key={position} style={style} aria-hidden="true" />;
            })}
            <a className="home-ops-core" href="#memory-management" title="Apri Gestione Memoria" aria-label="Apri Gestione Memoria">
              <strong>Cora</strong><small>Memoria</small>
            </a>
            <button className="home-map-control" type="button" onClick={() => setPaused(value => !value)}
              aria-label={paused ? "Riprendi animazione" : "Pausa animazione"}
              title={paused ? "Riprendi animazione" : "Pausa animazione"}>
              {paused ? <Play size={15} aria-hidden="true" /> : <Pause size={15} aria-hidden="true" />}
            </button>
          </div>
          {links.some(item => item.id === "chat") && (
            <form className="home-ops-command" onSubmit={event => {
              event.preventDefault();
              if (message.trim()) onOpenChat(message.trim());
            }}>
              <MessageSquare size={19} aria-hidden="true" />
              <input aria-label="Messaggio per Cora" value={message} onChange={event => setMessage(event.target.value)} placeholder="Scrivi a Cora…" />
              <button type="submit" title="Continua in Chat" aria-label="Continua in Chat" disabled={!message.trim()}>
                <ArrowRight size={18} aria-hidden="true" />
              </button>
            </form>
          )}
        </section>

        <aside className="home-ops-left" aria-label="Workspace e server">
          {links.length > 0 && (
            <section className="home-ops-section" aria-labelledby="home-links-title">
              <header className="home-ops-heading">
                <h2 id="home-links-title"><LayoutGrid size={16} aria-hidden="true" /> Il tuo workspace</h2>
                <span>{String(links.length).padStart(2, "0")}</span>
              </header>
              <ul className="home-v2-links">
                {shortcutRows.slice(0, 8)}
              </ul>
              {shortcutRows.length > 8 && <details className="home-ops-details">
                <summary>Altri collegamenti ({shortcutRows.length - 8})</summary>
                <ul className="home-v2-links">{shortcutRows.slice(8)}</ul>
              </details>}
            </section>
          )}
          {widgets.filter(widget => widget.side === "left").map(({ id, Component }) => <Component key={id} {...widgetProps} />)}
        </aside>

        <aside className="home-ops-right" aria-label="Priorità e attività">
          {widgets.filter(widget => widget.side === "right").map(({ id, Component }) => <Component key={id} {...widgetProps} />)}
        </aside>
      </div>
      <footer className="home-v2-version">Cora<CurrentCommit /></footer>
    </section>
  );
}
