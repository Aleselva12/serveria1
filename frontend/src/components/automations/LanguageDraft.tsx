import { useEffect, useState } from "react";
import { toolsApi, type Proposal } from "../../services/toolsApi";
import type { AutomationDraft } from "../../types/contracts";
import { Device } from "./Delivery";
import { describeSchedule, scheduleOf } from "./model";

export default function LanguageDraft({accept,disabled,initialArea}:{initialArea:"personal"|"business";accept:(draft:AutomationDraft)=>boolean;disabled:boolean}){
  const [area,setArea]=useState<"personal"|"business">("personal");
  const [text,change]=useState("");
  useEffect(()=>{if(!text.trim())setArea(initialArea);},[initialArea,text]);
  const [reply,answer]=useState("");
  const [proposal,set]=useState<Proposal>();
  const [pending,wait]=useState(false);
  const [error,fail]=useState("");
  const [device,select]=useState("");
  const [all,broadcast]=useState(false);
  const preview=proposal && "draft" in proposal ? proposal : undefined;
  const question=proposal && "question" in proposal ? proposal.question : "";
  const nodes=preview?.draft.nodes ?? [];
  const schedule=scheduleOf(nodes.find(n=>n.kind==="trigger")?.config);
  const output=nodes.find(n=>n.id==="result");
  const push=output?.config.destination==="push";
  const mail=nodes.find(n=>n.id==="mail");
  const query=nodes.find(n=>["memoria","libreria"].includes(n.id));
  const destination=output?.config.destination;
  function reset(){
    set(undefined); fail(""); select(""); broadcast(false); answer("");
  }
  async function generate(){
    const request=question?text+"\nCora chiede: "+question+"\nRisposta: "+reply.trim():text.trim();
    if(request.length>2400){fail("Riduci la richiesta a 2400 caratteri inclusi i chiarimenti.");return;}
    wait(true);fail("");
    try{
      const data=await toolsApi.propose(request,area);
      reset();change(request);set(data);
    }catch(e){fail((e as Error).message);}
    finally{wait(false);}
  }
  function apply(){
    if(!preview || (push && !all && !device))return;
    const draft={...preview.draft,nodes:nodes.map(n=>n.id==="result" && push && device?
      {...n,config:{...n.config,device}}:n)};
    if(accept(draft)){reset();change("");}
  }
  return <section className="auto-content auto-practice auto-language">
    <h2>Cosa vuoi automatizzare?</h2>
    <form onSubmit={event=>{event.preventDefault();void generate();}}>
      <label>Raccolta <select disabled={pending} value={area} onChange={e=>{reset();setArea(e.target.value==="business"?"business":"personal");}}>
        <option value="personal">Personali</option><option value="business">Aziendali</option>
      </select></label>
      <label>Richiesta<textarea value={text} maxLength={2400} disabled={pending} rows={4}
        placeholder="Dal lunedì al venerdì alle 18 ricordami «È ora di divertirti su Cora!»"
        onChange={e=>{change(e.target.value);reset();}}/></label>
      {question && <label>{question}<input autoFocus value={reply} disabled={pending} onChange={e=>answer(e.target.value)}/></label>}
      {!preview && <button className="source-button" disabled={pending || !text.trim() || (!!question && !reply.trim())}>
        {pending?"Preparo e verifico…":question?"Continua":"Crea anteprima"}</button>}
    </form>
    {error && <p role="alert">{error}</p>}
    {preview && <article aria-live="polite">
      <small>Simulazione con dati fittizi · {preview.model}</small>
      <h3>{preview.draft.title}</h3>
      <p>{schedule?describeSchedule(schedule):"Avvio manuale"}
        {schedule?.account && " · "+(schedule.account==="a"?"Tessitura Selva":schedule.account==="b"?"Posta personale":"Entrambi gli account")}</p>
      {!!mail?.config.phrase && <p>Filtro letterale in oggetto o corpo · «{String(mail.config.phrase)}»</p>}
      {nodes.some(n=>n.id==="cliente") && <p>Cerca l’indirizzo dichiarato dal mittente nelle schede approvate visibili al supervisore. La raccolta non cambia i permessi. Nessuna corrispondenza non implica un nuovo cliente.</p>}
      {query && <p>{query.label} · {String(query.config.query)}</p>}
      {preview.paths.map((path,i)=><p key={i}>{preview.paths.length>1 && (i?"Se il testo manca · ":"Se il testo è presente · ")}
        {path.map(id=>nodes.find(n=>n.id===id)?.label).join(" → ")}</p>)}
      <p>{push?"Avviso push":destination==="inbox"?"Avviso in Cora":destination==="memory"?"Proposta da approvare · "+String(output?.config.memoryScope)+" · "+String(output?.config.memoryText):"Solo storico"}</p>
      {push && <>
        <Device value={device} change={id=>{select(id);broadcast(false);}}/>
        {!device && <label><input type="checkbox" checked={all} onChange={e=>broadcast(e.target.checked)}/> Confermo tutti i dispositivi registrati</label>}
      </>}
      <p>Nessun dato letto e nessuna azione eseguita durante la simulazione. Verifica che la bozza rispetti tutti i vincoli. Potrai modificarla e salvarla con avvio automatico spento.</p>
      <button type="button" className="source-button" onClick={apply} disabled={disabled || (push && !device && !all)}>Accetta e apri nell’editor</button>
      <button type="button" className="source-button" onClick={reset}>Scarta anteprima</button>
    </article>}
  </section>;
}
