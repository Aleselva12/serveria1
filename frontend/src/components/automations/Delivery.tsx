import { useEffect, useState } from "react";
import { EVENT_LABELS } from "./model";
import { toolsApi, type Dispatch } from "../../services/toolsApi";

export const states:Record<string,string> = {
  queued:"Messa in coda", rejected:"Avvio rifiutato", skipped:"Saltato", starting:"In avvio", pending:"Programmata", waiting:"In attesa di un dispositivo", sending:"Invio in corso",
  retry:"Nuovo tentativo previsto", accepted:"Accettata dal servizio push", failed:"Invio fallito",
  inbox:"Solo in Cora", legacy:"Esito storico non verificato", expired:"Scaduta", partial:"Invio parziale"
};

export function Device({value,change,inbox}:{inbox?:boolean;value:unknown;change:(id:string)=>void}){
  const [data,set] = useState<Dispatch>();
  const [failed,error] = useState(false);
  useEffect(()=>{void toolsApi.deliveries().then(set).catch(()=>error(true));},[]);
  const id=String(value??"");
  return <label>Dispositivo<select value={id} onChange={e=>change(e.target.value)}>
    <option value="">Tutti i dispositivi registrati</option>
    {inbox && <option value="inbox">Solo in Cora</option>}
    {id && id!=="inbox" && !data?.devices.some(d=>d.id===id) && <option value={id}>Dispositivo non rilevato · {id.slice(-6)}</option>}
    {data?.devices.map(d=><option key={d.id} value={d.id}>{d.label} · {d.id.slice(-6)}</option>)}
  </select>{failed?"Elenco non disponibile":data && !data.devices.length?"Attiva le notifiche sul dispositivo per ricevere le push.":""}</label>;
}

export function Delivery(){
  const [data,set] = useState<Dispatch>();
  const [failed,error] = useState(false);
  useEffect(()=>{
    let live=true;
    const load=()=>toolsApi.deliveries().then(d=>{if(live){set(d);error(false);}}).catch(()=>{if(live)error(true);});
    void load();
    const timer=setInterval(load,30000);
    return ()=>{live=false;clearInterval(timer);};
  },[]);
  return <section className="auto-content auto-practice">
    <h2>Routine di sistema</h2>
    <p>Vista protetta. Questi servizi gestiscono dati e consegne condivise. Le modifiche si fanno nelle rispettive impostazioni.</p>
    <details><summary>Manutenzione e verifiche</summary><p>Backup, collaudi e migrazioni sono gestiti dall’aggiornatore. Consulta il rapporto del rilascio in Aggiornamenti. Per le proposte e le revisioni apri Gestione Memoria.</p></details>
    {failed && <p role="alert">Dati non aggiornati. Verifica la connessione.</p>}
    {data && <>
      <p>Esecutore {data.active?"attivo":"non attivo in questo processo"} · {data.timezone} · {data.devices.length} dispositivi registrati</p>
      <article>Mail · preparazione dalle {data.nightly}, avviso dalle 08:00 (Roma). Nessun testo delle email sulla schermata di blocco.</article>
      {Object.entries(data.inbox??{}).map(([account,check])=><p key={account}>
        Posta in arrivo · account {account.toUpperCase()} · {check.ok?"controllo riuscito":"controllo fallito, verifica l’account nella pagina Mail"} · {new Date(check.at).toLocaleString("it-IT",{timeZone:data.timezone})}
      </p>)}
      <details><summary>Avvii programmati · ultimo tentativo</summary>
        {!data.schedules?.length && <p>Nessun avvio programmato.</p>}
        {data.schedules?.map(s=><article key={s.draft_id}>
          <strong>{s.title} · {s.event?EVENT_LABELS[s.event]:s.time}</strong>
          {s.last?.reason || s.last?.error || (s.last ? states[s.last.outcome] || s.last.outcome : "In attesa del primo evento")}
        </article>)}
      </details>
      <h3>Consegne recenti e programmate</h3>
      <p>“Accettata” conferma il passaggio al servizio push. Il dispositivo potrebbe essere offline.</p>
      {!data.items.length && <p>Nessuna consegna registrata.</p>}
      {data.items.map(r=><article key={r.id+(r.device||"")}>
        <strong>{r.title}</strong>{new Date(r.created_at).toLocaleString("it-IT",{timeZone:data.timezone})} · {r.label ? r.label+" "+r.device?.slice(-6) : "Cora"}
        <p>{r.dismissed_at?"Archiviata · ":""}{states[r.push_state==="expired" && r.state!=="accepted"?"expired":r.state || r.push_state] ?? "Esito sconosciuto"} {r.attempts ? "· tentativi "+r.attempts : ""}</p>
      </article>)}
    </>}
  </section>;
}
