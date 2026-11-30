import type {NodeIndicator} from "./roadmapEvidence";
export type IndicatorPair={development:NodeIndicator;verification:NodeIndicator};
export default function NodeIndicators({development,verification}:IndicatorPair){
 return <span className="rm2-node-indicators">{[["Sviluppo",development],["Collaudi",verification]].map(([name,value])=>{
  const indicator=value as NodeIndicator;
  return <span key={name as string} title={name+": "+indicator.label}><i aria-hidden="true" style={{background:indicator.color}}/>{name as string} · {indicator.label}</span>;
 })}</span>;
}
export function IndicatorLegend(){
 return <details className="rm2-indicator-legend"><summary>Legenda · Sviluppo e collaudi</summary>
  <p><b>Sviluppo (S)</b> descrive lo stato dichiarato del nodo. Grigio indica futuro o da valutare. Blu indica parziale. Verde indica implementato.</p>
  <p><b>Collaudi (C)</b> riguarda le prove dirette. Il colore centrale riassume anche i sottoelementi. Verde indica un collaudo funzionale sulla release attiva. Blu indica una prova circoscritta, come un test sintetico, un controllo preliminare o un riscontro storico.</p>
  <p>Giallo indica verifica parziale o avviso. Arancione indica criticità. Rosso indica un collaudo funzionale fallito sul Debian attivo. Grigio indica verifica mancante e il tratteggio distingue gli obiettivi futuri.</p>
 </details>;
}
