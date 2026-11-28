import { ArrowRight, ArrowUpRight, LayoutGrid, RefreshCw, SlidersHorizontal } from "lucide-react";
import CurrentCommit from "./CurrentCommit";
import { HOME_LINKS, serviceLink } from "./home/homeLinks";
import { HOME_WIDGETS } from "./home/homeWidgets";
import { arrangeHomeItems, type HomePreferences } from "../services/homePreferences";
import { serviceSummary } from "../services/homeStatus";
import { useHomeMonitoring } from "../services/useHomeMonitoring";
import type { BackendHealth, ServiceStatus } from "../types/contracts";
import "./home/home-v2.css";

export default function Home({
  health, checking, preferences, onRefresh,
}: {
  health: BackendHealth | null;
  checking: boolean;
  preferences: HomePreferences;
  onRefresh: () => void;
}) {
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

  return (
    <section className="cora-v2 home-v2" aria-labelledby="home-title">
      <div className="home-v2-content">
        <header className="home-v2-header">
          <div>
            <h1 id="home-title">Il tuo server<span>.</span></h1>
            <p className="home-v2-connection" data-online={Boolean(health)} role="status">
              {health ? "Cora raggiungibile · " + serviceSummary(services, servicesError)
                : checking ? "Verifica della connessione…"
                : "Cora non raggiungibile. Verifica che il server sia acceso e la connessione sia attiva."}
            </p>
          </div>
          <div className="home-v2-actions">
            <a className="v2-control home-v2-update" href="#system/aggiornamenti">Aggiornamenti di Cora <ArrowRight size={16} aria-hidden="true" /></a>
            <a className="v2-control" href="#settings/personalizzazione"><SlidersHorizontal size={16} aria-hidden="true" /> Personalizza Home</a>
            <button type="button" className="v2-control" disabled={checking} onClick={() => { onRefresh(); refresh(); }} aria-label="Aggiorna stato del server">
              <RefreshCw size={16} aria-hidden="true" />
            </button>
          </div>
        </header>

        <div className="home-v2-grid" data-columns={links.length > 0 && widgets.length > 0}>
          {links.length > 0 && (
            <section className="v2-panel" aria-labelledby="home-links-title">
              <header className="v2-panel-heading">
                <h2 id="home-links-title"><LayoutGrid size={17} aria-hidden="true" /> Collegamenti</h2>
              </header>
              <ul className="home-v2-links">
                {links.map(({ id, href, icon: Icon, label, serviceId }) => (
                  <li key={id}>
                    <a href={href} target={serviceId ? "_blank" : undefined} rel={serviceId ? "noopener noreferrer" : undefined}>
                      <Icon size={17} aria-hidden="true" />
                      <span>{label}</span>
                      {serviceId ? <ArrowUpRight size={15} aria-hidden="true" /> : <ArrowRight size={15} aria-hidden="true" />}
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {widgets.length > 0 && (
            <div className="home-v2-widgets">
              {widgets.map(({ id, Component }) => <Component key={id} {...monitoring} services={displayedServices} />)}
            </div>
          )}
          {!links.length && !widgets.length && <p className="v2-muted">Da Personalizza Home puoi aggiungere collegamenti e riquadri.</p>}
        </div>
        <footer className="home-v2-version">Cora<CurrentCommit /></footer>
      </div>
    </section>
  );
}
