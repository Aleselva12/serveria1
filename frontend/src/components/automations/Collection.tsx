import { useState } from "react";
import { Activity, AlertTriangle, BookOpen, Bot, ChevronRight, Clock, FilePlus2, Pause, RefreshCw, Search, Sparkles, Workflow, Zap } from "lucide-react";
import type { DraftSummary } from "../../types/contracts";
import { describeSchedule, RECIPES, scheduleOf } from "./model";

const levels = [
  ["rules","Deterministiche","Seguono regole definite",Workflow],
  ["assisted","Assistite","Usano un modello per un passaggio",Sparkles],
  ["agent","Agentiche","Delegano un compito a un agente",Bot],
] as const;

export function serverTime(iso:string,zone:string){
  return new Date(iso).toLocaleString("it-IT",{timeZone:zone,day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"});
}

type Props={
  list:DraftSummary[]; timezone:string; busy:boolean; level:(d:DraftSummary)=>string;
  labels:Record<string,string>; refresh:()=>void; open:(id:string,history:boolean)=>void;
  pause:(item:DraftSummary)=>void; create:()=>void; recipe:(index:number)=>void; language:()=>void;
};
function issue(d:DraftSummary){
  return d.invalid || d.issues || ["failed","expired","rejected","skipped"].includes(d.last_start??"") ||
    ["failed","rejected","interrupted","waiting_approval"].includes(d.last_run?.status??"");
}
export default function Collection({list,timezone,busy,level,labels,refresh,open,pause,create,recipe,language}:Props){
  const [query,search]=useState("");
  const [filter,choose]=useState("all");
  const visible=list.filter(d=>d.title.toLocaleLowerCase("it").includes(query.trim().toLocaleLowerCase("it")) &&
    (filter==="all" || (filter==="issue"?issue(d):filter==="on"?d.schedule?.enabled:!d.schedule?.enabled)));
  return <section className="ac-collection">
    <div className="ac-create">
      <button className="source-button ac-prompt" onClick={language}><Sparkles size={21}/><span><b>Descrivi un’automazione</b>
        <small>Scrivi cosa deve succedere e verifica la simulazione</small></span><ChevronRight size={18}/></button>
      <button className="source-button ac-secondary" disabled={busy} onClick={create}><FilePlus2 size={17}/>Editor vuoto</button>
    </div>
    <details className="ac-recipes"><summary><BookOpen size={16}/> Parti da un esempio</summary>
      <div>{RECIPES.map((r,i)=><button key={r.id} disabled={busy} className="source-button" onClick={()=>recipe(i)}><b>{r.name}</b><small>{r.description}</small></button>)}</div>
    </details>
    <div className="ac-filter">
      <label><Search size={17}/><input aria-label="Cerca automazioni" placeholder="Cerca per nome" value={query} onChange={e=>search(e.target.value)}/></label>
      <select aria-label="Filtra automazioni" value={filter} onChange={e=>choose(e.target.value)}>
        <option value="all">Tutte ({list.length})</option><option value="on">Programmate</option><option value="off">Avvio spento</option>
        <option value="issue">Da verificare ({list.filter(issue).length})</option>
      </select>
      <button className="source-button" aria-label="Aggiorna elenco" disabled={busy} onClick={refresh}><RefreshCw size={16}/></button>
    </div>
    <p className="ac-zone"><Clock size={13}/> Orari del server · {timezone}</p>
    {!visible.length && <div className="ac-empty">{list.length?"Nessun risultato. Cambia il filtro o il nome cercato.":"Nessuna automazione in questa raccolta. Descrivine una o scegli un esempio."}</div>}
    {levels.map(([id,title,help,Icon])=>{
      const group=visible.filter(d=>level(d)===id);
      if(!group.length)return null;
      return <details className="ac-group" key={id} open>
        <summary><Icon size={17}/>{title}<span>{group.length}</span><small>{help}</small></summary>
        {group.map(d=>{
          const s=scheduleOf({schedule:d.schedule}), last=d.last_run;
          const state=d.invalid?"Configurazione non valida":s?.enabled?s.mode==="live"?"Attiva":"In prova":s?"In pausa":"Manuale";
          const startIssue=["failed","expired","rejected","skipped"].includes(d.last_start??"");
          return <article className="ac-row" key={d.id}>
            <button type="button" className="source-button ac-open" disabled={busy} onClick={()=>open(d.id,false)}>
              <span className="ac-symbol">{issue(d)?<AlertTriangle size={17}/>:s?.event?<Zap size={17}/>:<Workflow size={17}/>}</span>
              <span><b title={d.title}>{d.title}</b><small>{s?describeSchedule(s):"Su richiesta"} · v{d.version}</small></span>
            </button>
            <div><span className={"ac-badge "+(s?.enabled?s.mode:"")}>{state}</span>
              {d.next_start && <small>Prossima · {serverTime(d.next_start,timezone)}</small>}
              {startIssue && <small className="ac-alert">Avvio da verificare in Sistema</small>}
              {!!d.issues && <small className="ac-alert">{d.issues} avvisi nella bozza</small>}</div>
            <button type="button" className="source-button ac-history" disabled={busy} onClick={()=>open(d.id,true)}>
              <Activity size={16}/><span>{last?(labels[last.status]??last.status):"Storico"}
              <small>{last?(last.mode==="dry_run"?"Prova":"Reale")+" · "+serverTime(last.created_at,timezone):"Mai eseguita"}</small></span></button>
            {s?.enabled && <button className="source-button ac-pause" disabled={busy} onClick={()=>pause(d)} aria-label={"Sospendi "+d.title}><Pause size={15}/>Pausa</button>}
          </article>;
        })}
      </details>;
    })}
  </section>;
}
