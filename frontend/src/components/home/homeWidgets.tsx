import { ArrowUpRight, Server } from "lucide-react";
import type { ComponentType } from "react";
import { serviceStatusLabels } from "../../services/homeStatus";
import type { useHomeMonitoring } from "../../services/useHomeMonitoring";
import type { ServiceStatus } from "../../types/contracts";
import PriorityAssessment from "../PriorityAssessment";
import ProjectRoadmap from "../ProjectRoadmap";
import { serviceLink } from "./homeLinks";

type ServerWidgetProps = Pick<ReturnType<typeof useHomeMonitoring>,
  "telemetry" | "telemetryError" | "servicesError"> & { services: ServiceStatus[] };

function ServerStatus({ telemetry, telemetryError, services, servicesError }: ServerWidgetProps) {
  return (
    <section className="v2-panel home-v2-server" aria-labelledby="home-server-title">
      <header className="v2-panel-heading">
        <h2 id="home-server-title"><Server size={17} aria-hidden="true" /> Stato del server</h2>
        <a href="#system">Salute <ArrowUpRight size={15} aria-hidden="true" /></a>
      </header>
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

      {servicesError && <p className="v2-muted">Alcuni servizi non sono verificabili.</p>}
      {services.length > 0 && (
        <ul className="home-v2-services" aria-label="Stato dei servizi">
          {services.map(service => {
            const href = serviceLink(service.browserUrl);
            return <li key={service.id}>
              {href ? <a href={href} target="_blank" rel="noopener noreferrer">{service.label}</a> : <span>{service.label}</span>}
              <span className="home-v2-service-state" data-status={service.status}>{serviceStatusLabels[service.status]}</span>
            </li>;
          })}
        </ul>
      )}
    </section>
  );
}

export const HOME_WIDGETS: readonly { id: string; label: string; Component: ComponentType<ServerWidgetProps> }[] = [
  { id: "server", label: "Stato del server", Component: ServerStatus },
  { id: "roadmap", label: "Roadmap", Component: ProjectRoadmap },
  { id: "priorities", label: "Priorità valutate", Component: () => <PriorityAssessment /> },
];
