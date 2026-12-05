import type { ReactNode } from "react";
import type { Hub, HubMachine, HubModel } from "../../services/modelsHubApi";
import { fit } from "./ModelCatalog";

export type Picked = { machine: HubMachine; model: HubModel };
const DECLARED: [string, string][] = [["tools", "Strumenti"], ["vision", "Immagini"], ["thinking", "Ragionamento"]];

export function pickKey(machineId: string, model: string) { return machineId + "::" + model; }

/** Picked models in the order the owner ticked them; stale keys are dropped. */
export function pickedModels(hub: Hub, keys: string[]): Picked[] {
  return keys.flatMap(key => {
    const [machineId, name] = key.split("::");
    const machine = hub.machines.find(m => m.id === machineId);
    const model = machine?.models.find(m => m.name === name);
    return machine && model ? [{ machine, model }] : [];
  });
}

function Mark({ value, title }: { value: boolean | null; title?: string }) {
  if (value === null) return <span className="mh-chip unknown" title={title}>—</span>;
  return <span className={"mh-chip " + (value ? "yes" : "no")} title={title}>{value ? "✓" : "✗"}</span>;
}

/** Side-by-side table: one column per model, one row per thing worth comparing. */
export default function ModelCompare({ hub, keys, onRemove, onClose }: { hub: Hub; keys: string[]; onRemove: (key: string) => void; onClose: () => void }) {
  const picked = pickedModels(hub, keys);
  const speeds = picked.map(p => p.model.last_trial?.metrics?.generation_tps ?? null);
  const fastest = Math.max(0, ...speeds.filter((s): s is number => s != null));
  const usedBy = (p: Picked) => hub.roles.filter(r => r.machine_id === p.machine.id && r.model === p.model.name).map(r => r.label);
  const rows: [string, (p: Picked, i: number) => ReactNode][] = [
    ["Macchina", p => p.machine.name],
    ["Dimensione", p => p.model.size ? (p.model.size / 1024 ** 3).toFixed(1) + " GB" : "—"],
    ["Memoria", p => { const room = fit(p.model.size, p.machine.memory_bytes); return <span className={"mh-chip " + room.cls}>{room.label}</span>; }],
    ...DECLARED.map(([key, label]): [string, (p: Picked) => ReactNode] => [label + " (dichiarato)", p => {
      const caps = p.model.declared?.capabilities;
      return <Mark value={Array.isArray(caps) ? caps.includes(key) : null} />;
    }]),
    ["Contesto massimo", p => p.model.declared?.context_max ? Math.round(p.model.declared.context_max / 1024) + "k" : "—"],
    ...Object.entries(hub.capabilities).map(([key, label]): [string, (p: Picked) => ReactNode] => ["Prova Cora: " + label, p => {
      const result = p.model.last_trial?.results?.[key];
      return <Mark value={result ? result.status === "pass" : null} title={result?.detail || "Non eseguita"} />;
    }]),
    ["Velocità di scrittura", (_, i) => speeds[i] == null ? "Mai misurata" : <span className={speeds[i] === fastest && picked.length > 1 ? "mh-best" : ""}>{speeds[i]} token/s</span>],
    ["Caricamento", p => p.model.last_trial?.metrics?.load_s != null ? p.model.last_trial.metrics.load_s + " s" : "—"],
    ["Uso in Cora", p => p.model.usage ? `${p.model.usage.completed} completate, ${p.model.usage.failed} fallite` : "Mai usato"],
    ["Usato ora da", p => usedBy(p).join(", ") || "Nessun agente"],
    ["Ultima prova", p => p.model.last_trial ? new Date(p.model.last_trial.finished_at || p.model.last_trial.started_at).toLocaleDateString("it-IT") : "Mai"],
  ];
  return <section className="section-card mh-compare" aria-label="Confronto modelli">
    <div className="mh-machine-head"><h3>Confronto</h3><button className="text-button" onClick={onClose}>Chiudi confronto</button></div>
    <p className="mh-muted">Le velocità valgono per la macchina su cui il modello è installato: lo stesso modello è più lento sul server che sul desktop.</p>
    <div className="mh-details">
      <table className="mh-table mh-compare-table">
        <thead><tr><th scope="col">Voce</th>{picked.map(p => <th scope="col" key={pickKey(p.machine.id, p.model.name)}>
          <span className="mh-compare-name">{p.model.name}</span>
          <button className="text-button" aria-label={"Togli " + p.model.name + " dal confronto"} onClick={() => onRemove(pickKey(p.machine.id, p.model.name))}>Togli</button>
        </th>)}</tr></thead>
        <tbody>{rows.map(([label, cell]) => <tr key={label}><th scope="row">{label}</th>
          {picked.map((p, i) => <td key={pickKey(p.machine.id, p.model.name)}>{cell(p, i)}</td>)}</tr>)}</tbody>
      </table>
    </div>
  </section>;
}
