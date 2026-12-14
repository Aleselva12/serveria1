import { useEffect, useState } from "react";
import { api } from "../services/api";
import "./server-register.css";

type Sample = {
  at: string; ramFreeMiB?:number; ramTotalMiB?:number; ramPercent: number; cpuPercent: number; cpuC: number | null;
  networkUp: boolean; ollama: boolean; ollamaError?: string; checked?: string;
  devices: {label:string; freeMiB:number|null; totalMiB:number|null; percent:number|null; temperatureC:number|null}[];
  models: {name:string; placement:string; context:number|null; vram:number|null}[];
  services?: {label:string; status:string}[];
};
export type ServerLog = {
  live?: Sample|null; history: Sample[]; started?:string; finished?:string; status?:string;
  calls?:{role:string; model:string|null; machine:string|null; placement:string; at:string; sampleAt:string|null}[];
  configured?:string; machine?:string; reason?:string; error?:string; partial?:boolean;
  budget?:{items:number; chars:number; reason:string};
  visible?:{at:string; role:string; text:string; truncated:boolean; earlierOmitted?:boolean}[];
  decisions?:{window:number; prompt:number; output:number; space:number; tokens:number; promptTps:number|null; samples:number; target:number; used:number; included:number; candidates:number; constraint:string}[];
  queueMs?:number;
  evidence?:{ageSeconds?:number; cpuMs?:number; rssMiB?:number; oomKills?:number};
  observationsPartial?:boolean;
  observations?:{at:string; span?:string; kind:string; status:string; rssMiB?:number; ramFreeMiB?:number; cpuMs:number; oomKills?:number}[];
  steps?:{span?:string; duration_ms?:number; at:string; name:string; status:string; error_type?:string; error_detail?:string}[];
};
const time = (at:string)=>new Date(at).toLocaleString("it-IT");
const placement:Record<string,string> = {gpu:"GPU",ram:"RAM",mixed:"RAM + GPU",unknown:"non rilevato"};
const gib = (n:number|null)=>n == null ? "?" : (n/1024).toFixed(1);
function SampleView({s}:{s:Sample}) {
  return <div className="sr-data">
    <strong>{time(s.at)}</strong>
    <div>CPU {s.cpuPercent}% · {s.cpuC ?? "—"} °C · RAM {s.ramPercent}% {s.ramFreeMiB!=null && s.ramTotalMiB!=null && `· disponibili ${gib(s.ramFreeMiB)} di ${gib(s.ramTotalMiB)} GiB`}</div>
    <div>Interfaccia di rete {s.networkUp?"attiva":"non rilevata"} · Ollama {s.ollama?"raggiungibile":s.ollamaError || "non raggiungibile"}</div>
    {s.devices.map((d,i)=><div key={i}>GPU {i+1} · {d.label} · {d.percent ?? "—"}% · {d.temperatureC ?? "—"} °C · {gib(d.freeMiB)} / {gib(d.totalMiB)} GiB liberi</div>)}
    {!s.devices.length && <div>Inventario GPU non disponibile</div>}
    {s.models.map(m=><div key={m.name}>{m.name} · {placement[m.placement]} · {m.vram == null ? "VRAM ignota" : gib(m.vram/1048576)+" GiB in VRAM"} · {m.context ?? "—"} token</div>)}
    {s.ollama && !s.models.length && <div>Nessun modello caricato</div>}
    {s.checked && <details><summary>Servizi · {time(s.checked)}</summary>{s.services?.map((x,i)=><div key={i}>{x.label} · {x.status}</div>)}</details>}
  </div>;
}

export default function ServerRegister({runId}:{runId?:string}) {
  const [open,setOpen]=useState(false);
  const [data,setData]=useState<ServerLog>();
  const [before,setBefore]=useState("");
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    setData(undefined); setFailed(false);
    if(!open) return;
    let active=true;
    let timer:number|undefined;
    async function refresh(){
      try {
        const log=await api.serverLog(runId,before ? new Date(before).toISOString() : undefined);
        if(!active)return;
        setData(log); setFailed(false);
        if(before || (runId && log.finished))return;
      } catch { if(active)setFailed(true); }
      if(active)timer=window.setTimeout(refresh,10000);
    }
    void refresh();
    return ()=>{active=false; window.clearTimeout(timer);};
  },[runId,open,before]);
  const steps=data?.steps ?? [];
  const step=[...steps].reverse().find(x=>x.error_type) ?? steps.at(-1);
  return <details className="server-register" onToggle={e=>{if(e.target===e.currentTarget)setOpen(e.currentTarget.open);}}>
    <summary>{runId?"Registro tecnico della richiesta":"Server in tempo reale e storico recente"}</summary>
    {!runId && <div><label>Storico fino al <input type="datetime-local" value={before} onChange={e=>setBefore(e.target.value)}/></label>
      {before && <button type="button" onClick={()=>setBefore("")}>Torna in diretta</button>}</div>}
    {failed && <p role="alert">Aggiornamento non riuscito. Controlla l’orario dell’ultimo campione.</p>}
    {!data && !failed && open && <p>Caricamento…</p>}
    {data && <>
      {runId && <div className="sr-data">
        <strong>{data.status} · {data.configured ?? "Modello non registrato"} · {data.machine ?? "—"}</strong>
        <div>Motivo di arresto · {data.reason || data.error || (data.status==="completed"?"Conclusione regolare":"Non documentato")}</div>
        {step && <p>{step.error_type?"Errore osservato":"Ultimo passaggio osservato"} · {step.name} · {step.status} {step.error_type} {step.error_detail}</p>}
        {!!data.calls?.length && <details><summary>Chiamate ai modelli · ultime {data.calls.length}</summary>
          {data.calls.map((c,i)=><div key={i}>{time(c.at)} · {c.role} · {c.model || "—"} · {c.machine || "—"} · {placement[c.placement]} {c.sampleAt && "(campione "+time(c.sampleAt)+")"}</div>)}</details>}
        {data.budget && <p>Recupero memoria · massimo {data.budget.items} ricordi e {data.budget.chars} caratteri · {data.budget.reason}</p>}
        {!!data.decisions?.length && <details><summary>Contesto inviato al Supervisor · ultime {data.decisions.length} valutazioni</summary>
          {data.decisions.map((d,i)=><p key={i}>
            {d.included} ricordi su {d.candidates} · stima di {d.used} token aggiunti su {d.tokens} disponibili.
            {" "}Finestra {d.window} − prompt e strumenti {d.prompt} − riserva risposta {d.output} = {d.space} liberi.
            {" "}{d.promptTps!=null ? d.promptTps+" token/s in lettura su "+d.samples+" misure" : "Velocità non calibrata"}.
            {" "}{d.target ? "Obiettivo lettura "+d.target+" s" : "Tempo libero"}{d.constraint==="time" && " · limite ridotto per il tempo previsto"}.
          </p>)}</details>}
        {data.finished && data.status && ["failed","timed_out","interrupted"].includes(data.status) &&
          <p>Le misure sono indizi, non dimostrano la causa. {data.evidence?.ageSeconds!=null ? "Ultimo campione server "+data.evidence.ageSeconds+" s prima della chiusura registrata." : "Nessun campione server nell’intervallo."}</p>}
        {!!data.observations?.length && <details><summary>Misure all’avvio e all’arresto · {data.observations.length}{data.observationsPartial?" (parziali)":""}</summary>
          <p>Coda {data.queueMs ?? "—"} ms · variazioni tra le osservazioni estreme del processo API, incluse altre attività concorrenti. CPU {data.evidence?.cpuMs ?? "—"} ms · RAM residente {data.evidence?.rssMiB ?? "—"} MiB · arresti per memoria esaurita nel gruppo API {data.evidence?.oomKills ?? "—"}.</p>
          {data.observations.map((o,i)=><div key={i}>{new Date(o.at).toISOString().slice(11,23)} UTC · {(o.span && steps.find(x=>x.span===o.span)?.name) || o.kind} · {o.status} · CPU cumulativa {o.cpuMs} ms · RAM API {o.rssMiB ?? "—"} MiB · RAM disponibile {o.ramFreeMiB ?? "—"} MiB · OOM cumulativi {o.oomKills ?? "—"}</div>)}
        </details>}
        <details><summary>Passaggi tecnici · {steps.length}{data.partial?" (parziali)":""}</summary>
          {steps.map((x,i)=><div key={i}>{time(x.at)} · {x.name} · {x.status} {x.duration_ms!=null && x.duration_ms+" ms"} {x.error_type}</div>)}</details>
        {data.visible?.map((v,i)=><details key={i}><summary>Ragionamento visibile · {v.role} · {time(v.at)}</summary>
          {(v.truncated||v.earlierOmitted)&&<p>Estratto parziale</p>}<pre>{v.text}</pre></details>)}
      </div>}
      {!runId && !before && (data.live?<SampleView s={data.live}/>:<p>Nessun campione recente disponibile.</p>)}
      <p>Modelli caricati sul server locale. La rete attiva da sola non conferma l’accesso a Internet.</p>
      <details><summary>Campioni recenti · {data.history.length} su un massimo di 60</summary>
        {data.history.map(s=><details key={s.at}><summary>{time(s.at)} {data.started && Date.parse(s.at)<Date.parse(data.started)?"· prima della richiesta":""} · {s.models.length} modelli</summary><SampleView s={s}/></details>)}
      </details>
    </>}
  </details>;
}
