import { useState } from "react";
import { Archive, HardDrive, Moon, Search, ShieldCheck, ArrowDownToLine, Clock, Database } from "lucide-react";
import { modelsHubApi, type GarageState, type Hub } from "../../services/modelsHubApi";

const unit = 1024 ** 3;
const size = (n: number | null) => n == null ? "—" : (n / unit).toLocaleString("it-IT", {maximumFractionDigits: 1}) + " GiB";
const labels: Record<string, string> = {borrow:"Prova temporanea",archive:"Copia su NAS", return:"Sposta nel Garage", restore:"Carica su SSD", test:"Prova Cora", tonight:"Prova notturna", download:"Installa"};
const date = (n: number) => new Date(n*1000).toLocaleString("it-IT",{day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit"});

export default function Garage({data:g, hub, refresh, catalog}: {data:GarageState;hub:Hub;refresh:()=>void;catalog:()=>void}) {
  const [query,search] = useState("");
  const [filter,select] = useState("Tutti");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const local = hub.machines.find(m=>m.id==="local");
  const installed = (local?.models ?? []).filter(m=>m.name!=="qwen4-gguf:35b-a3b");
  const names = [...new Set([...installed.map(m=>m.name),...g.models.map(m=>m.model),...g.rejected])];
  const rows = names.map(name=>{
    const model = installed.find(m=>m.name===name);
    const copy = g.models.find(m=>m.model===name);
    const last = model?.usage?.last_used;
    const since = last ? Date.parse(last) : (g.temporary[name]?.at || 0)*1000;
    const pinned = g.protected.includes(name);
    const rejected = g.rejected.includes(name);
    const idle = !!since && Date.now()-since>30*86400000 && !pinned && !rejected && !!model;
    return {name,model,copy,last,pinned,rejected,idle};
  });
  const filters = ["Tutti","Solo NAS","Su SSD","Da valutare"];
  const visible = rows.filter(r=>r.name.toLowerCase().includes(query.trim().toLowerCase()) &&
    (filter==="Tutti" || (filter==="Solo NAS" && r.copy && !r.model) || (filter==="Su SSD" && r.model) ||
    (filter==="Da valutare" && (r.idle || r.rejected || (r.model && !r.pinned)))));
  async function act(action:string,model="",confirm=false) {
    if (action==="borrow" && !window.confirm("Caricare e provare "+model+" dal NAS? Dopo 24 ore senza uso CORA potrà liberare la copia temporanea alla prima notte disponibile. Puoi proteggerla con Tieni sul server."))return;
    if (action==="return" && !window.confirm("Verificare la copia sul NAS e rimuovere "+model+" dall’SSD? Potrai ricaricarlo dal Garage.")) return;
    setBusy(true);setError("");
    try { await modelsHubApi.manage(action,model,null,confirm || action==="return" || action==="borrow");refresh(); }
    catch (e) {setError(e instanceof Error?e.message:"Operazione non riuscita");}
    finally {setBusy(false);}
  }
  const done=g.progress.done ?? g.download?.completed_bytes ?? 0;
  const total=g.progress.total || g.download?.total_bytes || 0;
  return <div className="mg">
    <div className="mg-overview">
      <section><span><HardDrive size={17}/>Server · SSD</span><strong>{size(g.free)} liberi</strong><small>{installed.length} installati · riserva {size(g.reserve)}</small></section>
      <section><span><Database size={17}/>Garage NAS <i className={g.online?"on":""}/></span><strong>{g.online?size(g.used):"Scollegato"}</strong><small>{g.models.length} {g.models.length===1?"copia":"copie"} · limite {size(g.budget)}</small></section>
      <section><span><Moon size={17}/>Turno notturno</span><strong>{g.night?"04:45 – 06:30":"In pausa"}</strong><small>{g.queue.length} in coda · ora italiana</small></section>
    </div>
    {!g.online && <p className="mh-warning" role="status">{g.error || "NAS offline. Trasferimenti sospesi. Le copie elencate risalgono all’ultima verifica."}</p>}
    {g.partials?.filter(d=>d.days>=7).map((d,i)=><p key={i} className="mh-warning">Download incompleto da {d.days} giorni · {size(d.size)} occupati. Nessun file rimosso.</p>)}
    {error && <p className="mh-warning" role="alert">{error}</p>}
    <details className="mg-box" open={g.queue.length>0 || undefined}>
      <summary>Attività · {g.queue.length} in coda {g.history.length>0 && " · "+g.history[0].model+" — "+(g.history[0].status==="failed"?"da controllare":"ultima attività")}</summary>
      {!g.history.length && !g.queue.length && <p className="mh-muted">Qui vedrai trasferimenti, prove e risultati della notte.</p>}
      {g.queue.map(j=><div key={j.id} className="mg-job"><span><b>{j.model}</b> · {labels[j.action]} · {j.status==="running"?"in corso":"in attesa"}</span>
        {j.status==="waiting"?<button className="text-button" disabled={busy} onClick={()=>act("cancel",j.id)}>Annulla</button>:total>0?<span><progress max={total} value={done}/> {size(done)} / {size(total)}</span>:null}</div>)}
      {g.history.slice(0,8).map(j=><div className="mg-job" key={j.id}><span><b>{j.model}</b> · {labels[j.action]}<small className={j.status==="failed"?"mh-warning":""}>{j.detail}</small></span><small>{date(j.finished || j.created)}</small></div>)}
    </details>
    <section className="mg-box">
      <div className="mg-line"><h3>Libreria</h3><button className="text-button" onClick={catalog}>Apri catalogo →</button></div>
      <div className="mg-line"><div className="mg-tabs">{filters.map(f=><button key={f} aria-pressed={filter===f} onClick={()=>select(f)}>{f}</button>)}</div>
        <label className="mg-search"><Search size={16}/><input aria-label="Cerca nella libreria" value={query} placeholder="Cerca modello" onChange={e=>search(e.target.value)}/></label>
      </div>
      {!local?.reachable && <p className="mh-warning">Ollama non è raggiungibile. Stato delle copie locali non disponibile.</p>}
      {!visible.length && <p className="mh-muted">{filter==="Solo NAS"?"Nessun modello solo sul NAS. Per trasferirne uno usa “Sposta nel Garage” su un modello libero.":"Nessun modello in questa vista."}</p>}
      {visible.map(({name,model,copy,pinned,last,idle,rejected})=>{
        const pending = busy || !local?.reachable || g.queue.some(j=>j.model===name);
        const tested=model?.last_trial;
        const passed=Object.values(tested?.results || {}).filter(t=>t.status==="pass").length;
        return <article className="mg-item" key={name}>
          <div className="mg-name"><b>{name}</b>
            <small>{size(model?.size ?? copy?.size ?? null)} · {model?(copy?"SSD + NAS":"SSD"):copy?"NAS":"Non installato"}{model?.running?" · in memoria":""}</small>
            <small>{last?"Usato il "+new Date(last).toLocaleDateString("it-IT"):copy?"Verificato il "+date(copy.verified):"Nessun utilizzo registrato"}</small></div>
          <div className="mg-meta">{g.loans?.[name] && <small>Temporaneo fino almeno al {date(g.loans[name].until)}</small>}{pinned && <span className="mg-safe"><ShieldCheck size={14}/>Protetto</span>}{rejected?<span>Escluso dalle prove</span>:idle?<span>Inattivo da 30 giorni</span>:tested?<span>{passed}/4 prove superate</span>:<small>Da provare</small>}</div>
          <div className="mg-actions">
            {model && !copy && <button className="text-button" disabled={pending || !g.online} onClick={()=>act("archive",name)}><Archive size={15}/>Copia sul NAS</button>}
            {!model && copy && <button className="text-button" disabled={pending || !g.online} onClick={()=>act("restore",name)}><ArrowDownToLine size={15}/>Carica su SSD</button>}
            <details><summary aria-label={"Azioni per "+name}>Azioni</summary><div>
              {(model || copy) && !name.includes("embed") && !name.startsWith("bge-") && <>
                <button disabled={pending} onClick={()=>act("test",name)}>{model?"Prova adesso":"Carica e prova"}</button>
                {!model && copy && <button disabled={pending || !g.night || !g.online} onClick={()=>act("borrow",name)}>Prova e restituisci dopo 24 ore</button>}
                <button disabled={pending || rejected || !g.night} onClick={()=>act("tonight",name)}><Clock size={14}/>Prova di notte</button></>}
              {model && !pinned && <button disabled={pending} onClick={()=>act("pin",name)}>Tieni sul server</button>}
              {g.pinned.includes(name) && <button disabled={pending} onClick={()=>act("unpin",name)}>Togli la preferenza</button>}
              {model && !pinned && <button disabled={pending || !g.online || !!model.running} onClick={()=>act("return",name)}>Sposta nel Garage</button>}
              <button disabled={pending} onClick={()=>act(rejected?"include":"exclude",name)}>{rejected?"Riammetti alle prove":"Escludi dalle prove"}</button>
            </div></details>
          </div>
        </article>;
      })}
    </section>
    <section className="mg-box"><h3>Autonomia controllata</h3>
      <label className="mg-toggle"><input type="checkbox" checked={g.night} disabled={busy} onChange={e=>act("night","",e.target.checked)}/>Una prova per notte, solo a server libero</label>
      <label className="mg-toggle"><input type="checkbox" checked={g.auto} disabled={!g.night || busy} onChange={e=>act("auto","",e.target.checked)}/>Esplora anche il catalogo Ollama · massimo un nuovo modello da 2–8 GiB ogni 7 giorni</label>
      <p className="mh-muted">Prima le tue richieste, poi i modelli locali senza prove. CORA cerca nel Garage prima di scaricare. Salva sul NAS i candidati liberi che superano tutte e quattro le prove. Le assegnazioni restano tue.</p>
      <p className="mh-muted">I modelli iniziali e quelli assegnati sono protetti. Solo le prove temporanee confermate possono liberare l’SSD da sole, dopo 24 ore senza uso. Limite temporanei 150 GiB. La prova verifica italiano, istruzioni, JSON e strumenti.</p>
    </section>
  </div>;
}
