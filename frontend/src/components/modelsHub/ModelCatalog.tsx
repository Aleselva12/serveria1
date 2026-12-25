import { useEffect, useRef, useState } from "react";
import { modelsHubApi, type Catalog, type CatalogItem, type Download, type HfDetails, type Hub } from "../../services/modelsHubApi";

const VIEWS: [string, string][] = [
  ["apprezzati", "Più apprezzati su Hugging Face"], ["scaricati", "Più scaricati su Hugging Face"],
  ["tendenza", "In tendenza su Hugging Face"], ["ollama", "Più scaricati su Ollama"], ["ollama_nuovi", "Novità su Ollama"],
];

export function count(value?: number | null) {
  if (value == null) return "—";
  if (value >= 1e6) return (value / 1e6).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " mln";
  if (value >= 1e3) return (value / 1e3).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " mila";
  return String(value);
}
function gb(bytes?: number | null) { return bytes ? (bytes / 1e9).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " GB" : "—"; }

/** CPU inference needs the whole file in RAM plus room for the context: a rough, explicit rule. */
export function fit(size: number | null | undefined, memory: number | null | undefined) {
  if (!size || !memory) return { label: "Memoria della macchina non nota", cls: "unknown" };
  if (size <= memory * 0.6) return { label: "Entra", cls: "yes" };
  if (size <= memory * 0.85) return { label: "Al limite", cls: "neutral" };
  return { label: "Troppo grande", cls: "no" };
}

function DownloadButton({ hub, model, size, onStarted }: { hub: Hub; model: string; size: number | null; onStarted: () => void }) {
  const [queued,setQueued] = useState("");
  const targets = hub.machines.filter(m => m.reachable);
  const [machineId, setMachineId] = useState(targets[0]?.id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const machine = targets.find(m => m.id === machineId);
  const room = fit(size, machine?.memory_bytes);
  const installed = hub.machines.filter(m => m.models.some(x => x.name === model)).map(m => m.name);
  if (!targets.length) return <span className="mh-muted">Nessuna macchina raggiungibile per scaricare.</span>;
  return <span className="mh-download">
    <span className={"mh-chip " + room.cls} title="Stima: file del modello rispetto alla memoria della macchina">{room.label}</span>
    {installed.length > 0 && <span className="mh-chip yes">Installato su {installed.join(", ")}</span>}
    <select aria-label={"Macchina per " + model} value={machineId} disabled={busy} onChange={e => setMachineId(e.target.value)}>
      {targets.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
    </select>
    <button className="text-button" disabled={busy || !machineId} onClick={async () => {
      if (!window.confirm(`Installare ${model}${size ? " (" + gb(size) + ")" : ""} su ${machine?.name}? Nessun agente cambia modello.`)) return;
      setBusy(true); setError("");
      try { await modelsHubApi.startDownload(machineId, model,size); if(machineId==="local")setQueued("In coda nel Garage"); onStarted(); }
      catch (e) { setError(e instanceof Error ? e.message : "Download non avviato."); }
      finally { setBusy(false); }
    }}>{machineId==="local"?"Installa":"Scarica"}</button>
    {machineId==="local" && !!size && <button className="text-button" disabled={busy} onClick={async()=>{
      setBusy(true);setError("");
      try{await modelsHubApi.manage("tonight",model,size);setQueued("In coda per la notte");onStarted();}
      catch(e){setError(e instanceof Error?e.message:"Prova non programmata");}
      finally{setBusy(false);}
    }}>Prova di notte</button>}
    {queued && <small role="status">{queued}</small>}
    {error && <span role="alert" className="mh-warning">{error}</span>}
  </span>;
}

function HfCard({ item, hub, onStarted }: { item: CatalogItem; hub: Hub; onStarted: () => void }) {
  const [details, setDetails] = useState<HfDetails | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  async function toggle() {
    setOpen(!open);
    if (!details && !open) {
      try { setDetails(await modelsHubApi.hfDetails(item.name)); } catch (e) { setError(e instanceof Error ? e.message : "Dettagli non disponibili."); }
    }
  }
  return <article className="mh-model">
    <div className="mh-model-head"><a href={item.url} target="_blank" rel="noopener noreferrer"><strong>{item.name}</strong></a>
      <button className="text-button" onClick={() => void toggle()}>{open ? "Chiudi" : "Dettagli e download"}</button></div>
    <div className="mh-row"><span className="mh-label">Community</span><span className="mh-chips">
      <span className="mh-chip neutral">♥ {count(item.likes)}</span><span className="mh-chip neutral">↓ {count(item.downloads)} al mese</span>
      {item.trending ? <span className="mh-chip neutral">tendenza {item.trending}</span> : null}
      {item.on_openrouter && <span className="mh-chip yes" title="Il modello di origine è servito anche su OpenRouter">anche su OpenRouter</span>}
    </span></div>
    <div className="mh-row"><span className="mh-label">Dichiara</span><span className="mh-chips">
      <span className={"mh-chip " + (item.tools ? "yes" : "unknown")}>{item.tools ? "✓" : "?"} Strumenti</span>
      {item.vision && <span className="mh-chip yes">✓ Immagini</span>}
      <span className={"mh-chip " + (item.italian ? "yes" : "unknown")}>{item.italian ? "✓" : "?"} Italiano</span>
      {item.parameters ? <span className="mh-chip neutral">{(item.parameters / 1e9).toLocaleString("it-IT", { maximumFractionDigits: 1 })} mld parametri</span> : null}
      {item.context ? <span className="mh-chip neutral">Contesto {Math.round(item.context / 1024)}k</span> : null}
      {item.licence && <span className="mh-chip neutral">Licenza {item.licence}</span>}
      {item.updated && <small className="mh-muted">aggiornato {item.updated}</small>}
    </span></div>
    {open && <div className="mh-details">
      {error && <p role="alert" className="mh-warning">{error}</p>}
      {!details && !error && <p className="mh-muted">Lettura da Hugging Face…</p>}
      {details && <>
        {details.base_community && <p className="mh-note">Modello di origine <a href={details.base_community.url} target="_blank" rel="noopener noreferrer">{details.base_community.model}</a>: ♥ {count(details.base_community.likes)}, ↓ {count(details.base_community.downloads)} al mese.</p>}
        <p className={details.problem_reports.length ? "mh-warning" : "mh-note"}>
          {details.open_discussions} discussioni aperte · {details.problem_reports.length ? details.problem_reports.length + " sembrano segnalazioni di problemi:" : "nessuna sembra una segnalazione di problemi."}</p>
        {details.problem_reports.length > 0 && <ul className="mh-reports">{details.problem_reports.map(r => <li key={r.url}><a href={r.url} target="_blank" rel="noopener noreferrer">{r.title}</a> <small className="mh-muted">{r.date} · {r.comments ?? 0} commenti · {r.status === "open" ? "aperta" : "chiusa"}</small></li>)}</ul>}
        <table className="mh-table"><thead><tr><th>Versione</th><th>Dimensione</th><th>Scarica</th></tr></thead><tbody>
          {details.files.map(f => <tr key={f.file}><td>{f.quant}</td><td>{gb(f.size_bytes)}</td>
            <td><DownloadButton hub={hub} model={"hf.co/" + item.name + ":" + f.quant} size={f.size_bytes} onStarted={onStarted} /></td></tr>)}
        </tbody></table>
        <p className="mh-muted">Le versioni Q4_K_M sono di solito il compromesso tra qualità e memoria; BF16 e Q8 sono più grandi e più fedeli.</p>
      </>}
    </div>}
  </article>;
}

function OllamaCard({ item, hub, onStarted }: { item: CatalogItem; hub: Hub; onStarted: () => void }) {
  const [tags, setTags] = useState<{ model: string; size_bytes: number | null }[] | null>(null);
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  async function toggle() {
    setOpen(!open);
    if (!tags && !open) {
      try { setTags((await modelsHubApi.ollamaTags(item.name)).tags); } catch (e) { setError(e instanceof Error ? e.message : "Versioni non disponibili."); }
    }
  }
  return <article className="mh-model">
    <div className="mh-model-head"><a href={item.url} target="_blank" rel="noopener noreferrer"><strong>{item.name}</strong></a>
      <button className="text-button" onClick={() => void toggle()}>{open ? "Chiudi" : "Versioni e download"}</button></div>
    {item.description && <p className="mh-desc">{item.description}</p>}
    <div className="mh-row"><span className="mh-label">Community</span><span className="mh-chips">
      <span className="mh-chip neutral">#{item.rank} su Ollama</span><span className="mh-chip neutral">↓ {count(item.pulls)} download</span>
      {item.updated && <small className="mh-muted">aggiornato {item.updated.replace("ago", "fa").replace("years", "anni").replace("year", "anno").replace("months", "mesi").replace("month", "mese").replace("weeks", "settimane").replace("week", "settimana").replace("days", "giorni").replace("day", "giorno")}</small>}
    </span></div>
    <div className="mh-row"><span className="mh-label">Dichiara</span><span className="mh-chips">
      {(item.capabilities ?? []).map(c => <span key={c} className="mh-chip yes">✓ {({ tools: "Strumenti", vision: "Immagini", thinking: "Ragionamento", embedding: "Embedding", audio: "Audio" } as Record<string, string>)[c] ?? c}</span>)}
      {(item.sizes ?? []).map(s => <span key={s} className="mh-chip neutral">{s}</span>)}
    </span></div>
    {open && <div className="mh-details">
      {error && <p role="alert" className="mh-warning">{error}</p>}
      {!tags && !error && <p className="mh-muted">Lettura delle versioni da Ollama…</p>}
      {tags && <table className="mh-table"><thead><tr><th>Versione</th><th>Dimensione</th><th>Scarica</th></tr></thead><tbody>
        {tags.slice(0, 30).map(t => <tr key={t.model}><td>{t.model}</td><td>{gb(t.size_bytes)}</td>
          <td><DownloadButton hub={hub} model={t.model} size={t.size_bytes} onStarted={onStarted} /></td></tr>)}
      </tbody></table>}
    </div>}
  </article>;
}

export default function ModelCatalog({ hub, onInstalled }: { hub: Hub; onInstalled: () => void }) {
  const [view, setView] = useState("apprezzati");
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [unfiltered, setUnfiltered] = useState(false);
  const [onlyTools, setOnlyTools] = useState(false);
  const [onlyItalian, setOnlyItalian] = useState(false);
  const [data, setData] = useState<Catalog | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [downloads, setDownloads] = useState<Download[]>([]);
  const alive = useRef(true);
  const previous = useRef<Download[]>([]);
  useEffect(() => () => { alive.current = false; }, []);

  useEffect(() => {
    let current = true;
    setLoading(true); setError("");
    modelsHubApi.catalog(view, submitted, unfiltered)
      .then(result => { if (current) setData(result); })
      .catch(e => { if (current) { setData(null); setError(e instanceof Error ? e.message : "Catalogo non raggiungibile."); } })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [view, submitted, unfiltered]);

  async function refreshDownloads() {
    try {
      const rows = (await modelsHubApi.downloads()).downloads;
      if (!alive.current) return;
      const finished = previous.current.some(d => d.status === "running" && rows.find(r => r.id === d.id)?.status === "completed");
      previous.current = rows;
      setDownloads(rows);
      if (finished) onInstalled();
      if (rows.some(r => r.status === "running")) setTimeout(() => void refreshDownloads(), 3000);
    } catch { /* the list stays as it was; the next refresh retries */ }
  }
  useEffect(() => { void refreshDownloads(); }, []);

  const items = (data?.items ?? []).filter(i => (!onlyTools || i.tools) && (!onlyItalian || i.italian));
  return <div className="mh-catalog">
    <p className="mh-muted">Sul server CORA cerca prima una copia nel Garage. Se manca, scarica la variante selezionata. Segui trasferimenti e prove nella scheda Garage NAS.</p>
    <form className="mh-filters" onSubmit={e => { e.preventDefault(); setSubmitted(query.trim()); }}>
      <label>Elenco<select value={view} onChange={e => setView(e.target.value)}>{VIEWS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
      <label>Cerca<input value={query} maxLength={80} placeholder="es. qwen, gemma, coder" onChange={e => setQuery(e.target.value)} /></label>
      <button className="text-button" type="submit">Cerca</button>
      <label className="mh-check"><input type="checkbox" checked={onlyTools} onChange={e => setOnlyTools(e.target.checked)} /> Solo con strumenti</label>
      <label className="mh-check"><input type="checkbox" checked={onlyItalian} onChange={e => setOnlyItalian(e.target.checked)} /> Solo italiano dichiarato</label>
      <label className="mh-check"><input type="checkbox" checked={unfiltered} onChange={e => setUnfiltered(e.target.checked)} /> Mostra anche versioni senza filtri di sicurezza</label>
    </form>
    {downloads.length > 0 && <section className="section-card mh-downloads"><h3>Download</h3>{downloads.slice(0, 5).map(d => <p key={d.id} className={d.status === "failed" ? "mh-warning" : "mh-note"}>
      <strong>{d.model}</strong> su {d.machine_name}: {d.status === "running" ? (d.total_bytes ? Math.round(100 * (d.completed_bytes ?? 0) / d.total_bytes) + "% · " : "") + d.phase : d.status === "completed" ? "completato" : "non riuscito · " + d.error}</p>)}</section>}
    {error && <p role="alert" className="connection-error">{error}</p>}
    {loading && <p className="mh-muted">Lettura del catalogo…</p>}
    {data && !loading && <>
      {data.errors.map(e => <p key={e} className="mh-warning">{e}</p>)}
      {data.hidden_unfiltered > 0 && !unfiltered && <p className="mh-muted">{data.hidden_unfiltered} versioni senza filtri di sicurezza nascoste.</p>}
      {!items.length && <p className="mh-note">Nessun modello con questi filtri.</p>}
      <section className="section-card mh-machine">{items.map(item => item.source === "ollama"
        ? <OllamaCard key={item.id} item={item} hub={hub} onStarted={() => void refreshDownloads()} />
        : <HfCard key={item.id} item={item} hub={hub} onStarted={() => void refreshDownloads()} />)}</section>
      <small className="mh-muted">{data.sources}</small>
    </>}
  </div>;
}
