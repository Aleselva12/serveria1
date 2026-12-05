import { useEffect, useRef, useState } from "react";
import { modelsHubApi, type WhisperModel, type WhisperStatus } from "../../services/modelsHubApi";

export function hours(minutes: number) {
  if (minutes < 60) return `circa ${minutes} min`;
  const h = minutes / 60;
  return `circa ${h.toLocaleString("it-IT", { maximumFractionDigits: 1 })} ${h === 1 ? "ora" : "ore"}`;
}
function size(mb: number) { return mb >= 1000 ? (mb / 1000).toLocaleString("it-IT", { maximumFractionDigits: 1 }) + " GB" : mb + " MB"; }

/** Impostazioni › Modelli IA › Trascrizione: download and choose the Whisper model. */
export default function WhisperModels({ memoryBytes }: { memoryBytes?: number | null }) {
  const [data, setData] = useState<WhisperStatus | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const alive = useRef(true);

  async function load() {
    try { const next = await modelsHubApi.whisper(); if (alive.current) { setData(next); setError(""); } }
    catch (e) { if (alive.current) setError(e instanceof Error ? e.message : "Modelli di trascrizione non leggibili."); }
  }
  useEffect(() => { alive.current = true; void load(); return () => { alive.current = false; }; }, []);
  const downloading = data?.download?.status === "running";
  useEffect(() => {
    if (!downloading) return;
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [downloading]);

  async function act(model: WhisperModel, kind: "download" | "activate") {
    setBusy(model.model); setError(""); setNotice("");
    try {
      if (kind === "download") { await modelsHubApi.whisperDownload(model.model); setNotice(`Download di ${model.label} avviato. Al termine resta da scegliere: non diventa attivo da solo.`); }
      else { const result = await modelsHubApi.whisperActivate(model.model); setNotice(`${model.label} è ora il modello di trascrizione. ${result.note}`); }
    } catch (e) { setError(e instanceof Error ? e.message : "Operazione non riuscita."); }
    finally { setBusy(""); void load(); }
  }

  const job = data?.download;
  return <div className="mh-whisper">
    <p className="mh-muted">Whisper trasforma l'audio in testo. È separato dai modelli che scrivono: questi servono solo per le trascrizioni. {data?.note}</p>
    {error && <p role="alert" className="connection-error">{error}</p>}
    {notice && <p role="status" className="mh-note">{notice}</p>}
    {job && job.status === "running" && <p role="status" className="mh-note">Download di {job.model} in corso: {((job.downloaded_bytes ?? 0) / 1e6).toFixed(0)} MB di circa {(job.expected_bytes / 1e6).toFixed(0)} MB.</p>}
    {job && job.status === "failed" && <p role="alert" className="mh-warning">Download di {job.model} non riuscito: {job.error}</p>}
    {!data && !error && <p className="mh-muted">Lettura dei modelli di trascrizione…</p>}
    {data && <div className="mh-whisper-list">{data.models.map(model => {
      const tight = memoryBytes ? model.ram_gb * 1024 ** 3 > memoryBytes * 0.5 : false;
      return <section key={model.model} className={"section-card mh-whisper-card" + (model.active ? " active" : "")}>
        <div className="mh-model-head">
          <strong>{model.label}</strong>
          {model.active ? <span className="pill success">Attivo</span> : model.installed ? <span className="pill">Scaricato</span> : null}
        </div>
        <p className="mh-desc">{model.quality}</p>
        <div className="mh-chips">
          <span className="mh-chip neutral">{size(model.disk_mb)} su disco</span>
          <span className={"mh-chip " + (tight ? "no" : "neutral")}>{model.ram_gb.toLocaleString("it-IT")} GB di memoria</span>
          <span className="mh-chip neutral" title={model.measured ? "Misurato su questo server" : "Stima per questo server, non ancora misurata"}>1 ora di audio: {hours(model.hour_minutes)}{model.measured ? " (misurato)" : " (stima)"}</span>
        </div>
        {tight && <p className="mh-warning">Occupa molta della memoria del server: mentre trascrive, gli altri modelli rallentano.</p>}
        {!model.active && <div className="mh-actions">
          {model.installed
            ? <button className="solid-button" disabled={!!busy} onClick={() => void act(model, "activate")}>{busy === model.model ? "Controllo dei file…" : "Usa per le trascrizioni"}</button>
            : <button className="text-button" disabled={!!busy || downloading} onClick={() => void act(model, "download")}>{busy === model.model ? "Avvio…" : downloading && job?.model === model.model ? "Download in corso…" : "Scarica sul server"}</button>}
        </div>}
      </section>;
    })}</div>}
    {data?.loaded && <p className="mh-muted">In memoria adesso: {data.loaded.model.split("/").pop()} ({data.loaded.device}, {data.loaded.compute_type}).</p>}
  </div>;
}
