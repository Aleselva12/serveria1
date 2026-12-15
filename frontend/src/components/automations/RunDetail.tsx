import { useEffect, useState } from "react";
import { Background, ReactFlow, ReactFlowProvider, type NodeTypes } from "@xyflow/react";
import { ArrowLeft, Copy } from "lucide-react";
import { api } from "../../services/api";
import type { AutomationRun, ToolFlow } from "../../types/contracts";
import { carriedEdges, overlayRun, STATUS_LABEL, toCanvas, traceOf, type CatalogTool } from "./model";
import { serverTime } from "./Collection";
import { states } from "./Delivery";

type Props={
  run:AutomationRun; draft:ToolFlow; version?:number; timezone:string; status:string;
  catalog:CatalogTool[]; nodeTypes:NodeTypes; close:()=>void; copy:(graph:ToolFlow)=>void;
};
type Receipt={title:string;push_state:string;created_at:string;dismissed_at?:string;
  devices?:{label:string;state:string;attempts:number}[]};
export default function RunDetail({run,draft,version,timezone,status,catalog,nodeTypes,close,copy}:Props){
  const [delivery,set]=useState<Receipt[]>();
  const [error,fail]=useState(false);
  const [pending,count]=useState(0);
  useEffect(()=>{
    let live=true;
    api.automationEvidence(run.id).then(data=>{
      if(!live)return;
      set(data.deliveries as Receipt[]);
      count(data.proposals.filter(p=>!p.decision).length);
    }).catch(()=>{if(live)fail(true);});
    return ()=>{live=false;};
  },[run.id]);
  const graph=run.graph;
  const canvas=graph && toCanvas(graph,catalog);
  const changed=graph?.nodes.filter(n=>{
    const current=draft.nodes.find(d=>d.id===n.id);
    return !current || current.label!==n.label || current.tool_id!==n.tool_id || current.kind!==n.kind ||
      JSON.stringify(current.config)!==JSON.stringify(n.config);
  });
  const added=draft.nodes.filter(n=>!graph?.nodes.some(old=>old.id===n.id));
  const links=(g:ToolFlow)=>JSON.stringify(g.edges.map(e=>[e.source,e.target,e.label]).sort());
  return <section className="ac-detail">
    <button className="source-button ac-secondary" onClick={close}><ArrowLeft size={16}/>Torna allo storico</button>
    <h2>{run.title} · v{run.draft_version}</h2>
    <p>{status} · {run.mode==="live"?"Reale":"Prova"} · {serverTime(run.created_at,timezone)} · {timezone}</p>
    {run.error && <p className="ac-alert">{run.error}</p>}
    {run.wait_reason && <p>{run.wait_reason} {run.expires_at && " · Scadenza "+serverTime(run.expires_at,timezone)}</p>}
    {!!pending && <p>{pending} proposte da verificare in Gestione Memoria</p>}
    {graph && canvas && <>
      <div className="ac-snapshot"><ReactFlowProvider>
        <ReactFlow nodes={overlayRun(canvas.nodes,run)} edges={carriedEdges(canvas.edges,run)} nodeTypes={nodeTypes}
          nodesConnectable={false} nodesDraggable={false} elementsSelectable={false} deleteKeyCode={null}
          fitView minZoom={0.1} proOptions={{hideAttribution:true}} aria-label="Mappa storica in sola lettura"><Background gap={22}/></ReactFlow>
      </ReactFlowProvider></div>
      <details><summary>Confronta con l’editor · v{version??"–"}</summary>
        <p>Modificati o rimossi · {changed?.map(n=>n.label).join(", ")||"Nessuno"}</p>
        <p>Aggiunti · {added.map(n=>n.label).join(", ")||"Nessuno"}</p>
        <p>Collegamenti {links(graph)===links(draft)?"invariati":"modificati"}</p>
        <button className="source-button ac-secondary" onClick={()=>copy(graph)}><Copy size={15}/>Apri come nuova bozza disattivata</button>
      </details>
    </>}
    <h3>Passaggi</h3>
    {traceOf(run).map(t=><details key={t.id}><summary>{t.label} · {STATUS_LABEL[t.status]} {t.duration!=null && " · "+Math.round(t.duration)+" ms"}</summary>
      {t.note && <p>{t.note}</p>}<pre className="auto-json">{JSON.stringify(run.nodes[t.id],null,2)}</pre></details>)}
    <h3>Consegne</h3>
    {error?"Consegne non disponibili":!delivery?"Caricamento…":!delivery.length?"Nessun avviso registrato":delivery.map((d,i)=>
      <article key={i}><b>{d.title}</b> · {states[d.push_state]??d.push_state} · {serverTime(d.created_at,timezone)}
        {d.dismissed_at && " · Archiviata"}
        {d.devices?.map((a,j)=><p key={j}>{a.label} · {states[a.state]??a.state} · Tentativi {a.attempts}</p>)}
      </article>)}
    {!!delivery?.length && <small>L’accettazione del push non conferma la lettura sul dispositivo.</small>}
  </section>;
}
