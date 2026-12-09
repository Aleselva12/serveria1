import { useEffect, useMemo, useState } from "react";

type Sample = { ttft_s?: number; prompt_tps?: number; gpu_mib?: number };
type Benchmark = { backend?: string; version?: string; context?: number; warm_tps?: number; samples?: Sample[]; gpu_mib?: number; embedding_s?: number; embedding_dim?: number; checks?: Record<string, boolean> };
type Row = { id: string; gb: number; tier: number; categories: string[]; strength: string; notes: string; status: string; detail?: string; result?: Benchmark };
type Report = { updated_at: string; models: Row[] };

const LABELS: Record<string, string> = {
  pending: "In attesa", baseline: "Misura precedente", downloading: "Download", testing: "In prova",
  done: "Misurato", failed: "Errore", deferred: "Rinviato",
};
const TIERS: Record<number, string> = {8: "< 8 GB", 16: "8–<16 GB", 24: "16–<24 GB", 40: "24–<40 GB", 60: "40–<60 GB · speciale", 110: "60–<110 GB · speciale"};
const number = (value: number | undefined, digits = 1) =>
  typeof value === "number" && Number.isFinite(value) ? value.toLocaleString("it-IT", { maximumFractionDigits: digits }) : "—";

function BenchRow({ row }: { row: Row }) {
  const result = row.result;
  const samples = result?.samples ?? [];
  const last = samples.at(-1);
  const gpu = last?.gpu_mib ?? result?.gpu_mib;
  return <tr>
    <th scope="row"><strong>{row.id}</strong><small>{row.categories.join(" · ")}</small></th>
    <td>{TIERS[row.tier]}<small>{number(row.gb, 2)} GB di pesi</small></td>
    <td>{row.strength}<small>{row.notes}</small></td>
    <td><span className={"pill " + (row.status === "done" ? "success" : "pending")}>{LABELS[row.status] ?? row.status}</span>
      {row.detail && <small>{row.detail}</small>}</td>
    <td>{number(result?.warm_tps)}<small>{result?.backend ?? (result?.version ? "Ollama " + result.version : "")}</small></td>
    <td>{number(last?.ttft_s, 2)}<small>{last?.prompt_tps != null ? number(last.prompt_tps) + " token/s in lettura" : ""}</small></td>
    <td>{number(gpu == null ? undefined : gpu / 1024)}</td>
    <td>{result?.embedding_s != null && <small>{number(result.embedding_s, 3)} s · {result.embedding_dim} dimensioni</small>}
      {result?.checks ? Object.entries(result.checks).map(([label, passed]) => <small key={label}>{label}: {passed ? "superata" : "fallita"}</small>)
        : result?.embedding_s == null ? "—" : null}</td>
  </tr>;
}

export default function ModelBenchmarks() {
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState("");
  const [tier, setTier] = useState("");
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");

  useEffect(() => {
    let current: AbortController | undefined;
    let closed = false;
    async function refresh() {
      current?.abort();
      const request = new AbortController();
      current = request;
      try {
        const response = await fetch("/model-benchmarks/results.json", { cache: "no-store", signal: request.signal });
        if (!response.ok) throw Error();
        const data = await response.json() as Report;
        if (!Array.isArray(data.models)) throw Error();
        if (!closed && !request.signal.aborted) { setReport(data); setError(""); }
      } catch {
        if (!closed && !request.signal.aborted) setError("Risultati temporaneamente non disponibili.");
      }
    }
    void refresh();
    const timer = window.setInterval(() => void refresh(), 15000);
    return () => { closed = true; window.clearInterval(timer); current?.abort(); };
  }, []);

  const rows = report?.models ?? [];
  const categories = useMemo(() => [...new Set(rows.flatMap(model => model.categories))].sort(), [report]);
  const shown = rows.filter(row => (!tier || String(row.tier) === tier) &&
    (!category || row.categories.includes(category)) && row.id.toLowerCase().includes(query.trim().toLowerCase()));
  const done = rows.filter(row => row.status === "done").length;

  return <section className="section-card mh-bench" aria-label="Benchmark dei modelli">
    <h3>Guida e benchmark</h3>
    <p className="mh-muted">Pesi su disco in GB, VRAM in GiB. Le misure notturne usano la Tesla P40 con contesto di 4.096 token e prompt sintetici. I trattini indicano valori ancora da misurare.</p>
    {error && <p role="status" className="mh-warning">{error}</p>}
    {report && <>
      <p className="mh-muted">{done} / {rows.length} misurati nel giro notturno · aggiornato alle {new Date(report.updated_at).toLocaleTimeString("it-IT")}</p>
      <div className="mh-bench-filters">
        <label>Cerca modello<input value={query} onChange={event => setQuery(event.target.value)} placeholder="Es. Qwen" /></label>
        <label>Fascia<select value={tier} onChange={event => setTier(event.target.value)}>
          <option value="">Tutte</option>{Object.entries(TIERS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>
        <label>Uso<select value={category} onChange={event => setCategory(event.target.value)}>
          <option value="">Tutti</option>{categories.map(label => <option key={label}>{label}</option>)}
        </select></label>
      </div>
      {shown.length ? <div className="mh-bench-scroll"><table>
        <thead><tr>{["Modello", "Fascia", "Punti forti e note", "Stato", "Token/s", "Primo token (s)", "VRAM (GiB)", "Prove"].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{shown.map(row => <BenchRow key={row.id} row={row} />)}</tbody>
      </table></div> : <p className="mh-muted">Nessun modello corrisponde ai filtri.</p>}
    </>}
  </section>;
}
