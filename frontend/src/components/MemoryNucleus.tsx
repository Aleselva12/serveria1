import { ArrowLeft, ArrowUpRight, ChevronRight, RefreshCw, X } from "lucide-react";
import { useEffect, useMemo, useState, type CSSProperties } from "react";
import HomeSphere from "./home/HomeSphere";
import { api } from "../services/api";
import type { MemoryFamily, MemoryInventory, MemoryNucleusData, NucleusItem } from "../types/memoryNucleus";
import "./memory-nucleus.css";

const families: { id: MemoryFamily; label: string; color: string }[] = [
  { id: "episodic", label: "Episodica", color: "#56d6c3" },
  { id: "symbolic", label: "Simbolica", color: "#ff8a2a" },
  { id: "semantic", label: "Semantica", color: "#e0dcd3" },
  { id: "working", label: "Di lavoro", color: "#a7bf89" },
  { id: "context", label: "Contesto permanente", color: "#d9ae76" },
];

const supporting = [
  { id: "chat", label: "Cronologia e sintesi" },
  { id: "vectors", label: "Indice vettoriale" },
  { id: "evidence", label: "Evidenze operative" },
  { id: "documents", label: "Libreria IA" },
  { id: "applications", label: "Dati delle applicazioni" },
  { id: "storage", label: "Storage" },
] as const;
type SupportingBranch = typeof supporting[number]["id"];

const labels: Record<string, string> = {
  draft: "Bozza", approved: "Approvata", brief: "Memoria breve", decision: "Decisione",
  fact: "Fatto", entity: "Entità", note: "Nota", conversation: "Conversazione",
  relates_to: "Collegata a", depends_on: "Dipende da",
  contradicts: "Contraddice", supersedes: "Sostituisce",
};

const pointColor = (color: string) => ({ "--point-color": color } as CSSProperties);
const itemKey = (family: MemoryFamily, item: NucleusItem) => family + ":" + item.id;
const goldenAngle = Math.PI * (3 - Math.sqrt(5));

export default function MemoryNucleus({ onOpenArchives }: { onOpenArchives: () => void }) {
  const [data, setData] = useState<MemoryNucleusData | null>(null);
  const [family, setFamily] = useState<MemoryFamily | null>(null);
  const [support, setSupport] = useState<SupportingBranch | null>(null);
  const [inventory, setInventory] = useState<{ branch: string; data?: MemoryInventory; error?: true } | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    let current = true;
    api.memoryNucleus().then(
      result => { if (current) { setData(result); setPending(false); } },
      () => { if (current) { setError(true); setPending(false); } },
    );
    return () => { current = false; };
  }, [revision]);

  const branch = family ?? support;
  useEffect(() => {
    if (!branch) return;
    let current = true;
    api.memoryInventory(branch).then(
      result => { if (current) setInventory({ branch, data: result }); },
      () => { if (current) setInventory({ branch, error: true }); },
    );
    return () => { current = false; };
  }, [branch, revision]);
  const branchInventory = inventory?.branch === branch ? inventory : null;

  const all = useMemo(() => families.flatMap(entry =>
    (data?.[entry.id]?.items ?? []).map(item => ({ ...entry, item, key: itemKey(entry.id, item) })),
  ), [data]);
  const visible = family ? all.filter(point => point.id === family) : all;
  const selected = all.find(point => point.key === selectedId);
  const positions = visible.map((point, index) => {
    const y = 1 - 2 * (index + 0.5) / visible.length;
    const radial = Math.sqrt(1 - y * y);
    const angle = index * goldenAngle;
    const x = Math.cos(angle) * radial;
    const depth = Math.sin(angle) * radial;
    return { ...point, x: 50 + 37 * x, y: 50 - 37 * y, depth };
  });
  const selectedPosition = positions.find(point => point.key === selectedId);
  const related = selected?.item.relations?.flatMap(relation => {
    const target = all.find(point => point.id === "symbolic" && point.item.id === relation.target_id);
    return target ? [{ ...relation, target }] : [];
  }) ?? [];


  function showInspector() {
    if (window.matchMedia("(max-width: 560px)").matches) {
      requestAnimationFrame(() => document.getElementById("nucleus-inspector")?.scrollIntoView({ block: "nearest" }));
    }
  }

  function filter(next: MemoryFamily | null) {
    setFamily(next);
    setSupport(null);
    setSelectedId(null);
    if (next) showInspector();
  }

  function selectPoint(key: string) {
    setSelectedId(key);
    showInspector();
  }

  return (
    <section className="nucleus cora-v2" aria-labelledby="nucleus-title">
      <header className="nucleus-header">
        <a href="#home"><ArrowLeft size={16} /> Home</a>
        <div className="nucleus-actions">
          <button type="button" className="text-button" disabled={pending} onClick={() => {
            setPending(true);
            setError(false);
            setRevision(previous => previous + 1);
          }} aria-label="Aggiorna memorie" title="Aggiorna memorie"><RefreshCw size={15} /></button>
          <button type="button" className="text-button" onClick={onOpenArchives}>
            Apri gli archivi <ArrowUpRight size={15} />
          </button>
        </div>
      </header>
      <div className="nucleus-title">
        <h1 id="nucleus-title">Nucleo della memoria</h1>
        {(pending || error) && <p role="status">
          {pending ? "Lettura degli archivi…" : "Lettura delle memorie non riuscita."}
        </p>}
      </div>
      <div className="nucleus-layout">
        <aside className="nucleus-index" aria-label="Registri">
          <h2>Registri della memoria</h2>
          <div className="nucleus-filters" aria-label="Tipi di memoria">
            <button type="button" aria-pressed={branch === null && !selected} onClick={() => filter(null)}>
              <span>Tutti i tipi</span>
            </button>
            {families.map(entry => (
              <button type="button" key={entry.id} style={pointColor(entry.color)}
                aria-pressed={family === entry.id} onClick={() => filter(entry.id)}>
                <span><i aria-hidden="true" />{entry.label}</span>

              </button>
            ))}
          </div>
          <h2 className="nucleus-inventory-title">Fonti e storage</h2>
          <div className="nucleus-filters" aria-label="Fonti e storage">
            {supporting.map(entry => <button type="button" key={entry.id}
              aria-pressed={support === entry.id} onClick={() => {
                setFamily(null);
                setSupport(entry.id);
                setSelectedId(null);
                showInspector();
              }}><span>{entry.label}</span><ChevronRight size={13} /></button>)}
          </div>
        </aside>

        <div className="nucleus-stage">
          <div className="nucleus-orb" aria-label="Sfera delle memorie">
            <div className="home-orbit" aria-hidden="true" />
            <div className="home-orbit home-orbit-inner" aria-hidden="true" />
            <HomeSphere paused scaffoldOnly />
            {selectedPosition && related.some(relation => positions.some(point => point.key === relation.target.key)) &&
              <svg className="nucleus-relations" viewBox="0 0 100 100" aria-hidden="true">
                {related.map(relation => {
                  const end = positions.find(point => point.key === relation.target.key);
                  return end && <line key={relation.kind + end.key}
                    x1={selectedPosition.x} y1={selectedPosition.y} x2={end.x} y2={end.y} />;
                })}
              </svg>
            }
            {positions.map(point => <button type="button" className="nucleus-point" key={point.key}
              tabIndex={-1}
              aria-pressed={selectedId === point.key} aria-label={point.item.title}
              title={point.item.title}
              onClick={() => selectPoint(point.key)}
              style={{
                ...pointColor(point.color), left: `${point.x}%`, top: `${point.y}%`,
                "--depth": (point.depth + 1) / 2,
                zIndex: selectedId === point.key ? 22 : Math.round(2 + (point.depth + 1) * 8),
              } as CSSProperties} />)}
            {!visible.length && family && data && <span className="nucleus-empty">Nessuna voce in questo ramo</span>}
          </div>
          <p className="nucleus-stage-caption">Seleziona un ramo o un punto.</p>
        </div>

        <div className="nucleus-inspector" id="nucleus-inspector" hidden={!selected && !branch}>
          {selected ? <article aria-live="polite" style={pointColor(selected.color)}>
            <header><span>{selected.label}</span>
              <button type="button" className="text-button" aria-label="Chiudi dettaglio"
                onClick={() => setSelectedId(null)}><X size={17} /></button>
            </header>
            <h2>{selected.item.title}</h2>
            <p className="nucleus-meta">
              {[selected.item.kind && (labels[selected.item.kind] || selected.item.kind),
                selected.item.state && (labels[selected.item.state] || selected.item.state),
                selected.item.scope, selected.item.at && new Date(selected.item.at).toLocaleDateString("it-IT")]
                .filter(Boolean).join(" · ")}
            </p>
            {selected.item.detail && <p className="nucleus-detail">{selected.item.detail}</p>}
            {selected.item.source && <p className="nucleus-meta">Fonte · {selected.item.source}</p>}
            {related.length > 0 && <ul className="nucleus-list">{related.map(relation =>
              <li key={relation.kind + relation.target.key}>
                <button type="button" onClick={() => setSelectedId(relation.target.key)}>
                  {labels[relation.kind]} {relation.target.item.title}<ChevronRight size={14} />
                </button>
              </li>,
            )}</ul>}
          </article> : branch && <article aria-live="polite">
            <header><span>Inventario</span>
              <button type="button" className="text-button" aria-label="Chiudi ramo"
                onClick={() => filter(null)}><X size={17} /></button>
            </header>
            <h2>{[...families, ...supporting].find(entry => entry.id === branch)?.label}</h2>
            {branchInventory?.data ? <>
              <p className="nucleus-meta">{branchInventory.data.location}</p>
              <p className="nucleus-detail">{branchInventory.data.use}</p>
              <dl className="nucleus-metrics">{Object.entries(branchInventory.data.metrics).map(([label, value]) =>
                <div key={label}><dt>{label}</dt><dd>{value === null ? "Non disponibile" : value.toLocaleString("it-IT")}</dd></div>,
              )}</dl>
            </> : <p className="nucleus-meta">{branchInventory?.error ? "Inventario non disponibile." : "Lettura del ramo…"}</p>}
            {family && data && data[family].total > visible.length &&
              <p className="nucleus-meta">Visibili le {visible.length} voci più recenti di {data[family].total}.</p>}
            {family && visible.length > 0 && <ul className="nucleus-list">{visible.map(point =>
              <li key={point.key}><button type="button" style={pointColor(point.color)}
                onClick={() => selectPoint(point.key)}>
                <i aria-hidden="true" /><span>{point.item.title}</span><ChevronRight size={14} />
              </button></li>,
            )}</ul>}
          </article>}
        </div>
      </div>
    </section>
  );
}
