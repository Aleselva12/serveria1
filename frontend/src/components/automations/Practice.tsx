import { useState } from "react";

// Local sandbox. No API, no run, no mutation of the draft behind this view.
const exercises = [
  ["Fine lavoro", "Alle 18 chiudi la giornata e dedicati a Cora.", "18:00", "Hai finito il lavoro, è ora di divertirti su Cora!", "18:00", "Buongiorno! È ora di iniziare una giornata di lavoro."],
  ["Visite in Romagna", "Alle 07:30 verifica il percorso prima di partire.", "07:30", "Controlla indirizzi e prima tappa del giro clienti."],
  ["Tessitura Selva", "Alle 16:30 controlla le tele per le consegne di domani.", "16:30", "Verifica colori e quantità nel magazzino tele.", "16:30", "Controlla le temperature del server."],
  ["Riepilogo mattutino", "Apri il riepilogo di ieri alle 08:00.", "08:00", "Apri Mail e leggi il riepilogo di entrambi gli account.", "03:00", "Apri Mail e leggi il riepilogo di entrambi gli account."],
  ["Telefonate", "Alle 17:15 rivedi le note delle chiamate.", "17:15", "Controlla le trascrizioni prima di aggiornare le schede clienti."],
  ["Serverdonrino", "Alle 21:00 controlla la GPU dopo le prove.", "21:00", "Guarda temperatura e VRAM della P40 in Attività."],
  ["Preventivi", "Alle 11:00 ricontrolla le bozze senza inviarle.", "11:00", "Rivedi prezzi e margini delle bozze.", "11:00", "Invia subito tutti i preventivi senza controllarli."],
  ["Backup", "Alle 08:30 verifica la copia notturna.", "08:30", "Controlla l’esito del backup del magazzino tele."],
  ["Giro nel Sud", "Alle 14:30 prepara la lista dei clienti da richiamare.", "14:30", "Consulta le schede dei clienti del Sud da ricontattare.", "04:30", "Consulta le schede dei clienti del Sud da ricontattare."],
  ["Fine settimana", "Alle 17:45 verifica gli appuntamenti di lunedì.", "17:45", "Apri il calendario e controlla le visite di lunedì."],
];

export default function Practice(){
  const [index, select] = useState(0);
  const [edits, update] = useState<Record<number,{time:string;message:string}>>({});
  const edit = edits[index];
  function change(value:{time:string;message:string}){update(old=>({...old,[index]:value}));}
  const [answers, set] = useState<Record<number,boolean>>({});
  const [name,goal,time,message,wrongTime,wrongMessage] = exercises[index];
  const checked = index in answers;
  const correct = time===(wrongTime || time) && message===(wrongMessage || message);
  const sameText = (a:string,b:string)=>a.trim().replace(/\s+/g," ").toLocaleLowerCase("it")===b.toLocaleLowerCase("it");
  const matches = (i:number)=>edits[i]?.time===exercises[i][2] && sameText(edits[i].message,exercises[i][3]);
  const fixed = exercises.filter((row,i)=>row.length>4 && matches(i)).length;
  return <section className="auto-content auto-practice">
    <h2>Allenamento · {Object.keys(answers).length}/10</h2>
    <p>Cinque flussi giusti e cinque da correggere. Nessun avviso verrà inviato.</p>
    <nav>{exercises.map(([label],i)=><button type="button" className="source-button" aria-label={label} aria-pressed={i===index} key={label} onClick={()=>select(i)}>{i+1} {i in answers?(answers[i]?"✓":"×"):""}</button>)}</nav>
    <h3>{name}</h3><p>{goal}</p>
    <div className="practice-flow"><article>Avvio <strong>{edit?.time ?? (wrongTime || time)}</strong></article><span>→</span><article>Notifica <strong>{edit?.message ?? (wrongMessage || message)}</strong></article></div>
    {!checked ? <nav>{[true,false].map(v=><button type="button" className="source-button" key={String(v)} onClick={()=>set({...answers,[index]:v===correct})}>{v?"Va bene":"Da correggere"}</button>)}</nav> :
      <><p role="status">{answers[index]?"Esatto.":"Riprova a confrontare obiettivo e flusso."} {correct?"Orario e testo corrispondono.":"Correzione consigliata"} {!correct && <strong>{time} · {message}</strong>}</p>
      {!answers[index] && <button type="button" className="source-button" onClick={()=>{
        const next={...answers}; delete next[index]; set(next);
      }}>Riprova</button>}
      {!correct && <fieldset><legend>Modifica la simulazione</legend>
        <label>Orario <input type="time" value={edit?.time??wrongTime} onChange={e=>change({time:e.target.value,message:edit?.message??wrongMessage})}/></label>
        <label> Testo <input maxLength={160} value={edit?.message??wrongMessage} onChange={e=>change({time:edit?.time??wrongTime,message:e.target.value})}/></label>
        <p aria-live="polite">{matches(index)?"Orario e testo coincidono con la soluzione proposta.":
          (edit?.time ?? wrongTime)!==time?"Controlla l’orario di partenza.":
          "Confronta il testo con la soluzione. Puoi usare parole diverse, ma il conteggio verifica la frase proposta."}</p>
      </fieldset>}
      <button className="source-button" onClick={()=>select((index+1)%exercises.length)}>Successivo →</button></>}
    <p>Risposte esatte {Object.values(answers).filter(Boolean).length} · Correzioni conformi {fixed}/5 · <button className="source-button" onClick={()=>{set({});update({});select(0);}}>Ricomincia</button></p>
  </section>;
}
