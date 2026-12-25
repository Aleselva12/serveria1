import { useEffect, useRef, useState } from "react";
import { runtimeRequest, type RunSnapshot, type CapabilityOperation } from "../services/runtimeApi";
import ActivityExplorer from './ActivityExplorer';

type ReadPlan = {
  id:string; objective?:string; path?:string; phase:"research"|"structure"|"done"|"blocked";
  agents?:Record<string,string>; error?:string; draft?:string; sha256?:string;
  sources?:{number:number;text:string}[];
};

function ReadPlanPanel() {
  const [open,setOpen]=useState(false);
  const [plan,setPlan]=useState<ReadPlan|null|undefined>();
  const [objective,setObjective]=useState("");
  const [path,setPath]=useState("");
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [revision,setRevision]=useState(0);
  useEffect(()=>{
    if(!open || busy)return;
    let active=true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh(){
      try {
        const row=await runtimeRequest<ReadPlan|null>("/runtime/read-plan",{cache:"no-store"});
        if(!active)return;
        setPlan(row);
        if(row && !row.error && row.phase!=="done")timer=setTimeout(refresh,4000);
      }catch(e){if(active){setPlan(undefined);setError(String(e));}}
    }
    void refresh();
    return ()=>{active=false;clearTimeout(timer);};
  },[open,busy,revision]);
  async function submit(action?:"clear"|"retry"){
    if(busy || (action==="clear" && !window.confirm("Rimuovere il piano e la bozza? Il documento originale resta intatto.")))return;
    setBusy(true); setError("");
    try {
      await runtimeRequest("/runtime/read-plan"+(action?"/"+plan?.id+"/"+action:""),{
        method:"POST",body:action?undefined:JSON.stringify({objective:objective.trim(),path:path.trim()})
      });
      setPlan(undefined);setObjective("");setPath("");setRevision(v=>v+1);
    }catch(e){setError(String(e));}
    finally{setBusy(false);}
  }
  return <details className="section-card" onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>Piano di lettura con fonti</summary>
    <p>Ricerca seleziona i passaggi e Struttura prepara una bozza. Il server riprende dalla fase salvata anche se chiudi questa pagina. Nessun invio o modifica del documento.</p>
    {error && <p role="alert">{error}</p>}
    {plan===undefined && !error && <p role="status">Attendi…</p>}
    {plan===null && <form onSubmit={e=>{e.preventDefault();void submit();}}>
      <label>File nella Libreria IA <input required maxLength={500} placeholder="Progetti/verbale.pdf" value={path} onChange={e=>setPath(e.target.value)}/></label>
      <p>TXT, Markdown, PDF o DOCX con testo fino a 12.000 caratteri.</p>
      <label>Obiettivo <textarea required maxLength={500} value={objective} placeholder="Quali scadenze sono state concordate?" onChange={e=>setObjective(e.target.value)}/></label>
      <button disabled={busy || !path.trim() || !objective.trim()}>Avvia piano</button>
    </form>}
    {plan && <>
      <h3>{plan.objective}</h3><p>{plan.path}</p>
      <p role="status">{plan.error || ({research:"1 di 2 · Ricerca dei passaggi",structure:"2 di 2 · Preparazione della bozza",done:"Bozza pronta da verificare",blocked:"Accesso sospeso"})[plan.phase]}</p>
      {plan.agents?.research && <p>Ricerca · {plan.agents.research}{plan.agents.structure && " · Struttura · "+plan.agents.structure}</p>}
      {plan.draft && <p style={{whiteSpace:"pre-wrap"}}>{plan.draft}</p>}
      {plan.sources?.map(s=><blockquote key={s.number}>Passaggio {s.number} · {s.text}</blockquote>)}
      {plan.error && plan.phase!=="blocked" && <button disabled={busy} onClick={()=>void submit("retry")}>Riprendi</button>}
      <button disabled={busy} onClick={()=>void submit("clear")}>Rimuovi piano</button>
    </>}
    <button disabled={busy} onClick={()=>{setError("");setRevision(v=>v+1);}}>Aggiorna piano</button>
  </details>;
}
type Event = import('./activityEvidence').TraceEvent;
type Diagnostics = {pending:number;dropped:number;last_error:string|null;retention_days:number;worker_alive:boolean;accepted?:number;persisted?:number;write_failures?:number};
type CoordinatorSnapshot = { mode:string; ownership_validation:{valid:boolean;count:number;duplicate_concerns:string[]}; runtime:{accepting_runs:boolean;active_runs:number;worker_slots:number}; component_bus:{components:Record<string,{status?:string;last_decision?:string;error_type?:string;last_duration_ms?:number}>;transport:string}; event_bus:{transport:string;sequence:number;authoritative_history:boolean}; permissions:{rules:number;policies:Record<string,number>;validation:{valid:boolean}}; guarantees:Record<string,boolean>; larva?:{version:number;mode:string;status:string;issues:{severity:string;code:string}[];actions_taken:string[]} };
type OperationalCapability = { id:string; name:string; description:string; actor:string; component:string; connected:boolean; effect:string; retry:string; response_mode:string; approval:string; required_inputs:string[]; permissions:{action:string;policy:string}[]; runtime:{status:string}; inference:{model:string;machine_id:string}|null; available_now:boolean; contract_version:number };
type OperationalRegistry = { version:number; source:string; count:number; available:number; capabilities:OperationalCapability[] };
export default function RuntimePanel() {
  const [runs,setRuns] = useState<RunSnapshot[]>([]);
  const [history,setHistory] = useState<RunSnapshot[]>([]);
  const [operations,setOperations] = useState<CapabilityOperation[]>([]);
  const [selectedRun,setSelectedRun] = useState("");
  const [live,setLive] = useState(true);
  const [detailLoading,setDetailLoading] = useState(false);
  const [traceError,setTraceError] = useState<string|null>(null);
  const [diagnostics,setDiagnostics] = useState<Diagnostics|null>(null);
  const [coordinator,setCoordinator] = useState<CoordinatorSnapshot|null>(null);
  const [capabilities,setCapabilities] = useState<OperationalRegistry|null>(null);
  const [events,setEvents] = useState<Event[]>([]);
  const [technical,setTechnical] = useState<Event[]>([]);
  const [eventCursor,setEventCursor] = useState(0);
  const eventCursorRef = useRef(0);
  eventCursorRef.current=eventCursor;
  const [olderCursor,setOlderCursor] = useState<string|null>(null);
  const [accepting,setAccepting] = useState(true);
  const detailRevision = useRef(0);
  const detailPending = useRef(false);
  const loadingEvents = useRef(false);
  const [pool,setPool] = useState<Record<string,unknown>>({});
  const [error,setError] = useState("");
  const [detailError,setDetailError] = useState("");
  const [busy,setBusy] = useState(false);
  const refreshing = useRef(false);
  const liveRef=useRef(live);
  liveRef.current=live;
  const selectedSnapshot = runs.find(r => r.id === selectedRun) || history.find(r => r.id === selectedRun);
  const explorerRuns = [...runs,...history.filter(h=>!runs.some(r=>r.id===h.id))];
  function changeLive(value:boolean) {
    liveRef.current=value;
    setLive(value);
    if(!value) {
      // A background request already in flight must not replace a paused sample.
      detailRevision.current++;
      detailPending.current=false;
      setDetailLoading(false);
    }
  }
  const causal = (() => {
    const timings = selectedSnapshot?.timings || {};
    const route = typeof timings.primary_route === 'string' ? timings.primary_route : null;
    const tools = Array.isArray(timings.selected_tools) ? timings.selected_tools.map(String) : [];
    const pages = Array.isArray(timings.context_pages) ? timings.context_pages.map(String) : [];
    const observations = Array.isArray(timings.inference_observations)
      ? timings.inference_observations.filter(item => item && typeof item === 'object') as Record<string,unknown>[] : [];
    return {route,tools,pages,observations};
  })();
  const timingRows = (() => {
    const timings = selectedSnapshot?.timings || {};
    const rows: {label:string;ms:number}[] = [];
    for (const [key,value] of Object.entries(timings)) {
      if (typeof value === 'number' && Number.isFinite(value) && key.endsWith('_ms')) rows.push({label:key,ms:value});
      if (key === 'models' && Array.isArray(value)) for (const item of value) {
        if (item && typeof item === 'object' && typeof (item as Record<string,unknown>).duration_ms === 'number') {
          const row=item as Record<string,unknown>;
          rows.push({label:'model:' + String(row.role || 'unknown'),ms:Number(row.duration_ms)});
        }
      }
    }
    return rows.sort((a,b)=>b.ms-a.ms).slice(0,8);
  })();
  const refreshQueued = useRef(false);
  async function refresh(force = false) {
    if (refreshing.current) { if (force) refreshQueued.current = true; return; }
    refreshing.current = true;
    try {
      // Independent views must not freeze when any single status endpoint fails.
      const results = await Promise.allSettled([
        runtimeRequest<{runs:RunSnapshot[];pool:Record<string,unknown>;accepting_runs?:boolean;traces?:{write_error:string|null;diagnostics?:Diagnostics}}>("/runtime"),
        runtimeRequest<RunSnapshot[]>("/runtime/runs?limit=30"),
        runtimeRequest<CoordinatorSnapshot>("/runtime/coordinator"),
        runtimeRequest<OperationalRegistry>("/runtime/capabilities"),
      ] as const);
      const [runtimeResult,historyResult,coordinatorResult,capabilityResult] = results;
      if (runtimeResult.status === "fulfilled") {
        const runtime = runtimeResult.value;
        setAccepting(runtime.accepting_runs !== false);
        setTraceError(runtime.traces?.write_error || null);
        setDiagnostics(runtime.traces?.diagnostics ?? null);
        setRuns(runtime.runs); setPool(runtime.pool);
      }
      if (historyResult.status === "fulfilled") setHistory(historyResult.value);
      if (coordinatorResult.status === "fulfilled") setCoordinator(coordinatorResult.value);
      if (capabilityResult.status === "fulfilled") setCapabilities(capabilityResult.value);
      const failed = results.flatMap((result,index) => result.status === "rejected"
        ? [["runtime","run recenti","coordinatore B","capability registry"][index]] : []);
      setError(failed.length ? "Aggiornamento parziale: " + failed.join(", ") + ". Alcuni dati sono precedenti all’ultimo controllo." : "");
    } catch (e) { setError(e instanceof Error ? e.message : "Runtime non disponibile."); }
    finally { refreshing.current = false; if (refreshQueued.current) { refreshQueued.current = false; void refresh(); } }
  }
  useEffect(() => { void refresh(); const timer = setInterval(() => { if (liveRef.current && (typeof document === "undefined" || !document.hidden)) void refresh(); },5000); return () => clearInterval(timer); },[]);
  useEffect(() => {
    if (!live || !selectedRun) return;
    const timer=setInterval(()=>{if(typeof document==='undefined' || !document.hidden) void inspectRun(selectedRun,true);},5000);
    return ()=>clearInterval(timer);
  },[live,selectedRun]);
  async function act(path:string, method="POST", body?:object) {
    setBusy(true);
    try {
      const result = await runtimeRequest<{status?:string;error_type?:string}>(path,{method,body:body ? JSON.stringify(body) : undefined});
      await refresh(true);
      if (result.status === "failed") setError("Azione non completata: " + result.error_type + ". Controlla il risultato prima di riprovare.");
    } catch(e) { setError(e instanceof Error ? e.message : "Operazione non riuscita."); }
    finally { setBusy(false); }
  }
  async function inspectRun(id:string, keep=false) {
    if(keep && (detailPending.current || loadingEvents.current)) return;
    const revision = ++detailRevision.current;
    detailPending.current=true;
    setSelectedRun(id); setDetailLoading(true);
    if(!keep) {setOperations([]);setEvents([]);setTechnical([]);setEventCursor(0);setOlderCursor(null);}
    setDetailError("");
    const outcomes = await Promise.allSettled([
      runtimeRequest<CapabilityOperation[]>("/runtime/operations?run_id="+encodeURIComponent(id)+"&limit=100"),
      runtimeRequest<{events:Event[];next_cursor:number}>("/runtime/domain-events?run_id="+encodeURIComponent(id)+"&limit=100&after="+(keep?eventCursorRef.current:0)),
      runtimeRequest<{events:Event[];next_before:string|null}>("/runtime/diagnostics?run_id="+encodeURIComponent(id)+"&limit=100"),
    ] as const);
    if (revision !== detailRevision.current) return;
    detailPending.current=false;
    setDetailLoading(false);
    const [entries,critical,diagnostic] = outcomes;
    if (entries.status === "fulfilled") setOperations(entries.value);
    if (critical.status === "fulfilled") {
      setEvents(previous=>keep?[...previous,...critical.value.events.filter(e=>!previous.some(p=>p.id===e.id))]:critical.value.events); setEventCursor(previous=>keep?Math.max(previous,critical.value.next_cursor):critical.value.next_cursor);
    }
    if (diagnostic.status === "fulfilled") {
      // Live refresh is a rolling window. Pause before paging so older pages
      // cannot be silently separated from newer ones by an unobserved gap.
      setTechnical(diagnostic.value.events);
      setOlderCursor(diagnostic.value.next_before);
    }
    const missing = outcomes.flatMap((result,index) => result.status === "rejected"
      ? [["operazioni","eventi critici","diagnostica tecnica"][index]] : []);
    if (missing.length) setDetailError("Dettagli parziali: " + missing.join(", ") + " non disponibili. Gli altri dati restano consultabili.");
  }
  async function loadEvents(older=false) {
    if (loadingEvents.current) return;
    loadingEvents.current = true;
    const revision = detailRevision.current;
    try {
      if (older && olderCursor) {
        const page = await runtimeRequest<{events:Event[];next_before:string|null}>("/runtime/diagnostics?run_id="+encodeURIComponent(selectedRun)+"&limit=100&before="+encodeURIComponent(olderCursor));
        if (revision === detailRevision.current) {setTechnical(previous=>[...page.events.filter(e=>!previous.some(p=>p.id===e.id)),...previous]);setOlderCursor(page.next_before);}
      } else {
        const page = await runtimeRequest<{events:Event[];next_cursor:number}>("/runtime/domain-events?run_id="+encodeURIComponent(selectedRun)+"&limit=100&after="+eventCursor);
        if (revision === detailRevision.current) {setEvents(previous=>[...previous,...page.events.filter(e=>!previous.some(p=>p.id===e.id))]);setEventCursor(previous=>Math.max(previous,page.next_cursor));}
      }
    } catch(error) {if(revision === detailRevision.current)setError(error instanceof Error ? error.message : "Eventi non disponibili.");}
    finally {loadingEvents.current = false;}
  }
  const decisionEvents = technical.filter(e => typeof e.payload?.decision === 'string');
  return <div className="runtime-panel">
    <ReadPlanPanel/>
    {error && <p role="alert">{error}</p>}
    {traceError && <p role="status">Tracce tecniche non aggiornate: {traceError}. Gli esiti persistenti sono nella sezione Run.</p>}
    <ActivityExplorer runs={explorerRuns} selected={selectedSnapshot} selectedId={selectedRun} events={[...technical,...events.filter(e=>!technical.some(t=>t.id===e.id))]} operations={operations} onSelect={id=>void inspectRun(id)} loading={detailLoading} error={[detailError, error, operations.length===100 ? "Limite di 100 operazioni raggiunto: questa vista può essere parziale." : "", diagnostics && (diagnostics.dropped>0 || (diagnostics.write_failures ?? 0)>0) ? "L’archivio diagnostico segnala perdite o errori nel processo: il percorso potrebbe essere incompleto." : ""].filter(Boolean).join(" ")} older={Boolean(olderCursor)} onOlder={()=>{changeLive(false);void loadEvents(true);}} live={live} onLive={changeLive} onRefresh={()=>{void refresh();if(selectedRun)void inspectRun(selectedRun,true);}} />
    <p className="muted">Approvazioni, note Word ed effetti da verificare sono in <a href="#notifications">Notifiche › Da decidere</a>.</p>
    <details className="runtime-secondary"><summary>Controlli operativi e diagnostica</summary>
    {coordinator && <article className="section-card"><h2>Coordinamento interno · Gruppo B</h2><p>Vista read-only: non esegue tool, non instrada richieste e non modifica worker o permessi.</p><p>Ownership stato: {coordinator.ownership_validation.valid ? 'coerente' : 'da verificare'} · {coordinator.ownership_validation.count} categorie · run attivi {coordinator.runtime.active_runs} · slot esecuzione {coordinator.runtime.worker_slots}.</p><p>Event Bus: {coordinator.event_bus.transport} · sequenza {coordinator.event_bus.sequence} · storico autorevole: {coordinator.event_bus.authoritative_history ? 'sì' : 'no'} · regole permessi {coordinator.permissions.rules}.</p><details><summary>Component Bus · {Object.keys(coordinator.component_bus.components).length} componenti osservati</summary>{Object.entries(coordinator.component_bus.components).map(([name,state])=><p key={name}><strong>{name}</strong> · {state.status || 'unknown'}{state.last_decision ? ' · '+state.last_decision : ''}{typeof state.last_duration_ms === 'number' ? ' · '+Math.round(state.last_duration_ms)+' ms' : ''}{state.error_type ? ' · '+state.error_type : ''}</p>)}</details>{coordinator.larva && <p>Larva-system v{coordinator.larva.version}: <strong>{coordinator.larva.status}</strong>{coordinator.larva.issues.length ? ' · ' + coordinator.larva.issues.map(i=>i.code).join(', ') : ' · nessuna anomalia oggettiva rilevata'}.</p>}{(!coordinator.ownership_validation.valid || !coordinator.permissions.validation.valid) && <p role="alert">Configurazione interna incoerente: controlla ownership e permessi prima di automatizzare scheduling o recovery.</p>}</article>}
    {capabilities && <article className="section-card"><h2>Capability Registry operativo</h2><p>{capabilities.available}/{capabilities.count} capability disponibili ora. La vista deriva dai contratti eseguibili reali, non da placeholder.</p><details><summary>Mostra capability</summary>{capabilities.capabilities.map(c=><div key={c.id}><strong>{c.id}</strong> · {c.runtime.status} · {c.effect} · retry {c.retry}<p>{c.description}</p><p>Componente: {c.component} · input richiesti: {c.required_inputs.join(', ') || 'nessuno'} · approval: {c.approval}</p><p>Permessi: {c.permissions.map(p=>p.action+':'+p.policy).join(' · ') || '—'}{c.inference ? ' · modello '+c.inference.model+' @ '+c.inference.machine_id : ''}</p></div>)}</details></article>}
    {diagnostics && <article className="section-card"><h2>Osservabilità</h2><p>Solo metadati · diagnostica {diagnostics.retention_days} giorni · eventi critici transazionali, senza esecuzione automatica.</p><p>Diagnostica ricevuta: {diagnostics.accepted ?? "—"} · archiviata: {diagnostics.persisted ?? "—"} · errori di scrittura: {diagnostics.write_failures ?? "—"}.</p><p>Diagnostica in coda: {diagnostics.pending} · eventi persi in questo processo: {diagnostics.dropped} · archiviatore {diagnostics.worker_alive ? 'attivo' : 'non attivo'}.</p>{(diagnostics.last_error || diagnostics.dropped>0 || (diagnostics.write_failures ?? 0)>0) && <p role="status">Diagnostica incompleta: {diagnostics.last_error || (diagnostics.dropped>0 ? 'coda satura' : 'errori archivio precedenti')}. Questo non cambia gli esiti di run e operazioni.</p>}</article>}
    {!accepting && <p role="alert">Il runtime non accetta nuove esecuzioni. Verifica gli esiti e riavvia il backend dopo aver ripristinato il database.</p>}
    <article className="section-card"><h2>Esecuzioni attive</h2><p>Un modello alla volta · coda limitata · annullamento cooperativo</p><p>Annullare ferma l’intera catena ai confini sicuri. Gli effetti già prodotti non vengono annullati e le proposte già create restano da gestire; una chiamata in corso conserva il proprio posto fino al ritorno.</p>
      {!runs.length && <p>Nessuna esecuzione attiva.</p>}
      {runs.map(r => <div key={r.id}><strong>{r.status}</strong> · {r.id.slice(0,8)} · {Math.round(r.elapsed_ms/1000)} s{r.persistence_error && <p>Stato persistente non confermato: {r.persistence_error}</p>}<p>{Object.entries(r.agents).map(([a,s])=>a+": "+s).join(" · ")}</p><button disabled={busy || ["cancelling","interrupted"].includes(r.status)} onClick={() => void act("/runtime/runs/"+r.id+"/cancel")}>Annulla</button></div>)}
      <details><summary>Pool PostgreSQL</summary><pre>{JSON.stringify(pool,null,2)}</pre></details>
    </article>
    {selectedRun && <article className="section-card"><h2>Eventi del run {selectedRun.slice(0,8)}</h2><details open><summary>Percorso orchestrazione</summary><p><strong>Stato finale</strong> · {selectedSnapshot?.status || '—'}{causal.route ? ' · route '+causal.route : ''}</p><p><strong>Context pages</strong> · {causal.pages.join(', ') || 'nessuna'}</p><p><strong>Tool esposti</strong> · {causal.tools.join(', ') || 'nessuno'}</p>{causal.observations.length ? causal.observations.map((o,i)=><p key={'inference:'+i}><strong>Inferenza {String(o.role || 'modello')}</strong> · richiesto {String(o.requested_model || '—')} · riportato {String(o.reported_model || 'non osservato')} · macchina {String(o.machine_id || '—')} · corrispondenza {o.matches_requested === true ? 'sì' : o.matches_requested === false ? 'no' : 'non verificabile'}</p>) : <p>Nessuna prova provider/modello registrata per questo run.</p>}</details>{decisionEvents.length > 0 && <details open><summary>Decisioni orchestrazione · {decisionEvents.length}</summary>{decisionEvents.map(e=><p key={'decision:'+e.id}><strong>{String(e.payload.decision)}</strong> · {e.type} · {String(e.payload.capability || e.payload.capability_id || '—')}{e.payload.error_type ? ' · '+String(e.payload.error_type) : ''}</p>)}</details>}{timingRows.length > 0 && <details open><summary>Tempi principali · top {timingRows.length}</summary>{timingRows.map(row=><p key={row.label}><strong>{row.label}</strong> · {row.ms >= 1000 ? (row.ms/1000).toFixed(2) + ' s' : Math.round(row.ms) + ' ms'}</p>)}</details>}{detailError && <p role="alert">{detailError}</p>}<p>Gli eventi critici sono fatti persistenti, non istruzioni. Il campione tecnico è best-effort e può essere incompleto o scaduto.</p><details open><summary>Eventi critici · primi {events.length} caricati</summary>{events.map(e=><div key={e.id}><strong>{e.type}</strong> · #{e.sequence} · {e.source}<small> · run componente {e.component_run_id?.slice(0,8) || '—'}</small><pre>{JSON.stringify(e.payload,null,2)}</pre></div>)}<button disabled={busy} onClick={()=>void loadEvents()}>Carica eventi successivi</button></details><details><summary>Diagnostica tecnica · {technical.length} eventi caricati</summary>{technical.map(e=><div key={e.id}><strong>{e.type}</strong> · {e.source} · {new Date(e.timestamp).toLocaleTimeString('it-IT')}<small> · componente {e.component_run_id?.slice(0,8) || '—'} · span {e.span_id?.slice(0,8) || '—'}</small><pre>{JSON.stringify(e.payload,null,2)}</pre></div>)}{olderCursor && <button onClick={()=>void loadEvents(true)}>Carica diagnostica precedente</button>}</details></article>}
    <article className="section-card"><h2>Run persistenti recenti</h2><p>Ultimi 30 run. Lo stato del run e l’esito delle singole operazioni sono distinti.</p>
      {history.map(r=><div key={r.id}><strong>{r.status}</strong> · {r.target} · {r.id.slice(0,8)} <button onClick={()=>void inspectRun(r.id)}>Vedi operazioni</button>{r.approval_ids?.length ? <p>Proposte: {r.approval_ids.join(", ")}</p> : null}</div>)}
      {selectedRun && <details open><summary>Operazioni del run {selectedRun.slice(0,8)}</summary>{!operations.length && <p>Nessuna operazione registrata in questa vista.</p>}{operations.map(o=><div key={o.id}><strong>{o.capability_id} · {o.status}</strong><p>{o.effect} · versione {o.contract_version}</p>{o.review_outcome && <p>Verifica: {o.review_outcome === "effect_verified" ? "effetto riscontrato" : "assenza di effetto riscontrata"} · {o.reviewed_by} · {o.review_note}</p>}<pre>{JSON.stringify({parametri:o.payload,risultato:o.result},null,2)}</pre></div>)}</details>}
    </article>
    <p className="muted">I permessi degli agenti per azione sono in <a href="#settings/permessi">Impostazioni › Accesso e permessi</a>.</p>
    </details>
  </div>;
}
