import { useEffect, useRef, useState } from "react";
import { architectureApi } from "../../services/architectureApi";
import { modelsHubApi, type Hub, type HubMachine, type HubModel, type HubRole, type Trial } from "../../services/modelsHubApi";
import ModelSettings from "../ModelSettings";
import ModelCatalog from "./ModelCatalog";
import ModelCompare, { pickKey } from "./ModelCompare";
import WhisperModels from "./WhisperModels";
import ModelBenchmarks from "./ModelBenchmarks";
import "./models-hub.css";
import Garage from "./Garage";
import type { GarageState } from "../../services/modelsHubApi";
import "./garage.css";

type View = "garage" | "in-uso" | "installati" | "catalogo" | "trascrizione" | "benchmark";
const MAX_COMPARE = 4;
const TERMINAL = new Set(["completed", "failed", "cancelled", "timed_out", "interrupted"]);
const DECLARED: [string, string][] = [["tools", "Strumenti"], ["vision", "Immagini"], ["thinking", "Ragionamento"]];

function gb(size: number | null) { return size ? (size / 1024 ** 3).toFixed(1) + " GiB" : "—"; }
function day(iso?: string | null) { return iso ? new Date(iso).toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : ""; }

/** What the model says it can do (Ollama metadata). Unknown is shown as unknown, never as "no". */
export function DeclaredChips({ model }: { model: HubModel | null }) {
  const caps = model?.declared?.capabilities;
  if (!Array.isArray(caps)) return <span className="mh-chip unknown">Capacità non lette</span>;
  return <span className="mh-chips">
    {DECLARED.map(([key, label]) => <span key={key} className={"mh-chip " + (caps.includes(key) ? "yes" : "no")}>{caps.includes(key) ? "✓" : "✗"} {label}</span>)}
    {model?.declared?.context_max ? <span className="mh-chip neutral">Contesto {Math.round(model.declared.context_max / 1024)}k</span> : null}
  </span>;
}

/** What the model actually did in the last Prova Cora on this machine. */
export function TrialChips({ trial, labels }: { trial: Trial | null; labels: Record<string, string> }) {
  if (!trial) return <span className="mh-chip unknown">Mai provato</span>;
  if (trial.status === "running") return <span className="mh-chip neutral">Prova in corso…</span>;
  return <span className="mh-chips">
    {Object.entries(labels).map(([key, label]) => {
      const result = trial.results?.[key];
      const cls = !result ? "unknown" : result.status === "pass" ? "yes" : "no";
      return <span key={key} className={"mh-chip " + cls} title={result?.detail || "Non eseguita"}>
        {!result ? "—" : result.status === "pass" ? "✓" : "✗"} {label}</span>;
    })}
    {trial.gpu && <span className={"mh-chip " + (trial.gpu.verified ? "yes" : "no")} title="Picchi di memoria e attività durante la prova">{trial.gpu.verified ? trial.gpu.name + " · " + trial.gpu.mib + " MiB · " + trial.gpu.busy + "%" : "GPU non verificata"}</span>}
    {trial.metrics?.generation_tps ? <span className="mh-chip neutral" title="Velocità di scrittura misurata su questa macchina">{trial.metrics.generation_tps} token/s</span> : null}
    {trial.status === "failed" && <span className="mh-chip no" title={trial.error}>Prova interrotta</span>}
    <small className="mh-muted">{day(trial.finished_at || trial.started_at)}</small>
  </span>;
}

function ChangeModel({ role, hub, onDone }: { role: HubRole; hub: Hub; onDone: (message: string) => void }) {
  const reachable = hub.machines.filter(m => m.reachable && m.models.length);
  const [machineId, setMachineId] = useState(reachable.some(m => m.id === role.machine_id) ? role.machine_id : reachable[0]?.id ?? "");
  const machine = hub.machines.find(m => m.id === machineId);
  const [model, setModel] = useState(machine?.models.some(m => m.name === role.model) ? role.model : machine?.models[0]?.name ?? "");
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const chosen = machine?.models.find(m => m.name === model) ?? null;
  const caps = chosen?.declared?.capabilities;
  const toolTrial = chosen?.last_trial?.results?.strumenti?.status;
  const risks = [
    ...(role.needs_tools && Array.isArray(caps) && !caps.includes("tools") ? ["Non supporta gli strumenti: le funzioni di questo agente che li usano non partiranno."] : []),
    ...(role.needs_tools && !(Array.isArray(caps) && !caps.includes("tools")) && (toolTrial === "fail" || toolTrial === "unsupported") ? ["Ha fallito la Prova Cora sugli strumenti."] : []),
    ...(chosen && !chosen.last_trial ? ["Mai provato con la Prova Cora su questa macchina."] : []),
  ];
  const serious = risks.some(r => !r.startsWith("Mai provato"));

  async function save(target: string, name: string) {
    setBusy(true); setError("");
    try {
      await architectureApi.save(role.agent_id, target, name);
      onDone(target === "inherit" ? `${role.label}: torna al modello generale.` : `${role.label}: ora usa ${name} su ${machine?.name}.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Salvataggio non riuscito."); }
    finally { setBusy(false); }
  }

  return <div className="mh-change">
    {!reachable.length && <p role="status" className="mh-warning">Nessuna macchina raggiungibile con modelli selezionabili.</p>}
    <label>Macchina
      <select value={machineId} disabled={busy || !reachable.length} onChange={e => { setMachineId(e.target.value); setModel(hub.machines.find(m => m.id === e.target.value)?.models[0]?.name ?? ""); setAccepted(false); }}>
        {!reachable.length && <option value="">Nessuna macchina disponibile</option>}
        {reachable.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
      </select>
    </label>
    <label>Modello
      <select value={model} disabled={busy || !machine?.models.length} onChange={e => { setModel(e.target.value); setAccepted(false); }}>
        {!machine?.models.length && <option value="">Nessun modello disponibile</option>}
        {machine?.models.map(m => <option key={m.name} value={m.name}>{m.name} · {gb(m.size)}</option>)}
      </select>
    </label>
    {chosen && <div className="mh-preview"><DeclaredChips model={chosen} /><TrialChips trial={chosen.last_trial} labels={hub.capabilities} /></div>}
    {risks.map(r => <p key={r} className={r.startsWith("Mai provato") ? "mh-note" : "mh-warning"}>{r}</p>)}
    {serious && <label className="mh-accept"><input type="checkbox" checked={accepted} onChange={e => setAccepted(e.target.checked)} /> Ho capito, uso comunque questo modello</label>}
    {error && <p role="alert" className="connection-error">{error}</p>}
    <div className="mh-actions">
      <button className="solid-button" disabled={busy || !model || (serious && !accepted)} onClick={() => void save(machineId, model)}>{busy ? "Salvataggio…" : "Usa questo modello"}</button>
      {role.source === "assegnato" && <button className="text-button" disabled={busy} onClick={() => void save("inherit", "")}>Torna al modello generale</button>}
    </div>
  </div>;
}

function MachineCard({ machine, hub, running, onTrial, picked, onPick }: { machine: HubMachine; hub: Hub; running: string; onTrial: (machine: HubMachine, model: string) => void; picked: string[]; onPick: (key: string) => void }) {
  return <section className="section-card mh-machine">
    <div className="mh-machine-head">
      <div><h3>{machine.name}</h3><small className="mh-muted">{machine.kind === "server" ? "Server di Cora" : "Worker su PC esterno"}</small></div>
      <span className={"pill " + (machine.reachable ? "success" : "pending")}>{machine.reachable ? "Raggiungibile" : machine.enabled ? "Non raggiungibile" : "Spento"}</span>
    </div>
    {machine.detail && <p className="mh-note">{machine.detail}</p>}
    {machine.reachable && !machine.models.length && <p className="mh-note">Nessun modello installato.</p>}
    {machine.models.map(model => <article key={model.name} className="mh-model">
      <div className="mh-model-head"><strong>{model.name}</strong>{machine.id==="local" && <span className="mh-chip neutral">{model.name==="qwen4-gguf:35b-a3b" ? "llama.cpp · testo · 4096 token" : "Ollama"}</span>}<small className="mh-muted">{gb(model.size)}{model.running ? " · in memoria" : ""}</small>
        <label className="mh-pick"><input type="checkbox" checked={picked.includes(pickKey(machine.id, model.name))}
          disabled={!picked.includes(pickKey(machine.id, model.name)) && picked.length >= MAX_COMPARE}
          onChange={() => onPick(pickKey(machine.id, model.name))} /> Confronta</label>
        <button className="text-button" disabled={!!running} onClick={() => onTrial(machine, model.name)}>{running === machine.id + ":" + model.name ? "Prova in corso…" : "Prova Cora"}</button></div>
      <div className="mh-row"><span className="mh-label">Dichiara</span><DeclaredChips model={model} /></div>
      <div className="mh-row"><span className="mh-label">Prova Cora</span><TrialChips trial={model.last_trial} labels={hub.capabilities} /></div>
      <div className="mh-row"><span className="mh-label">Uso in Cora</span>{model.usage
        ? <span className="mh-muted">{model.usage.completed} completate, {model.usage.failed} fallite{Object.keys(model.usage.errors).length ? " (" + Object.entries(model.usage.errors).map(([k, n]) => `${k} ×${n}`).join(", ") + ")" : ""}{model.usage.last_used ? " · ultimo uso " + day(model.usage.last_used) : ""}</span>
        : <span className="mh-muted">Mai usato dagli agenti</span>}</div>
    </article>)}
  </section>;
}

export default function ModelsHub() {
  const [hub, setHub] = useState<Hub | null>(null);
  const [garage, setGarage] = useState<GarageState|null>(null);
  const [garageError,setGarageError] = useState("");
  const [seq,bump] = useState(0);
  const lastJob = useRef<string|undefined>(undefined);
  const [view, setView] = useState<View>("in-uso");
  const [editing, setEditing] = useState("");
  const [running, setRunning] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [picked, setPicked] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const alive = useRef(true);

  async function load() {
    setLoading(true);
    try { const data = await modelsHubApi.hub(); if (alive.current) { setHub(data); setError(""); } }
    catch (e) { if (alive.current) setError(e instanceof Error ? e.message : "Hub modelli non raggiungibile."); }
    finally { if (alive.current) setLoading(false); }
  }
  useEffect(() => { alive.current = true; void load(); return () => { alive.current = false; }; }, []);

  useEffect(()=>{
    if (!modelsHubApi.garage) return;
    let active=true;
    let timer:ReturnType<typeof setTimeout>;
    async function poll(){
      let delay=20000;
      try{
        const g=await modelsHubApi.garage();
        if (!active) return;
        setGarage(g);setGarageError("");
        const id=g.history[0]?.id || "";
        if(lastJob.current!==undefined && lastJob.current!==id) void load();
        lastJob.current=id;
        if(g.queue.length)delay=4000;
      }catch(e){if(active)setGarageError(e instanceof Error?e.message:"Garage non disponibile");}
      if(active)timer=setTimeout(poll,delay);
    }
    void poll();
    return ()=>{active=false;clearTimeout(timer);};
  },[seq,view]);

  async function trial(machine: HubMachine, model: string) {
    setNotice(""); setError("");
    try {
      const { run_id } = await modelsHubApi.startTrial(machine.id, model);
      setRunning(machine.id + ":" + model);
      setNotice(`Prova Cora avviata su ${model} (${machine.name}). Sul server può richiedere alcuni minuti.`);
      for (;;) {
        await new Promise(resolve => setTimeout(resolve, 3000));
        if (!alive.current) return;
        const run = await modelsHubApi.run(run_id);
        if (TERMINAL.has(run.status)) { setNotice(run.status === "completed" ? `Prova Cora completata: ${model}.` : `Prova Cora non completata (${run.status}).`); break; }
      }
    } catch (e) { setError(e instanceof Error ? e.message : "Prova non avviata."); }
    finally { setRunning(""); void load(); }
  }

  return <div className="models-hub">
    <div className="mh-top">
      <nav className="file-subnav" aria-label="Sezioni Modelli IA">
        <button aria-current={view === "in-uso" ? "page" : undefined} aria-selected={view === "in-uso"} onClick={() => setView("in-uso")}>In uso</button>
        <button aria-current={view === "installati" ? "page" : undefined} aria-selected={view === "installati"} onClick={() => setView("installati")}>Installati</button>
        <button aria-current={view === "garage" ? "page" : undefined} aria-selected={view === "garage"} onClick={() => setView("garage")}>Garage NAS</button>
        <button aria-current={view === "catalogo" ? "page" : undefined} aria-selected={view === "catalogo"} onClick={() => setView("catalogo")}>Catalogo</button>
        <button aria-current={view === "trascrizione" ? "page" : undefined} aria-selected={view === "trascrizione"} onClick={() => setView("trascrizione")}>Trascrizione</button>
        <button aria-current={view === "benchmark" ? "page" : undefined} aria-selected={view === "benchmark"} onClick={() => setView("benchmark")}>Guida e benchmark</button>
      </nav>
      <button className="text-button" disabled={loading} onClick={() => {void load();bump(n=>n+1)}}>{loading ? "Aggiornamento…" : "Ricarica dati"}</button>
    </div>
    {error && <p role="alert" className="connection-error">{error}</p>}
    {notice && <p role="status" className="mh-note">{notice}</p>}
    {!hub && loading && <p className="mh-muted">Lettura di modelli e macchine…</p>}
    {garageError && <p className="mh-warning" role="alert">{garageError}</p>}
    {hub && view==="garage" && (garage?<Garage data={garage} hub={hub} refresh={()=>bump(n=>n+1)} catalog={()=>setView("catalogo")} />:!garageError && <p>Lettura del Garage…</p>)}
    {garage && view!=="garage" && <button className="mg-jump" onClick={()=>setView("garage")}><span>SSD · {gb(garage.free)} liberi</span><span>{garage.online?garage.models.length+" nel Garage":"NAS scollegato"} · {garage.queue.length} in coda</span><b>Garage NAS →</b></button>}
    {hub && view === "in-uso" && <>
      <p className="mh-muted">Scegli quale modello usa ogni agente. Le prove notturne non cambiano le assegnazioni.</p>
      <div className="mg-roles">{hub.roles.map(role => <section key={role.agent_id} className="section-card mh-role">
        <div className="mh-role-head">
          <div><h3>{role.label}</h3><p><strong>{role.model}</strong> · {role.machine_name} <small className="mh-muted">({role.source})</small></p></div>
          <button className="text-button" onClick={() => setEditing(editing === role.agent_id ? "" : role.agent_id)}>{editing === role.agent_id ? "Chiudi" : "Cambia"}</button>
        </div>
        <div className="mh-row"><span className="mh-label">Dichiara</span><DeclaredChips model={role.details} /></div>
        <div className="mh-row"><span className="mh-label">Prova Cora</span><TrialChips trial={role.details?.last_trial ?? null} labels={hub.capabilities} /></div>
        <div className="mh-row"><span className="mh-label">Uso osservato</span>
          {role.evidence?.reply ? <span className={role.evidence.reply.matched ? "mh-note" : "mh-warning"}>
            {role.evidence.reply.matched ? "Modello confermato" : "Modello diverso da quello richiesto"} · {new Date(role.evidence.reply.at).toLocaleString("it-IT")}
          </span> : <span className="mh-muted">Nessuna risposta verificabile per questa scelta</span>}
        </div>
        {role.evidence?.probe && <div className="mh-row"><span className="mh-label">Test del ruolo</span>
          <span className={role.evidence.probe.tool ? "mh-note" : "mh-warning"}>
            {role.evidence.probe.tool ? "Chiamata simulata corretta" : "Chiamata simulata non riuscita"} · {new Date(role.evidence.probe.at).toLocaleString("it-IT")}
          </span>
        </div>}
        {role.warnings.map(w => <p key={w} className={w.startsWith("Mai provato") ? "mh-note" : "mh-warning"}>{w}</p>)}
        {editing === role.agent_id && <ChangeModel role={role} hub={hub} onDone={message => { setEditing(""); setNotice(message); void load(); }} />}
      </section>)}</div>
      <section className="section-card mh-role"><ModelSettings onChanged={() => void load()} /></section>
      <p className="mh-muted">La trascrizione dell'audio usa un modello a parte (Whisper): lo scegli nella scheda Trascrizione.</p>
    </>}
    {hub && view === "catalogo" && <ModelCatalog hub={hub} onInstalled={() => {void load();bump(n=>n+1)}} />}
    {view === "benchmark" && hub?.comparison && <section className="section-card">
      <h3>CPU e GPU a confronto · {hub.comparison.model}</h3>
      <p className="mh-muted">{new Date(hub.comparison.at).toLocaleString("it-IT")} · Stessi dati e parametri, contesto {hub.comparison.context}. Mediane di tre risposte a modello già caricato.</p>
      {(["cpu", "gpu"] as const).map(key => {
        const sample = hub.comparison![key];
        return <div className="mh-row" key={key}>
          <strong>{key === "cpu" ? "CPU" : hub.comparison!.device}</strong>
          <span>{sample.tps.toLocaleString("it-IT")} token/s · {sample.seconds.toLocaleString("it-IT")} s · picco VRAM {sample.mib} MiB</span>
          <span className={"mh-chip " + (sample.tool ? "yes" : "no")}>{sample.tool ? "Chiamata corretta" : "Chiamata fallita"}</span>
        </div>;
      })}
    </section>}
    {view === "benchmark" && <ModelBenchmarks />}
    {view === "trascrizione" && <WhisperModels memoryBytes={hub?.machines.find(m => m.id === "local")?.memory_bytes} />}
    {hub && view === "installati" && <>
      <p className="mh-muted">Scegli da 2 a {MAX_COMPARE} modelli per confrontarli. Prova Cora misura capacità e velocità sulla macchina selezionata.</p>
      {comparing && picked.length > 0 && <ModelCompare hub={hub} keys={picked} onClose={() => setComparing(false)}
        onRemove={key => setPicked(keys => keys.filter(k => k !== key))} />}
      {hub.machines.map(machine => <MachineCard key={machine.id} machine={machine} hub={hub} running={running} onTrial={(m, model) => void trial(m, model)}
        picked={picked} onPick={key => setPicked(keys => keys.includes(key) ? keys.filter(k => k !== key) : [...keys, key])} />)}
      {picked.length > 0 && <div className="mh-compare-bar" role="region" aria-label="Modelli scelti per il confronto">
        <span>{picked.length === 1 ? "1 modello scelto: spuntane almeno un altro" : `${picked.length} modelli scelti`}</span>
        <span className="mh-actions">
          <button className="text-button" onClick={() => { setPicked([]); setComparing(false); }}>Svuota</button>
          <button className="solid-button" disabled={picked.length < 2} onClick={() => { setComparing(true); if (typeof window !== "undefined") window.scrollTo?.({ top: 0, behavior: "smooth" }); }}>Confronta</button>
        </span>
      </div>}
    </>}
  </div>;
}
