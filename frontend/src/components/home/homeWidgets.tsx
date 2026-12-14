import { Activity, ArrowUpRight, Brain, Code2, Network, Server, Workflow } from "lucide-react";
import { useEffect, useState, type ComponentType } from "react";
import { serviceStatusLabels } from "../../services/homeStatus";
import { toolsApi } from "../../services/toolsApi";
import type { useHomeMonitoring } from "../../services/useHomeMonitoring";
import type { BackendComponent, BackendRegistry, ServiceStatus } from "../../types/contracts";
import PriorityAssessment from "../PriorityAssessment";
import ProjectRoadmap from "../ProjectRoadmap";
import HomeAgenda from "./HomeAgenda";
import { serviceLink } from "./homeLinks";

type HomeWidgetProps = Pick<ReturnType<typeof useHomeMonitoring>,
  "telemetry" | "telemetryError" | "servicesError"> & {
  services: ServiceStatus[];
  connected: boolean;
  registry: BackendRegistry | null;
};

function ServerStatus({ telemetry, telemetryError, services, servicesError }: HomeWidgetProps) {
  const cpu = telemetry?.cpu.percent;
  return (
    <section className="home-ops-section home-v2-server" aria-labelledby="home-server-title">
      <header className="home-ops-heading">
        <h2 id="home-server-title"><Server size={16} aria-hidden="true" /> Stato del server</h2>
        <a href="#system">Salute <ArrowUpRight size={15} aria-hidden="true" /></a>
      </header>
      <div className="home-server-lead">
        <strong>{cpu == null ? "—" : cpu.toLocaleString("it-IT", { maximumFractionDigits: 1 }) + "%"}</strong>
        <span className="home-ops-eyebrow">Carico CPU</span>
        <Activity size={29} aria-hidden="true" />
      </div>
      {telemetryError ? <p className="v2-muted">Misurazioni non disponibili.</p> : (
        <dl className="home-v2-metrics">
          {(["cpu", "ram", "gpu"] as const).map(key => {
            const value = telemetry?.[key]?.percent;
            return <div key={key}>
              <dt>{key.toUpperCase()}</dt>
              <dd>{value == null ? "—" : value.toLocaleString("it-IT", { maximumFractionDigits: 1 }) + "%"}</dd>
              {value != null && <progress max={100} value={value} aria-label={key.toUpperCase()} />}
            </div>;
          })}
        </dl>
      )}
      <section className="home-v2-temperatures" aria-labelledby="home-temperatures-title">
        <h3 id="home-temperatures-title">Temperature</h3>
        <dl className="home-v2-metrics">
          {(["cpu", "gpu"] as const).map(key => {
            const metric = telemetry?.[key];
            const value = metric?.temperatureC;
            return <div key={key}>
              <dt>{key.toUpperCase()}</dt>
              {key === "gpu" && metric?.label && metric.label !== "GPU" && <small>{metric.label}</small>}
              <dd>{value == null ? "—" : value.toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " °C"}</dd>
            </div>;
          })}
        </dl>
      </section>
      {servicesError && <p className="v2-muted">Alcuni servizi non sono verificabili.</p>}
      {services.length > 0 && (
        <details className="home-ops-details">
          <summary>Stato dei servizi</summary>
          <ul className="home-v2-services" aria-label="Stato dei servizi">
            {services.map(service => {
              const href = serviceLink(service.browserUrl);
              return <li key={service.id}>
                {href ? <a href={href} target="_blank" rel="noopener noreferrer">{service.label}</a> : <span>{service.label}</span>}
                <span className="home-v2-service-state" data-status={service.status}>{serviceStatusLabels[service.status]}</span>
              </li>;
            })}
          </ul>
        </details>
      )}
    </section>
  );
}

function agentLink(agent: BackendComponent) {
  if (agent.id === "supervisor") return "#chat";
  if (agent.id === "programmer_agent") return "#code";
  if (agent.id === "audio_agent") return "#audio";
  if (agent.id === "email_quotes_agent") return "#mail";
  return "#architecture";
}

function Agents({ registry }: HomeWidgetProps) {
  const agents = registry?.components.filter(item => item.id === "supervisor" || item.kind === "agent") ?? [];
  const displayed = [...agents].sort((a, b) => {
    const order = (id: string) => id === "supervisor" ? 0 : id === "programmer_agent" ? 1 : 2;
    return order(a.id) - order(b.id);
  }).slice(0, 4);
  return (
    <section className="home-ops-section" aria-labelledby="home-agents-title">
      <header className="home-ops-heading">
        <h2 id="home-agents-title"><Network size={16} aria-hidden="true" /> Agenti</h2>
        <a href="#architecture" aria-label="Apri Architettura"><ArrowUpRight size={15} aria-hidden="true" /></a>
      </header>
      {displayed.length === 0 ? <p className="v2-muted">{registry ? "Nessun agente nel registro." : "Registro agenti non disponibile."}</p> : (
        <ul className="home-agent-grid">
          {displayed.map(agent => {
            const Icon = agent.id === "programmer_agent" ? Code2 : Brain;
            const name = agent.id === "supervisor" ? "Cora" : agent.id === "programmer_agent" ? "Programmatore" : agent.name;
            return <li key={agent.id}>
              <a href={agentLink(agent)} title={agent.description}>
                <Icon size={18} aria-hidden="true" />
                <strong>{name}</strong>
                <small>{agent.available ? "Disponibile" : "Non disponibile"} <ArrowUpRight size={12} aria-hidden="true" /></small>
              </a>
            </li>;
          })}
        </ul>
      )}
    </section>
  );
}

function Routines({ connected }: HomeWidgetProps) {
  const [data, setData] = useState<Awaited<ReturnType<typeof toolsApi.schedules>> | null>();
  useEffect(() => {
    if (!connected) return;
    let live = true;
    async function load() {
      try {
        const value = await toolsApi.schedules();
        if (live) setData(value);
      } catch {
        if (live) setData(null);
      }
    }
    void load();
    const timer = window.setInterval(() => void load(), 60000);
    return () => { live = false; window.clearInterval(timer); };
  }, [connected]);

  return (
    <section className="home-ops-section" aria-labelledby="home-routines-title">
      <header className="home-ops-heading">
        <h2 id="home-routines-title"><Workflow size={16} aria-hidden="true" /> Routine</h2>
        <a href="#automations" aria-label="Apri Automazioni"><ArrowUpRight size={15} aria-hidden="true" /></a>
      </header>
      {!connected || data === null ? <p className="v2-muted">Pianificazioni non disponibili.</p> : data === undefined
        ? <p className="v2-muted">Caricamento routine…</p> : (
          <>
            {!data.runner_active && <p className="v2-muted">Esecutore arrestato.</p>}
            {data.schedules.length === 0 ? <p className="v2-muted">Nessuna routine pianificata.</p> : (
              <ul className="home-ops-agenda">{data.schedules.slice(0, 4).map(item =>
                <li key={item.draft_id}><span>{item.title}</span><small>{item.event==="mail.ready"?"Riepilogo pronto":item.event==="mail.problem"?"Problema mail":item.time}{item.mode === "dry_run" && " · prova"}</small></li>
              )}</ul>
            )}
          </>
        )}
    </section>
  );
}

export const HOME_WIDGETS: readonly {
  id: string; label: string; side: "left" | "right"; Component: ComponentType<HomeWidgetProps>;
}[] = [
  { id: "agenda", label: "Agenda", side: "left", Component: HomeAgenda },
  { id: "server", label: "Stato del server", side: "left", Component: ServerStatus },
  { id: "priorities", label: "Priorità valutate", side: "right", Component: () => <PriorityAssessment mode="home" /> },
  { id: "agents", label: "Agenti", side: "right", Component: Agents },
  { id: "routines", label: "Routine", side: "right", Component: Routines },
  { id: "roadmap", label: "Roadmap", side: "right", Component: ProjectRoadmap },
];
