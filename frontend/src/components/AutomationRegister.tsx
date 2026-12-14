import { useState } from "react";
import { api } from "../services/api";

type Row = {source:"automation"|"runtime"; id:string; target:string; status:string; created_at:string; mode?:string; pending?:number};
export type Page = {items:Row[]; more:boolean};
type Proposal = {node:string; title:string; scope:string; content:string; fingerprint:string;
  decision:null|{card_id:string|null; state:string|null; decided_at:string; fingerprint:string}};
export type Evidence = {
  literal:{title:string; draft_version:number; id:string; status:string; mode:string; origin:string; created_at:string; finished_at:string|null};
  report:{counts:Record<string,number>; outputs:{label:string;result:unknown}[]; reason:unknown; failed:string[]; delivery_states:Record<string,number>};
  deliveries:unknown[]; proposals:Proposal[];
};

const labels:Record<string,string> = {
  succeeded:"Completata", completed:"Completata", failed:"Errore", running:"In corso", cancelled:"Annullata",
  interrupted:"Interrotta", queued:"In coda", waiting_approval:"Da autorizzare", rejected:"Rifiutata",
  simulated:"Simulati", skipped:"Saltati", done:"Eseguiti", pending:"In attesa", waiting:"In attesa",
  inbox:"Solo Cora", expired:"Scaduta", sent:"Inviata", archived:"Archiviata", approved:"Approvata",
  manual:"Manuale", event:"Evento", schedule:"Orario", draft:"Bozza"
};
const label = (v:string)=>labels[v] || v;
const date = (v:string)=>new Date(v).toLocaleString("it-IT");
const counts = (v:Record<string,number>)=>Object.entries(v).map(([k,n])=>label(k)+" "+n).join(" · ");
const raw = (v:unknown)=><pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:320,overflow:"auto"}}>{JSON.stringify(v,null,2)}</pre>;

export default function AutomationRegister({source,onRuntime}:{source?:string;onRuntime?:(id:string)=>void}) {
  const [page,setPage]=useState<Page|null>(null);
  const [item,setItem]=useState<Evidence|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [view,setView]=useState("all");
  const [offset,setOffset]=useState(0);
  async function perform(task:()=>Promise<void>){
    setBusy(true);setError("");
    try { await task(); } catch(e){setError(e instanceof Error?e.message:"Registro non disponibile");}
    finally {setBusy(false);}
  }
  async function load(filter:string,start:number){
    const data=await api.archive(filter,start);
    setPage(data);setView(filter);setOffset(start);setItem(null);
  }
  function open(id:string){
    setItem(null);
    void perform(async()=>setItem(await api.automationEvidence(id)));
  }
  function decide(id:string,p:Proposal,action:"approve"|"reject"){
    void perform(async()=>{
      await api.reviewProposal(id,p.node,p.fingerprint,action);
      setItem(null);
      setItem(await api.automationEvidence(id));
      if(page) setPage(await api.archive(view,offset));
    });
  }
  const run=item?.literal;
  return <section style={{overflowWrap:"anywhere"}} aria-busy={busy}>
    {source ? <button type="button" disabled={busy} onClick={()=>open(source)}>Fonte automatica</button> :
      <button type="button" disabled={busy} onClick={()=>void perform(()=>load(view,offset))}>
        {page?"Aggiorna cronologia":"Cronologia e proposte di memoria"}
      </button>}
    {error && <p role="alert">{error}</p>}
    {page && <>
      <select aria-label="Filtra cronologia" value={view} disabled={busy} onChange={e=>void perform(()=>load(e.target.value,0))}>
        <option value="all">Tutte le esecuzioni</option><option value="automation">Automazioni</option>
        <option value="runtime">Agenti</option><option value="pending">Proposte da verificare</option>
      </select>
      {page.items.length===0 && <p>Nessun risultato in questa pagina.</p>}
      <ol>{page.items.map(row=><li key={row.source+row.id}>
        <button type="button" disabled={busy} onClick={()=>{
          if(row.source==="runtime"){setItem(null);onRuntime?.(row.id);}else open(row.id);
        }}>
          {date(row.created_at)} · {row.source==="runtime"?"Agente":row.mode==="dry_run"?"Prova":"Automazione"} · {row.target} · {label(row.status)}
          {row.pending ? " · Da verificare ("+row.pending+")":""}
        </button>
      </li>)}</ol>
      {offset>0 && <button type="button" disabled={busy} onClick={()=>void perform(()=>load(view,offset-20))}>Precedenti</button>}
      {page.more && <button type="button" disabled={busy} onClick={()=>void perform(()=>load(view,offset+20))}>Successive</button>}
    </>}
    {run && item && <article>
      <h3>{run.title} · v{run.draft_version}</h3>
      <p>{run.mode==="dry_run"?"Simulazione":"Esecuzione reale"} · {label(run.origin)} · {label(run.status)}</p>
      <p>{date(run.created_at)} {run.finished_at && " → "+date(run.finished_at)}</p>
      <p>{counts(item.report.counts)}</p>
      {item.report.failed.length>0 && <p>Errore in {item.report.failed.join(", ")}</p>}
      {item.report.reason!=null && raw(item.report.reason)}
      {item.report.outputs.map((out,i)=><details key={i}><summary>Risultato · {out.label}</summary>{raw(out.result)}</details>)}
      {item.deliveries.length>0 && <details><summary>Notifiche · {counts(item.report.delivery_states)}</summary>
        <p>Il push inviato non conferma la lettura.</p>{raw(item.deliveries)}</details>}
      <details><summary>Registro letterale</summary>{raw(run)}</details>
      {item.proposals.map(p=><article key={p.node}>
        <h4>{p.title} · {p.scope}</h4>
        <blockquote style={{whiteSpace:"pre-wrap"}}>{p.content}</blockquote>
        {p.decision ? <p>{p.decision.fingerprint!==p.fingerprint?"Fonte cambiata":p.decision.card_id?label(p.decision.state||""):"Scartata"} · {date(p.decision.decided_at)}</p> :
          <>
            <p>Verifica la fonte e l’ambito. L’approvazione salva una deduzione utilizzabile dagli agenti in questo ambito.</p>
            <button type="button" disabled={busy} onClick={()=>decide(run.id,p,"approve")}>Approva e salva</button>
            <button type="button" disabled={busy} onClick={()=>decide(run.id,p,"reject")}>Scarta</button>
          </>}
      </article>)}
    </article>}
  </section>;
}
