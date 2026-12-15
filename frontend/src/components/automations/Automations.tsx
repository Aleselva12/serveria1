import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background, Handle, Position, ReactFlow, ReactFlowProvider, addEdge, useEdgesState, useNodesState, useReactFlow,
  type Connection, type Edge, type Node, type NodeChangeset, type EdgeChangeset, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "@fontsource/work-sans/400.css";
import "@fontsource/work-sans/500.css";
import "@fontsource/work-sans/600.css";
import "@fontsource/jetbrains-mono/400.css";
import "./automations.css";
import "./workspace.css";
import {
  Activity, AlertTriangle, ArrowLeft, Ban, Bot, Calculator, CheckCircle2, CircleDot, Copy, Download,
  Eye, Flag, GitBranch, Layers, Loader2, Maximize, Orbit, PenLine, Play, Plus, Radar, Save, Search, Settings2,
  ShieldCheck, Sparkles, Square, Trash2, Workflow, X, Zap, ZoomIn, ZoomOut,
} from "lucide-react";
import { api } from "../../services/api";
import { RunRejectedError, toolsApi } from "../../services/toolsApi";
import type { AutomationRun, DraftSummary, RunSummary, ToolEntry } from "../../types/contracts";
import {
  DAYS, EFFECTS, EVENT_LABELS, KIND_LABEL, OPERATORS, RECIPES, STATUS_LABEL, carriedEdges, catalogFrom, describeSchedule, edgeLabelFor,
  emptyDraft, explainRefs, fromCanvas, inputNames, arrange, compactTitle, linkIssue, eventFields, nodeData, overlayRun, recipeDraft, scheduleOf, toCanvas, traceOf,
  uniqueId, type CanvasData, type CatalogTool, type Effect, type Kind, type Schedule,
} from "./model";
import Collection, { serverTime } from "./Collection";
import RunDetail from "./RunDetail";
import { Delivery, Device } from "./Delivery";
import LanguageDraft from "./LanguageDraft";
import Practice from "./Practice";
import LiveServer from "./LiveServer";
import { AREAS, paramLabel, type Area } from "./toolGuide";

type FlowNodeT = Node<CanvasData, "cora">;
type Tab = "language" | "personal" | "business" | "system" | "practice" | "editor" | "runs" | "tools" | "live";
const routes={personal:"personali",business:"aziendali",system:"sistema",practice:"esercizi",language:"crea"} as const;
function readPage():Tab{
  const path=window.location.hash.split("/")[1];
  return (Object.keys(routes) as (keyof typeof routes)[]).find(k=>routes[k]===path)??"personal";
}
type Current = { id?: string; version?: number; title: string; description: string };
const ACTIVE = new Set(["queued", "running", "waiting_approval"]);

const kindIcon: Record<Kind, typeof Zap> = { trigger: Zap, tool: Workflow, condition: GitBranch, output: Flag, reminder: Flag };
const effectIcon: Record<Effect, typeof Zap> = { read: Eye, compute: Calculator, write: PenLine, delegate: Bot, none: CircleDot };
function iconFor(data: Pick<CanvasData, "kind" | "effect">) {
  return data.kind === "tool" ? effectIcon[data.effect] : kindIcon[data.kind];
}
const statusIcon = (status: string) =>
  status === "done" || status === "succeeded" ? CheckCircle2 : status === "failed" || status === "rejected" ? AlertTriangle :
  status === "cancelled" || status === "interrupted" || status === "skipped" ? Ban : status === "waiting_approval" ? ShieldCheck :
  status === "simulated" ? Sparkles : status === "running" || status === "queued" ? Loader2 : CircleDot;
const runLabel: Record<string, string> = {
  queued: "In coda", running: "In corso", waiting_approval: "Attende conferma in Attività", succeeded: "Completata",
  failed: "Non riuscita", rejected: "Rifiutata", cancelled: "Annullata", interrupted: "Interrotta",
};

function CoraNode({ data, selected }: NodeProps<FlowNodeT>) {
  const Icon = iconFor(data);
  const StatusIcon = data.status ? statusIcon(data.status) : null;
  const tag = data.kind === "tool" ? EFFECTS[data.effect].label : KIND_LABEL[data.kind];
  return (
    <div className={`auto-node kind-${data.kind} effect-${data.effect} ${selected ? "selected" : ""} ${data.status ? "status-" + data.status : ""}`}>
      {data.kind !== "trigger" && <Handle type="target" position={Position.Left} />}
      <div className="auto-node-top">
        <span><Icon size={22} /></span>
        <small>{StatusIcon ? <><StatusIcon size={11} className={data.status === "running" ? "spin" : ""} />{STATUS_LABEL[data.status!]}</> : tag}</small>
      </div>
      <strong title={data.label}>{data.kind==="output" && ["inbox","push"].includes(String(data.config.destination))?"Invia avviso":compactTitle(data.label)}</strong>
      <small title={data.subtitle}>{data.subtitle}</small>
      {data.kind !== "output" && <Handle type="source" position={Position.Right} />}
    </div>
  );
}
const nodeTypes = { cora: CoraNode };

function Editor() {
  const flow = useReactFlow<FlowNodeT, Edge>();
  const [nodes, setNodes, onNodesChangeBase] = useNodesState<FlowNodeT>([]);
  const [edges, setEdges, onEdgesChangeBase] = useEdgesState<Edge>([]);
  const [catalog, setCatalog] = useState<CatalogTool[]>([]);
  const [planned, setPlanned] = useState<ToolEntry[]>([]);
  const [drafts, setDrafts] = useState<DraftSummary[]>([]);
  const [current, setCurrent] = useState<Current>({ title: "Nuovo flusso", description: "" });
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [tab, switchTab] = useState<Tab>(readPage);
  const [collection,setCollection]=useState<"personal"|"business">(()=>readPage()==="business"?"business":"personal");
  const [zone,setZone]=useState("Europe/Rome");
  const [damaged,setDamaged]=useState<string[]>([]);
  const [snapshot,inspect]=useState<AutomationRun|null>(null);
  const [loadError,setLoadError]=useState("");
  const [overviewReady,ready]=useState(false);
  const opening=useRef(0);
  const added=useRef({key:"",time:0});
  const loadVersion=useRef(0);
  function setTab(next:Tab){
    switchTab(next);
    if(next==="personal" || next==="business")setCollection(next);
    if(next in routes){
      const hash="#automations/"+routes[next as keyof typeof routes];
      if(window.location.hash!==hash)window.history.pushState(null,"",hash);
    }else if(window.location.hash!=="#automations/editor"){
      window.history.pushState(null,"","#automations/editor");
    }
  }
  useEffect(()=>{
    function navigate(){
      if(window.location.hash.split("/")[0]!=="#automations")return;
      setCatalogOpen(false);setConfirmLive(false);
      const next=window.location.hash==="#automations/editor"?"editor":readPage();
      switchTab(next);
      if(next==="personal" || next==="business")setCollection(next);
    }
    window.addEventListener("hashchange",navigate);
    return ()=>window.removeEventListener("hashchange",navigate);
  },[]);
  const [selected, setSelected] = useState("");
  const [nodeTab, setNodeTab] = useState<"Parametri" | "Input" | "Output">("Parametri");
  const [search, setSearch] = useState("");
  const [area, setArea] = useState<"Essenziali" | Area>("Essenziali");
  const [catalogOpen, setCatalogOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [run, setRun] = useState<AutomationRun | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [historyError,setHistoryError]=useState("");
  const [input, setInput] = useState<Record<string, string>>({});
  const [confirmLive, setConfirmLive] = useState(false);
  const [lastField, setLastField] = useState<string | null>(null);
  const poll = useRef<ReturnType<typeof setTimeout> | null>(null);

  const node = nodes.find(n => n.id === selected);
  const trigger = nodes.find(n => n.data.kind === "trigger");
  const schedule = scheduleOf(trigger?.data.config);
  const inputs = useMemo(()=>inputNames(nodes),[nodes]);
  const needsEvent = !!schedule?.event && !["mail.ready","mail.problem"].includes(schedule.event) && inputs.includes("event");
  const names = inputs.filter(name=>name!=="event" || !needsEvent);
  const running = !!run && ACTIVE.has(run.status);

  const onNodesChange = useCallback((changes: NodeChangeset<FlowNodeT>) => {
    if (changes.toArray().some(c => c.type !== "select" && c.type !== "dimensions")) setDirty(true);
    onNodesChangeBase(changes);
  }, [onNodesChangeBase]);
  const onEdgesChange = useCallback((changes: EdgeChangeset<Edge>) => {
    if (changes.toArray().some(c => c.type !== "select")) setDirty(true);
    onEdgesChangeBase(changes);
  }, [onEdgesChangeBase]);

  // Keep the test input in step with the {{input.x}} names the flow uses.
  useEffect(() => {
    setInput(value => {
      const defaults = (trigger?.data.config.input ?? {}) as Record<string, unknown>;
      return Object.fromEntries(names.map(n => [n, value[n] ?? String(defaults[n] ?? "")]));
    });
  }, [names.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  function show(graph: { nodes: Parameters<typeof toCanvas>[0]["nodes"]; edges: Parameters<typeof toCanvas>[0]["edges"] }, tools = catalog) {
    const canvas = toCanvas(graph, tools);
    setNodeTab("Parametri");setLastField(null);inspect(null);setConfirmLive(false);setHistoryError("");
    const start = graph.nodes.find(n=>n.kind==="trigger");
    const defaults = (start?.config.input ?? {}) as Record<string, unknown>;
    setInput(Object.fromEntries(inputNames(canvas.nodes).map(key=>[key,String(defaults[key]??"")])));
    setNodes(canvas.nodes as FlowNodeT[]);
    setEdges(canvas.edges);
    setSelected(canvas.nodes.find(n => n.data.kind === "tool")?.id ?? canvas.nodes[0]?.id ?? "");
    setRun(null); setProblems([]);
    setTimeout(() => void flow.fitView({ padding: .22 }), 60);
  }

  async function refreshDrafts() {
    const version=++loadVersion.current;
    try{
      const data=await toolsApi.overview();
      if(version===loadVersion.current){
        setDrafts(data.drafts);setZone(data.timezone);setDamaged(data.damaged);setLoadError("");ready(true);
      }
    }catch(error){if(version===loadVersion.current)setLoadError((error as Error).message);}
  }

  async function openDraft(id:string,history=false,force=false) {
    if(running || busy)return;
    if(dirty && !force && !window.confirm("Ci sono modifiche non salvate. Aprire comunque un altro flusso?"))return;
    const token=++opening.current;
    setBusy(true);
    try{
      const d=await toolsApi.loadDraft(id);
      if(token!==opening.current)return;
      setCurrent({id:d.id,version:d.version,title:d.title,description:d.description});
      show(d);setDirty(false);setWarnings(d.warnings??[]);setRuns([]);setTab(history?"runs":"editor");
      setNotice("");
      setHistoryError("");
      const rows=await toolsApi.listRuns(id).catch(error=>{if(token===opening.current)setHistoryError(error.message);return [];});
      if(token===opening.current)setRuns(rows);
    }catch(e){setNotice((e as Error).message);}
    finally{if(token===opening.current)setBusy(false);}
  }

  async function pause(item:DraftSummary){
    if(dirty && current.id===item.id){setNotice("Salva le modifiche aperte prima di sospendere il flusso.");return;}
    if(!window.confirm("Sospendere gli avvii futuri di «"+item.title+"»? Le esecuzioni già avviate continueranno."))return;
    setBusy(true);
    try{
      const d=await toolsApi.loadDraft(item.id);
      if(d.version!==item.version)throw new Error("Versione cambiata. Aggiorna l’elenco e riprova.");
      const start=d.nodes.find(n=>n.kind==="trigger");
      if(!start || !scheduleOf(start.config)?.enabled)throw new Error("Pianificazione già disattivata.");
      start.config={...start.config,schedule:{...(start.config.schedule as Schedule),enabled:false}};
      const saved=await toolsApi.saveDraft(d);
      if(item.id===current.id){setCurrent({...current,version:saved.version});show(saved);}
      await refreshDrafts();setNotice("Avvii sospesi per «"+item.title+"».");
    }catch(e){setNotice((e as Error).message);}
    finally{setBusy(false);}
  }

  function openRecipe(index: number, tools = catalog) {
    if (dirty && !window.confirm("Ci sono modifiche non salvate. Caricare comunque la ricetta?")) return;
    const recipe = RECIPES[index];
    const draft = recipeDraft(recipe, tools);
    for(const n of draft.nodes)if(n.kind==="trigger")n.config={...n.config,area:collection};
    setCurrent({ title: draft.title, description: draft.description });
    show(draft, tools); setDirty(true); setRuns([]); setWarnings([]); setTab("editor");
    setNotice(draft.missing.length ? "Ricetta caricata: scegli il tool per " + draft.missing.join(", ") : "Ricetta caricata · salvala per provarla");
  }

  function newFlow() {
    if (dirty && !window.confirm("Ci sono modifiche non salvate. Iniziare comunque un nuovo flusso?")) return;
    setCurrent({ title: "Nuovo flusso", description: "" });
    const blank=emptyDraft();blank.nodes[0].config={area:collection};
    show(blank); setDirty(true); setRuns([]); setWarnings([]); setTab("editor");
    setNotice("Nuovo flusso: aggiungi i tool dalla libreria e collegali");
  }

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const inventory=await api.toolInventory();
        if(cancelled)return;
        setCatalog(catalogFrom(inventory.entries));
        setPlanned(inventory.entries.filter(e=>e.kind==="planned"));
      }catch(e){if(!cancelled)setNotice("Catalogo non disponibile. "+(e as Error).message);}
      if(!cancelled)setLoaded(true);
    })();
    return ()=>{cancelled=true;opening.current++;if(poll.current)clearTimeout(poll.current);};
  },[]);
  useEffect(()=>{
    if(tab==="personal" || tab==="business" || tab==="system" || !overviewReady)void refreshDrafts();
  },[tab]);

  // Run overlay: node states and flowing edges follow the run on screen.
  useEffect(() => {
    setNodes(ns => overlayRun(ns, run));
    setEdges(es => carriedEdges(es, run));
  }, [run, setNodes, setEdges]);

  function watch(runId: string) {
    if (poll.current) clearTimeout(poll.current);
    const tick = async () => {
      try {
        const fresh = await toolsApi.getRun(runId);
        setRun(fresh);
        if (ACTIVE.has(fresh.status)) { poll.current = setTimeout(tick, fresh.status === "waiting_approval" ? 4000 : 900); return; }
        setNotice("Esecuzione " + runLabel[fresh.status].toLowerCase() + (fresh.error ? ": " + fresh.error : ""));
        if (current.id || fresh.draft_id) setRuns(await toolsApi.listRuns(fresh.draft_id).catch(() => []));
      } catch (e) { setNotice((e as Error).message); poll.current = setTimeout(tick, 4000); }
    };
    void tick();
  }

  function updateNode(id: string, patch: Partial<CanvasData>) {
    setNodes(ns => ns.map(n => {
      if (n.id !== id) return n;
      const merged = { ...n.data, ...patch };
      const fresh = nodeData({ kind: merged.kind, label: merged.label, config: merged.config, tool_id: merged.toolId }, catalog);
      return { ...n, data: { ...merged, effect: fresh.effect, subtitle: fresh.subtitle } };
    }));
    setDirty(true);
  }
  const setConfig = (id: string, config: Record<string, unknown>) => updateNode(id, { config });

  function addNode(kind: Kind, tool?: CatalogTool) {
    if(running || busy)return;
    const key=tool?.id??kind;
    const time=Date.now();
    if(added.current.key===key && time-added.current.time<350)return;
    added.current={key,time};
    if (kind==="trigger" && trigger) { setCatalogOpen(false); setSelected(trigger.id); setTab("editor"); setNotice("Selezionato l’avvio già presente."); return; }
    const id = uniqueId(tool ? tool.name.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 30) || "tool" : kind, nodes.map(n => n.id));
    const right = Math.max(40, ...nodes.map(n => n.position.x));
    const data = nodeData({ kind, label: tool ? tool.title : KIND_LABEL[kind], config: kind === "condition" ? { left: "", op: "not_empty" } : kind === "reminder" ? { time: "07:30" } : {}, tool_id: tool?.id ?? null }, catalog);
    setNodes(ns => ns.some(n=>n.id===id)?ns:[...ns.map(n => ({ ...n, selected: false })), { id, type: "cora", position: { x: right + 235, y: 180 }, data, selected: true }]);
    setSelected(id); setCatalogOpen(false); setTab("editor"); setDirty(true); setNodeTab("Parametri");
    setNotice("«" + (tool ? tool.title : KIND_LABEL[kind]) + "» aggiunto: collegalo trascinando dal pallino a destra di un altro blocco al suo pallino a sinistra");
    setTimeout(() => void flow.fitView({ padding: .22 }), 60);
  }

  const onConnect = useCallback((c: Connection) => {
    const problem=linkIssue(nodes,edges,c.source,c.target);
    if(problem){setNotice(problem);return;}
    setEdges(es => {
      if(linkIssue(nodes,es,c.source,c.target))return es;
      const sourceKind = nodes.find(n => n.id === c.source)?.data.kind;
      const label = edgeLabelFor(sourceKind, es, c.source ?? "");
      return addEdge({ ...c, id: uniqueId("e", es.map(e => e.id)), type: "smoothstep", label }, es);
    });
    setDirty(true);
  }, [nodes, edges, setEdges]);

  async function save(): Promise<Current | null> {
    setBusy(true);
    try {
      const graph = fromCanvas(nodes, edges);
      const saved = await toolsApi.saveDraft({ ...current, ...graph, status: "draft" });
      const next = { id: saved.id, version: saved.version, title: saved.title, description: saved.description };
      setCurrent(next); setDirty(false); setWarnings(saved.warnings ?? []);
      await refreshDrafts().catch(() => undefined);
      setNotice("Salvato · versione " + saved.version + (saved.warnings?.length ? " · " + saved.warnings.length + " avvisi" : ""));
      return next;
    } catch (e) { setNotice((e as Error).message); return null; }
    finally { setBusy(false); }
  }

  async function execute(mode: "dry_run" | "live") {
    setConfirmLive(false);
    if (mode==="dry_run" && (dirty || !current.id) && schedule?.enabled && schedule.mode==="live") {
      setNotice("La prova salverebbe anche un avvio automatico reale. Disattiva la pianificazione o seleziona Prova a vuoto prima di procedere.");
      return;
    }
    if(needsEvent){setNotice("Per provare questo flusso serve l’evento di avvio. Usa la pianificazione in modalità Prova.");return;}
    const values = Object.fromEntries(names.map(name=>[name,input[name]??""]));
    const target = dirty || !current.id ? await save() : current;
    if (!target?.id || !target.version) return;
    setBusy(true); setProblems([]);
    try {
      const started = await toolsApi.startRun(target.id, target.version, mode, values);
      setRun(started); setTab("editor");
      setNotice(mode === "dry_run" ? "Prova avviata · i blocchi che modificano dati non partono" : "Esecuzione vera avviata");
      watch(started.id);
    } catch (e) {
      if (e instanceof RunRejectedError) { setProblems(e.problems); setNotice(e.message + " Vedi la traccia."); }
      else setNotice((e as Error).message);
    } finally { setBusy(false); }
  }

  async function stop() {
    if (!run) return;
    try { setRun(await toolsApi.cancelRun(run.id)); setNotice("Annullamento richiesto: il passaggio in corso termina prima di fermarsi"); }
    catch (e) { setNotice((e as Error).message); }
  }

  async function openRun(id: string) {
    try { const token=++opening.current;const r=await toolsApi.getRun(id);
      if(token===opening.current && r.draft_id===current.id)inspect(r);
    }
    catch (e) { setNotice((e as Error).message); }
  }

  async function duplicate() {
    if (!current.id || (dirty && !window.confirm("Duplicare la versione salvata e lasciare le modifiche non salvate?"))) return;
    try { const copy = await toolsApi.duplicateDraft(current.id); await refreshDrafts(); if (copy.id) await openDraft(copy.id, false, true); }
    catch (e) { setNotice((e as Error).message); }
  }

  async function remove() {
    if (!current.id || !current.version || !window.confirm("Eliminare definitivamente «" + current.title + "»?")) return;
    try {
      await toolsApi.deleteDraft(current.id, current.version);
      await refreshDrafts();
      setDirty(false);setCurrent({ title: "Nuovo flusso", description: "" });show(emptyDraft());setRuns([]);setTab(collection);
      setNotice("Flusso eliminato");
    } catch (e) { setNotice((e as Error).message); }
  }

  function exportFlow() {
    const blob = new Blob([JSON.stringify({ ...current, ...fromCanvas(nodes, edges) }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = (current.title || "flusso").replace(/[^\w-]+/g, "-") + ".json"; a.click();
    URL.revokeObjectURL(url);
    setNotice("Flusso esportato in JSON");
  }

  function toggleSchedule() {
    if (!trigger) { setNotice("Aggiungi un nodo di avvio per pianificare il flusso"); return; }
    const s: Schedule = schedule ?? { enabled: false, time: "08:00", days: [0, 1, 2, 3, 4, 5, 6], mode: "dry_run" };
    setConfig(trigger.id, { ...trigger.data.config, schedule: { ...s, enabled: !s.enabled } });
    setSelected(trigger.id);
    setNotice(!s.enabled ? "Pianificazione attivata: salva per renderla effettiva" : "Pianificazione disattivata: salva per confermare");
  }

  function insertRef(ref: string) {
    if (!node || !lastField) { void navigator.clipboard?.writeText(ref); setNotice(ref + " copiato: incollalo in un parametro"); return; }
    setConfig(node.id, { ...node.data.config, [lastField]: String(node.data.config[lastField] ?? "") + ref });
  }

  const q = search.trim().toLowerCase();
  const visibleTools = q
    ? catalog.filter(t => `${t.title} ${t.hint} ${t.area} ${t.name}`.toLowerCase().includes(q))
    : catalog.filter(t => area === "Essenziali" ? t.essential : t.area === area);
  const areaCount = (a: Area) => catalog.filter(t => t.area === a).length;
  const runNode = node && run ? run.nodes[node.id] : undefined;
  const trace = traceOf(run);
  const upstream = useMemo(() => {
    if (!node) return [];
    const seen = new Set<string>(), stack = [node.id];
    while (stack.length) {
      const id = stack.pop()!;
      edges.filter(e => e.target === id).forEach(e => { if (!seen.has(e.source)) { seen.add(e.source); stack.push(e.source); } });
    }
    return nodes.filter(n => seen.has(n.id) && n.data.kind !== "trigger" && n.data.kind !== "output");
  }, [node, nodes, edges]);

  const library = <>
    <div className="auto-search"><Search size={15} /><input aria-label="Cerca un blocco" placeholder="Cerca: mail, calendario, documenti…" value={search} onChange={e => setSearch(e.target.value)} /></div>
    {!q && <div className="auto-areas" role="tablist" aria-label="Aree">
      {(["Essenziali", ...AREAS.filter(a => a !== "Strumenti tecnici" && areaCount(a))] as ("Essenziali" | Area)[]).map(a =>
        <button key={a} role="tab" aria-selected={area === a} className={`source-button ${area === a ? "on" : ""}`} onClick={() => setArea(a)}>{a}</button>)}
    </div>}
    <div className="auto-base-blocks">
      {(["trigger", "condition", "output", "reminder"] as Kind[]).map(k => { const I = kindIcon[k]; return <button className="source-button" key={k} onClick={() => addNode(k)}><I size={14} />{KIND_LABEL[k]}</button>; })}
    </div>
    <div className="auto-tool-list">
      {visibleTools.map(t => { const I = effectIcon[t.effect]; return (
        <button className={`source-button effect-${t.effect}`} key={t.id} onClick={() => addNode("tool", t)} title={EFFECTS[t.effect].hint}>
          <I size={16} /><span><strong>{t.title}</strong><small>{t.hint}</small></span><Plus size={13} />
        </button>); })}
      {!visibleTools.length && <p className="auto-empty">{catalog.length ? "Nessun blocco trovato." : "Blocchi non disponibili: il server non risponde."}</p>}
    </div>
    {!q && areaCount("Strumenti tecnici") > 0 && <button className={`source-button auto-tech-link ${area === "Strumenti tecnici" ? "on" : ""}`}
      onClick={() => setArea(area === "Strumenti tecnici" ? "Essenziali" : "Strumenti tecnici")}>
      {area === "Strumenti tecnici" ? "← Torna agli essenziali" : `Strumenti tecnici (${areaCount("Strumenti tecnici")}) per programmazione e diagnosi`}</button>}
  </>;

  const levelOf = (d:DraftSummary) => {
    if (d.level) return d.level;
    const tools = d.tools?.map(id=>catalog.find(t=>t.id===id)) ?? [];
    if(tools.some(t=>t?.effect==="delegate")) return "agent";
    return tools.some(t=>/summary|summar|transcrib|ollama|model|llm/.test(t?.name??"")) ? "assisted" : "rules";
  };
  return <div className="auto-workspace">
    <main className="auto-main">
      <header className="ac-heading">
        <h1>Automazioni</h1>
        {!(["language","personal","business"] as Tab[]).includes(tab) && <button className="source-button ac-primary" disabled={busy || running} onClick={()=>setTab("language")}><Sparkles size={16}/> Crea da una frase</button>}
      </header>
      <nav className="ac-nav" aria-label="Raccolte">
        {([["personal","Personali"],["business","Aziendali"],["system","Sistema"],["practice","Esercizi"]] as const).map(([id,label])=>
          <a key={id} href={"#automations/"+routes[id]} aria-current={tab===id?"page":undefined}>{label}</a>)}
        {(nodes.length>0 || tab==="editor") && <button className="source-button" aria-pressed={["editor","tools","runs","live"].includes(tab)} onClick={()=>setTab("editor")}>Editor {dirty?"· Modifiche":""}</button>}
      </nav>
      {loadError && <p className="ac-alert" role="alert">{loadError} <button className="source-button" onClick={()=>void refreshDrafts()}>Riprova</button></p>}
      {!!damaged.length && <details className="ac-alert"><summary>Bozze non leggibili · {damaged.length}</summary>
        <p>Le altre continuano a funzionare. Controlla il registro automation_draft_read e la copia di backup prima del recupero.</p>
        {damaged.map(file=><p key={file}>{file}</p>)}</details>}
      {!overviewReady && !loadError && (tab==="personal" || tab==="business") && <p className="ac-empty" role="status">Apro la raccolta…</p>}
      {overviewReady && (tab==="personal" || tab==="business") && <Collection key={tab} list={drafts.filter(d=>(d.area??"personal")===tab)}
        level={levelOf} timezone={zone} labels={runLabel} busy={busy||running||!loaded} refresh={()=>void refreshDrafts()}
        create={newFlow} recipe={i=>openRecipe(i)} language={()=>setTab("language")} open={openDraft} pause={pause}/>}
      <div hidden={tab!=="language"}>
        <LanguageDraft initialArea={collection} disabled={running || busy || !loaded} accept={draft=>{
          if(dirty && !window.confirm("Ci sono modifiche non salvate. Sostituirle con la proposta?")) return false;
          setCurrent({title:draft.title,description:""});
          show(draft); setDirty(true); setRuns([]); setWarnings([]); setTab("editor");
          setNotice("Proposta aperta. Salva la bozza quando sei pronto. L’avvio automatico resta disattivato.");
          return true;
        }}/>
      </div>
      {tab==="system" && <Delivery/>}
      <div hidden={tab!=="practice"}><Practice/></div>
      {!(["language","personal","business","system","practice"] as Tab[]).includes(tab) && <>
      <div className="auto-flowbar">
        <div>
          <input aria-label="Nome del flusso" value={current.title} maxLength={120} onChange={e => { setCurrent(c => ({ ...c, title: e.target.value })); setDirty(true); }} />
          <small><span className={`ops-live-dot ${dirty ? "warn" : ""}`} />{dirty ? "MODIFICHE NON SALVATE" : current.version ? "SALVATO" : "NUOVO"}<span> · {nodes.length} blocchi{warnings.length ? ` · ${warnings.length} cose da sistemare` : ""}</span></small>
        </div>
        <div className="auto-actions">
          <button className="source-button" title="Esporta JSON" aria-label="Esporta JSON" onClick={exportFlow}><Download size={16} /></button>
          <button className="source-button" title="Duplica flusso" aria-label="Duplica flusso" disabled={!current.id || busy || running} onClick={() => void duplicate()}><Copy size={16} /></button>
          <button className="source-button" title="Elimina flusso" aria-label="Elimina flusso" disabled={!current.id || busy || running} onClick={() => void remove()}><Trash2 size={16} /></button>
          <button className="source-button" title="Salva" aria-label="Salva" disabled={busy} onClick={() => void save()}><Save size={16} /> Salva</button>
          <button className={`source-button auto-switch ${schedule?.enabled ? "on" : ""}`} role="switch" aria-checked={!!schedule?.enabled} aria-label="Pianificazione" onClick={toggleSchedule}><i /></button>
          <span>{schedule?.enabled ? "Parte da solo: " + describeSchedule(schedule).toLowerCase() : needsEvent ? "In attesa di attivazione" : "Parte solo a mano"}</span>
        </div>
      </div>

      <div className="auto-tabs" role="tablist" aria-label="Viste automazioni">
        {([["editor", "Flusso", Workflow], ["runs", "Storico", Activity], ["tools", "Tutti i blocchi", Layers], ["live", "Server vivo", Orbit]] as const).map(([id, label, I]) =>
          <button className="source-button" key={id} role="tab" aria-selected={tab === id} onClick={() => {inspect(null);setTab(id);}}><I size={14} />{label}{id === "runs" && <small>{runs.length}</small>}</button>)}
        <span>{running?"In corso":zone}</span>
      </div>

      </>}
      {tab === "editor" && <>
        {!!warnings.length && <details className="ac-alert"><summary>Da sistemare · {warnings.length}</summary><ul>{warnings.map((w,i)=><li key={i}>{w}</li>)}</ul></details>}
        <div className="auto-editor">
          <div className="auto-canvas">
            <div className="auto-canvas-label"><span>IL FLUSSO · TRASCINA PER SPOSTARE, COLLEGA I PALLINI</span><span>{run ? (run.mode === "live" ? "ESECUZIONE VERA · " : "PROVA · ") + runLabel[run.status].toUpperCase() : ""}</span></div>
            {!loaded && <div className="auto-loading"><Loader2 className="spin" /> Caricamento…</div>}
            <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect}
              onNodeClick={(_, n) => { setSelected(n.id); setNodeTab("Parametri"); setLastField(null); }} onPaneClick={() => setSelected("")}
              fitView fitViewOptions={{ padding: .22 }} minZoom={.25} maxZoom={1.8} deleteKeyCode={running?null:["Backspace", "Delete"]}
              nodesDraggable={!running} nodesConnectable={!running} proOptions={{ hideAttribution: true }} aria-label="Mappa del flusso di automazione">
              <Background gap={22} size={1} />
            </ReactFlow>
            <div className="auto-canvas-tools">
              <button className="source-button" disabled={running} title="Aggiungi nodo" aria-label="Aggiungi nodo" onClick={() => setCatalogOpen(true)}><Plus size={17} /></button>
              <button className="source-button" disabled={running} title="Ordina i blocchi" aria-label="Ordina i blocchi" onClick={()=>{
                setNodes(ns=>arrange(ns,edges));setDirty(true);setTimeout(()=>void flow.fitView({padding:.22}),60);
              }}><GitBranch size={16}/></button>
              <button className="source-button" title="Ingrandisci" aria-label="Ingrandisci" onClick={() => void flow.zoomIn()}><ZoomIn size={16} /></button>
              <button className="source-button" title="Riduci" aria-label="Riduci" onClick={() => void flow.zoomOut()}><ZoomOut size={16} /></button>
              <button className="source-button" title="Adatta mappa" aria-label="Adatta mappa" onClick={() => void flow.fitView({ padding: .2 })}><Maximize size={16} /></button>
              {run && !running && <button className="source-button" title="Pulisci risultati" aria-label="Pulisci risultati" onClick={() => setRun(null)}><X size={16} /></button>}
            </div>
            <div className="auto-run-buttons">
              {running
                ? <button className="source-button auto-execute" onClick={() => void stop()}><Square size={15} />Ferma</button>
                : <>
                  <button className="source-button auto-live-run" disabled={busy || needsEvent} onClick={() => setConfirmLive(true)} title="Esegue davvero le azioni"><Zap size={14} />Esegui davvero</button>
                  <button className="source-button auto-execute" disabled={busy || needsEvent} onClick={() => void execute("dry_run")}>{busy ? <Loader2 size={15} className="spin" /> : <Play size={15} />}Prova</button>
                </>}
            </div>
          </div>

          <aside className="auto-inspector">
            <div className="auto-side-label">BLOCCO SELEZIONATO <Settings2 size={13} /></div>
            {node ? <>
              <div className={`auto-inspector-icon effect-${node.data.effect}`}>{(() => { const I = iconFor(node.data); return <I size={22} />; })()}</div>
              <input className="auto-node-name" aria-label={node.data.kind==="output" && ["inbox","push"].includes(String(node.data.config.destination))?"Testo avviso":"Nome nodo"} value={node.data.label} maxLength={160} onChange={e => updateNode(node.id, { label: e.target.value })} />
              <p>{node.data.kind === "tool" ? (node.data.toolId ? EFFECTS[node.data.effect].hint : "Scegli qui sotto cosa deve fare questo blocco.") : KIND_LABEL[node.data.kind] + " · " + node.data.subtitle}</p>
              <div className="auto-node-tabs">{(["Parametri", "Input", "Output"] as const).map(t => <button className={`source-button ${nodeTab === t ? "selected" : ""}`} onClick={() => setNodeTab(t)} key={t}>{t === "Parametri" ? "Impostazioni" : t === "Input" ? "Cosa entra" : "Cosa esce"}</button>)}</div>
              {nodeTab === "Parametri" ? <Inspector event={schedule?.event} zone={zone} drafts={drafts.filter(d=>d.id!==current.id)} node={node} catalog={catalog} names={names} upstream={upstream} labels={Object.fromEntries(nodes.map(n => [n.id, n.data.label]))}
                onConfig={c => setConfig(node.id, c)} onTool={id => {
                  const tool = catalog.find(t => t.id === id);
                  updateNode(node.id, { toolId: id || null, label: tool && (node.data.label === KIND_LABEL.tool || !node.data.toolId) ? tool.title : node.data.label });
                }} onField={setLastField} onRef={insertRef} />
                : <pre className="auto-json">{runNode
                  ? JSON.stringify(nodeTab === "Input" ? runNode.input ?? (node.data.kind === "trigger" ? run?.input : null) ?? null : runNode.result ?? runNode.error ?? runNode.note ?? null, null, 2)
                  : "Ancora niente da mostrare.\nPremi «Prova» per vedere cosa entra\ne cosa esce da questo blocco."}</pre>}
              <div className="auto-node-actions">
                <button className="source-button" disabled={running || node.data.kind==="trigger"} onClick={e => {
                  if(e.detail>1)return;
                  const id = uniqueId(node.id.replace(/-\d+$/, ""), nodes.map(n => n.id));
                  setNodes(ns => [...ns, { ...node, id, selected: false, position: { x: node.position.x, y: Math.max(...ns.filter(n=>Math.abs(n.position.x-node.position.x)<210).map(n=>n.position.y))+160 }, data: { ...node.data, status: undefined, config: structuredClone(node.data.config) } }]);
                  setSelected(id); setDirty(true);
                }}><Copy size={14} />Duplica</button>
                <button className="source-button" title="Elimina nodo" aria-label="Elimina nodo" disabled={running} onClick={() => {
                  setNodes(ns => ns.filter(n => n.id !== node.id)); setEdges(es => es.filter(e => e.source !== node.id && e.target !== node.id)); setSelected(""); setDirty(true);
                }}><Trash2 size={14} /></button>
              </div>
            </> : <div className="auto-empty auto-hint">
              <p>Clicca un blocco del flusso per vederlo e cambiarlo.</p>
              <ol className="auto-steps"><li>Scegli un <b>esempio</b> o aggiungi <b>blocchi</b> dal pulsante +.</li><li><b>Collega</b> i blocchi trascinando dal pallino a destra a quello a sinistra.</li><li>Premi <b>Prova</b>: vedrai ogni passaggio illuminarsi.</li></ol>
              {warnings.length > 0 && <ul className="auto-warnings">{warnings.map(w => <li key={w}><AlertTriangle size={12} />{w}</li>)}</ul>}
            </div>}
          </aside>
        </div>

        <div className="auto-bottom">
          <section>
            <div className="auto-side-label">VALORI PER LA PROVA</div>
            <p className="auto-note">La prova può leggere dati reali. Scritture, deleghe e notifiche sono simulate.</p>
            {needsEvent && <p className="auto-note">Servono i dati dell’evento. Nel nodo Avvio abilita la pianificazione in modalità Prova, salva e attendi l’evento. I nodi di lettura useranno dati reali.</p>}
            {names.length ? <div className="auto-inputs">{names.map(n => <label key={n}>{paramLabel(n)}
              <input value={input[n] ?? ""} onChange={e => setInput(v => ({ ...v, [n]: e.target.value }))} placeholder={"valore di «" + n + "»"} /></label>)}</div>
              : !needsEvent && <p className="auto-note">Questo flusso non ha bisogno di valori iniziali: premi <b>Prova</b>.</p>}
          </section>
          <section>
            <div className="auto-side-label">COSA È SUCCESSO <span>{problems.length ? problems.length + " DA SISTEMARE" : trace.length ? trace.length + " PASSAGGI" : ""}</span></div>
            <div className="auto-log-list">
              {problems.length > 0 ? problems.map(p => <div key={p} className="status-failed"><AlertTriangle size={13} /><strong>{p}</strong></div>)
                : trace.length ? trace.map((l, i) => { const I = statusIcon(l.status); return (
                  <div key={l.id} className={"status-" + l.status} onClick={() => { setSelected(l.id); setNodeTab("Output"); }}>
                    <I size={13} className={l.status === "running" ? "spin" : ""} /><span>{String(i + 1).padStart(2, "0")}</span><strong>{l.label}</strong>
                    <small>{STATUS_LABEL[l.status]}{l.duration ? ` · ${Math.round(l.duration)} ms` : ""}{l.note ? " · " + l.note : ""}</small>
                  </div>); })
                : <div className="auto-log-empty"><Activity size={23} /><span>Ancora nessuna prova</span><small>Qui comparirà ogni passaggio, con il suo esito</small></div>}
            </div>
          </section>
        </div>
      </>}

      {tab==="runs" && snapshot && <RunDetail key={snapshot.id} run={snapshot} draft={fromCanvas(nodes,edges)}
        version={current.version} timezone={zone} status={runLabel[snapshot.status]} catalog={catalog} nodeTypes={nodeTypes}
        close={()=>inspect(null)} copy={graph=>{
          if(running || busy || (dirty && !window.confirm("Sostituire le modifiche aperte con la copia storica?")))return;
          const copy=structuredClone(graph);
          for(const n of copy.nodes)if(n.kind==="trigger" && n.config.schedule)n.config.schedule={...(n.config.schedule as Schedule),enabled:false,mode:"dry_run"};
          setCurrent({title:("Copia di "+snapshot.title).slice(0,120),description:""});show(copy);setRuns([]);setWarnings([]);setDirty(true);setTab("editor");
          setNotice("Copia storica senza avvio automatico. Controlla i parametri prima di salvarla.");
        }}/>}
      {tab === "runs" && !snapshot && <section className="auto-content">
        <div className="auto-content-head"><h2>Storico</h2><button className="source-button" disabled={!current.id} onClick={()=>{if(current.id)void toolsApi.listRuns(current.id).then(data=>{setRuns(data);setHistoryError("");}).catch(e=>setHistoryError(String(e)));}}>Aggiorna</button><span>{current.id ? "LE ULTIME VOLTE CHE QUESTO FLUSSO È PARTITO" : "SALVA IL FLUSSO PER PROVARLO"}</span></div>
        {historyError ? <p role="alert">{historyError}</p> : runs.length ? <div className="auto-run-table">{runs.map(r => { const I = statusIcon(r.status); return (
          <article key={r.id} role="button" tabIndex={0} onKeyDown={e=>{if(e.key==="Enter" || e.key===" "){e.preventDefault();void openRun(r.id);}}} className={"status-" + r.status} onClick={() => void openRun(r.id)}>
            <I size={18} /><strong>{runLabel[r.status]}</strong><span>{r.mode === "live" ? "Esecuzione vera" : "Prova"}{(r as { origin?: string }).origin === "schedule" ? " · programmata" : (r as {origin?:string}).origin==="event"?" · "+(EVENT_LABELS[r.event_type??""]??"da evento"):""}</span>
            <time>{serverTime(r.created_at,zone)}</time><small>{r.error ?? (r.status==="queued" && r.wait_reason ? r.wait_reason : r.recoveries?"Ripresa dopo riavvio":r.chain && r.chain.length>1 ? "Catena · passaggio "+r.chain.length : "Apri versione "+r.draft_version)}</small>
          </article>); })}</div>
          : <div className="auto-empty-state"><Activity size={36} /><h3>Questo flusso non è ancora partito.</h3><button className="source-button" onClick={() => setTab("editor")}><ArrowLeft size={14} />Torna al flusso</button></div>}
      </section>}

      {tab === "tools" && <section className="auto-content">
        <div className="auto-content-head"><h2>Tutti i blocchi</h2><span>{catalog.length} AZIONI CHE CORA SA FARE</span></div>
        {AREAS.filter(a => a !== "Strumenti tecnici" && areaCount(a)).map(a => <div key={a} className="auto-catalog-group">
          <div className="auto-side-label">{a.toUpperCase()} <span>{areaCount(a)}</span></div>
          <div className="auto-block-grid">{catalog.filter(t => t.area === a).map(t => <BlockCard key={t.id} tool={t} onAdd={() => addNode("tool", t)} />)}</div>
        </div>)}
        {areaCount("Strumenti tecnici") > 0 && <details className="auto-catalog-group auto-tech">
          <summary>Strumenti tecnici ({areaCount("Strumenti tecnici")}) · programmazione, struttura e diagnosi</summary>
          <div className="auto-block-grid">{catalog.filter(t => t.area === "Strumenti tecnici").map(t => <BlockCard key={t.id} tool={t} onAdd={() => addNode("tool", t)} />)}</div>
        </details>}
        {planned.length > 0 && <p className="auto-note">In arrivo: {planned.map(p => p.name.replace(/_/g, " ")).join(" · ")}</p>}
      </section>}

      {tab === "live" && <LiveServer catalog={catalog} usedTools={nodes.filter(n => n.data.toolId).map(n => n.data.toolId!)} run={run}
        drafts={drafts.length} onAdd={t => addNode("tool", t)} />}

      {notice && <div className="auto-status" role="status">{notice}<button className="source-button" aria-label="Chiudi messaggio" onClick={()=>setNotice("")}><X size={15}/></button></div>}
    </main>

    {catalogOpen && <div className="ops-modal-backdrop" onClick={() => setCatalogOpen(false)}>
      <section className="ops-modal auto-catalog-modal" role="dialog" aria-modal="true" aria-label="Aggiungi un nodo" onClick={e => e.stopPropagation()}>
        <div className="auto-content-head"><h2>Aggiungi un nodo</h2><button className="source-button" autoFocus aria-label="Chiudi catalogo" onClick={() => setCatalogOpen(false)}><X size={18} /></button></div>
        {library}
      </section>
    </div>}

    {confirmLive && <div className="ops-modal-backdrop" onClick={() => setConfirmLive(false)}>
      <section className="ops-modal" role="dialog" aria-modal="true" aria-label="Esecuzione vera" onClick={e => e.stopPropagation()}>
        <Zap size={22} /><h2>Eseguire davvero?</h2>
        <p>Questa volta le azioni partono sul serio. Quelle che modificano qualcosa e chiedono conferma si fermano in <b>Notifiche › Da decidere</b> finché non approvi.</p>
        {nodes.filter(n => n.data.kind === "tool" && (n.data.effect === "write" || n.data.effect === "delegate")).map(n =>
          <div className="ops-modal-item" key={n.id}><PenLine size={15} />{n.data.label}<small>{EFFECTS[n.data.effect].label}</small></div>)}
        <div className="auto-modal-actions">
          <button className="source-button" onClick={() => setConfirmLive(false)}>Annulla</button>
          <button className="source-button auto-execute static" onClick={() => void execute("live")}><Radar size={15} />Sì, esegui</button>
        </div>
      </section>
    </div>}
  </div>;
}

function Inspector({ event, zone, drafts, node, catalog, names, upstream, labels, onConfig, onTool, onField, onRef }: {
  event?:string; zone:string; drafts: DraftSummary[]; node: FlowNodeT; catalog: CatalogTool[]; names: string[]; upstream: FlowNodeT[]; labels: Record<string, string>;
  onConfig: (c: Record<string, unknown>) => void; onTool: (id: string) => void; onField: (f: string | null) => void; onRef: (r: string) => void;
}) {
  const config = node.data.config;
  const refs = <div className="auto-refs">
    {!!eventFields(event).length && <label>Dati dell’evento<select aria-label="Inserisci dato evento" value="" onChange={e=>{if(e.target.value)onRef("{{input.event."+e.target.value+"}}");}}>
      <option value="">Scegli un dato</option>{eventFields(event).map(([field,label])=><option key={field} value={field}>{label}</option>)}
    </select></label>}
    <small>Usa il risultato di un blocco precedente</small>
    <div>{upstream.map(u => <button className="source-button" key={u.id} onClick={() => onRef(`{{${u.id}}}`)} title={"Risultato di " + u.data.label}>{u.data.label}</button>)}
      {names.map(n => <button className="source-button input" key={n} onClick={() => onRef(`{{input.${n}}}`)} title="Valore che inserisci alla partenza">{paramLabel(n)}</button>)}
      <button className="source-button input" onClick={() => onRef("{{input.nuovo}}")} title="Un valore da chiedere alla partenza: rinomina «nuovo» come preferisci">+ valore da chiedere</button></div>
  </div>;

  if (node.data.kind === "trigger") {
    const s: Schedule = scheduleOf(config) ?? { enabled: false, time: "08:00", days: [0, 1, 2, 3, 4, 5, 6], mode: "dry_run" as const };
    const set = (patch: Partial<Schedule>) => onConfig({ ...config, schedule: { ...s, ...patch } });
    const defaults = (config.input ?? {}) as Record<string, unknown>;

    return <>
      <label className="auto-check"><input type="checkbox" checked={s.enabled} onChange={e => set({ enabled: e.target.checked })} />Avvio automatico</label>
      <div className={s.enabled ? "" : "auto-dim"}>
        <label>Quando<select value={s.event??""} onChange={e=>set({event:e.target.value,source:undefined,account:undefined,mode:"dry_run",catchup:e.target.value==="mail.received"?Math.max(10,s.catchup??10):s.catchup})}>
          <option value="">A un orario</option>
          {Object.entries(EVENT_LABELS).map(([id,title])=><option key={id} value={id}>{title}</option>)}
        </select></label>
        {s.event?.startsWith("flow.") && <label>Flusso di origine<select value={s.source??""} onChange={e=>set({source:e.target.value,mode:"dry_run"})}>
          <option value="">Scegli un flusso salvato</option>
          {drafts.map(d=><option key={d.id} value={d.id}>{d.title} · {d.id.slice(-5)}</option>)}
        </select><small>Solo esecuzioni reali. Le prove non attivano altri flussi.</small></label>}
        {s.event==="mail.received" && <label>Posta in arrivo<select value={s.account??"all"} onChange={e=>set({account:e.target.value,mode:"dry_run"})}>
          <option value="all">Entrambi gli account</option><option value="a">A · Tessitura Selva</option><option value="b">B · Personale</option>
        </select><small>Controllo ogni minuto. Il flusso riceve account e ID, senza testo della mail.</small></label>}
        {s.event && !["mail.ready","mail.problem"].includes(s.event) && <details><summary>Dati dell’evento</summary>
          <p>Nei parametri puoi usare {"{{input.event.id}}"}, {"{{input.event.type}}"} e {"{{input.event.at}}"}.</p>
          {s.event==="mail.received" && <p>{"{{input.event.account}} · {{input.event.message_id}}"}</p>}
          {["audio.completed","chat.completed","chat.failed"].includes(s.event) && <p>{"{{input.event.record_id}}"} · registrazione o conversazione.</p>}
          {s.event==="library.added" && <p>{"{{input.event.path}}"} · percorso relativo nella Libreria IA.</p>}
        </details>}
        {!s.event && <label>Orario del server<input type="time" value={s.time} onChange={e => set({ time: e.target.value })} /></label>}
        <label>Recupero in ritardo<select value={s.catchup??10} onChange={e=>set({catchup:Number(e.target.value)})}>{[1,10,30,60,180,720].filter(m=>m>1||s.event!=="mail.received").map(m=><option value={m} key={m}>{m} min</option>)}</select></label>
        <div className="auto-days">{DAYS.map((d, i) => <button key={d} className={`source-button ${s.days.includes(i) ? "on" : ""}`} onClick={() => set({ days: s.days.includes(i) ? s.days.filter(x => x !== i) : [...s.days, i] })}>{d}</button>)}</div>
        <label>Modalità<select value={s.mode} onChange={e => set({ mode: e.target.value as Schedule["mode"] })}><option value="dry_run">Prova con letture reali</option><option value="live">Dal vivo</option></select></label>
        <p className="auto-note">{s.enabled && s.event ? (["mail.ready","mail.problem"].includes(s.event)?"Un avvio al giorno dopo l’evento.":"Un avvio per evento nella finestra di recupero. Cambiare evento riporta il flusso in prova.") : s.enabled ? "Orari del server · "+zone : "Avvio automatico spento."}</p>
      </div>
      <details><summary>Organizzazione e priorità</summary>
        <label>Raccolta<select value={String(config.area??"personal")} onChange={e=>onConfig({...config,area:e.target.value})}><option value="personal">Personali</option><option value="business">Aziendali</option></select></label>
        <label>Livello<select value={String(config.level??"")} onChange={e=>onConfig({...config,level:e.target.value})}><option value="">Automatico</option><option value="rules">Deterministica</option><option value="assisted">Assistita</option><option value="agent">Agentica</option></select></label>
        <label>Priorità in coda<select value={String(config.priority??"normal")} onChange={e=>onConfig({...config,priority:e.target.value})}><option value="low">Bassa</option><option value="normal">Normale</option><option value="high">Alta</option></select></label>
        <label>Risorse per gli avvii automatici<select value={String(config.resource??"any")} onChange={e=>onConfig({...config,resource:e.target.value})}>
          <option value="any">Nessun vincolo</option><option value="idle">Runtime libero da 2 minuti</option>
          <option value="light">CPU sotto 70% e RAM sotto 85%</option><option value="gpu">GPU sotto 15%, 4 GiB liberi e RAM sotto 85%</option>
        </select></label>
        {!!config.resource && config.resource!=="any" && <label>Attesa massima in coda<select value={Number(config.waitMinutes??30)} onChange={e=>onConfig({...config,waitMinutes:Number(e.target.value)})}>{[1,5,15,30,60,180,720].map(m=><option key={m} value={m}>{m} min</option>)}</select></label>}
        <label className="auto-check"><input type="checkbox" checked={config.recover===true} onChange={e=>onConfig({...config,recover:e.target.checked})}/>Riprendi una volta dopo riavvio (solo prove o flussi senza strumenti)</label>
      </details>
      {names.length > 0 && <>
        <div className="auto-side-label sub">VALORI QUANDO PARTE DA SOLO</div>
        {names.map(n => <label key={n}>{paramLabel(n)}<input value={String(defaults[n] ?? "")} onChange={e => onConfig({ ...config, input: { ...defaults, [n]: e.target.value } })} /></label>)}
      </>}
    </>;
  }

  if (node.data.kind === "condition") {
    const op = OPERATORS.find(o => o.id === config.op);
    return <>
      <label>Cosa controllare<input value={String(config.left ?? "")} placeholder="clicca un blocco qui sotto" onFocus={() => onField("left")} onChange={e => onConfig({ ...config, left: e.target.value })} />
        {explainRefs(config.left, labels) && <small className="auto-ref-explain">{explainRefs(config.left, labels)}</small>}</label>
      <label>Regola<select value={String(config.op ?? "")} onChange={e => onConfig({ ...config, op: e.target.value })}>{OPERATORS.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}</select></label>
      {!op?.unary && <label>Confronta con<input value={String(config.right ?? "")} onFocus={() => onField("right")} onChange={e => onConfig({ ...config, right: e.target.value })} /></label>}
      <p className="auto-note">Collega due uscite: la prima diventa il ramo <b>sì</b>, la seconda il ramo <b>no</b>.</p>
      {refs}
    </>;
  }

  if (node.data.kind === "reminder") return <>
    <label>Orario del promemoria<input type="time" value={String(config.time ?? "")} onChange={e => onConfig({ ...config, time: e.target.value })} /></label>
    <Device value={config.device} change={device=>onConfig({...config,device})}/>
    <label className="auto-check"><input type="checkbox" checked={config.next_day===true} onChange={e=>onConfig({...config,next_day:e.target.checked})}/>Se l’orario è passato, usa domani</label>
    <p className="auto-note">Il nome del nodo sarà visibile nella notifica.</p>
  </>;
  if (node.data.kind === "output") return <>
    <label>Risultato<select value={String(config.destination??"run")} onChange={e=>{
      const next = {...config, destination:e.target.value} as Record<string, unknown>;
      if (next.destination !== "memory") { delete next.memoryScope; delete next.memoryText; onField(null); }
      if (next.destination !== "push") delete next.device;
      onConfig(next);
    }}>
      <option value="run">Solo storico</option><option value="inbox">Storico e Notifiche Cora</option><option value="push">Anche sul dispositivo</option>
      <option value="memory">Proponi una memoria</option>
    </select></label>
    {config.destination==="push" && <Device value={config.device} change={device=>onConfig({...config,device})}/>}
    {config.destination==="memory" ? <>
      <label>Ambito<select value={String(config.memoryScope??"")} onChange={e=>onConfig({...config,memoryScope:e.target.value})}>
        <option value="">Scegli ambito</option><option value="personale">Personale</option><option value="aziendale">Aziendale</option>
      </select></label>
      <label>Testo da proporre<textarea maxLength={2000} value={String(config.memoryText??"")} onFocus={()=>onField("memoryText")}
        placeholder="Il cliente preferisce {{input.colore}}" onChange={e=>onConfig({...config,memoryText:e.target.value})}/></label>
      {refs}
      <p className="auto-note">Indica un singolo campo, ad esempio {"{{input.colore}}"}. Dopo l’esecuzione reale, verifica la proposta in Memoria prima di salvarla.</p>
    </> : <p className="auto-note">I dati rimangono nello storico. L’avviso mostra solo il nome del nodo.</p>}
  </>;

  const tool = catalog.find(t => t.id === node.data.toolId);
  const fields = tool ? [...new Set([...Object.keys(tool.properties), ...Object.keys(config)])] : Object.keys(config);
  // Fixed split: a field never moves while the owner types in it.
  const main = fields.filter(f => !tool || tool.required.includes(f) || !(f in tool.properties));
  const extra = fields.filter(f => !main.includes(f));
  const setField = (name: string, raw: string | boolean) => {
    const type = tool?.properties[name]?.type;
    let value: unknown = raw;
    if (typeof raw === "string" && (type === "integer" || type === "number") && raw.trim() !== "" && !raw.includes("{{") && !Number.isNaN(Number(raw))) value = Number(raw);
    const next = { ...config };
    if (raw === "" && !tool?.required.includes(name)) delete next[name]; else next[name] = value;
    onConfig(next);
  };
  return <>
    <label>Cosa fa<select value={node.data.toolId ?? ""} onChange={e => onTool(e.target.value)}>
      <option value="">— scegli un'azione —</option>
      {AREAS.map(a => { const list = catalog.filter(t => t.area === a); return list.length ? <optgroup key={a} label={a}>{list.map(t => <option key={t.id} value={t.id}>{t.title}</option>)}</optgroup> : null; })}
    </select></label>
    {tool && <p className={`auto-effect-badge effect-${tool.effect}`}><b>{EFFECTS[tool.effect].label}</b> · {tool.hint}</p>}
    {main.map(field)}
    {extra.length > 0 && <details className="auto-extra" open={extra.some(f => config[f] !== undefined) || undefined}><summary>Altre opzioni ({extra.length})</summary>{extra.map(field)}</details>}
    {tool && !fields.length && <p className="auto-note">Questa azione non ha bisogno di impostazioni.</p>}
    {tool && refs}
  </>;
  function field(name: string) {
      const prop = tool?.properties[name] ?? {};
      const required = tool?.required.includes(name);
      const value = config[name];
      if (prop.type === "boolean") return <label className="auto-check" key={name}><input type="checkbox" checked={value === true} onChange={e => setField(name, e.target.checked)} />{paramLabel(name)}</label>;
      if (Array.isArray(prop.enum)) return <label key={name}>{paramLabel(name)}{required && " *"}<select value={String(value ?? "")} onChange={e => setField(name, e.target.value)}><option value="">—</option>{prop.enum.map(v => <option key={String(v)}>{String(v)}</option>)}</select></label>;
      const text = typeof value === "string" || typeof value === "number" ? String(value) : value === undefined ? "" : JSON.stringify(value);
      return <label key={name} title={prop.description}>{paramLabel(name)}{required && " *"}
        <input value={text} placeholder={prop.description ?? ""} onFocus={() => onField(name)} onChange={e => setField(name, e.target.value)} />
        {explainRefs(value, labels) && <small className="auto-ref-explain">{explainRefs(value, labels)}</small>}</label>;
  }
}

function BlockCard({ tool, onAdd }: { tool: CatalogTool; onAdd: () => void }) {
  const I = effectIcon[tool.effect];
  return <button className={`source-button auto-block effect-${tool.effect}`} onClick={onAdd} title="Aggiungi al flusso">
    <I size={18} /><span><strong>{tool.title}</strong><small>{tool.hint}</small><em>{EFFECTS[tool.effect].label}{tool.connected ? "" : " · non collegato"}</em></span><Plus size={15} />
  </button>;
}

export default function Automations() {
  return <div className="ops-page auto-page"><ReactFlowProvider><Editor /></ReactFlowProvider></div>;
}
