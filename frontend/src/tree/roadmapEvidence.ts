import type { HealthCheckDefinition, HealthDashboardData, HealthResult } from "../services/api";
import type { Node } from "./model";

export type CheckState = "pass" | "warn" | "fail" | "unknown" | "stale" | "outdated" | "unattributed" | "planned";
export type CheckMapping = Readonly<Record<string, readonly string[]>>;
const fullSha = /^[0-9a-f]{40}$/i;
export const isDebian = (result?:HealthResult):boolean => /^debian(?:$|[-_:])/i.test(result?.environment || "");

export function evidenceType(kind?:string):string {
  return ({e2e:"Collaudo end-to-end",synthetic:"Test sintetico",contract:"Controllo di contratto",
    preflight:"Controllo preliminare",external:"Fonte esterna"} as Record<string,string>)[kind||""]||kind||"Tipo non disponibile";
}

export function observationType(type?:string):string {
  if(type==="server_record")return "Riscontro storico sul server";
  if(type==="data_snapshot")return "Conteggio dei dati";
  if(type==="code_review")return "Revisione del codice";
  if(type==="owner_report")return "Riscontro del proprietario";
  return "Osservazione manuale";
}

/** Only the host updater's active release is an authoritative installed revision.
 * A result from CI, an older commit, or with no release provenance cannot
 * certify the currently running Debian deployment.
 */
export function checkState(
  definition: HealthCheckDefinition | undefined,
  result: HealthResult | undefined,
  activeCommit: string | null,
): CheckState {
  if (!definition) return "unknown";
  if (definition.frequency === "to_implement") return "planned";
  if (!result || !Number.isFinite(Date.parse(result.at))) return "unknown";
  if (Date.parse(result.at) > Date.now() + 60_000) return "unknown";
  const maxAge = definition.maxAgeSeconds ?? (definition.automated ? 600 : 86400);
  // Release-scoped checks run after each install: the commit match below bounds them.
  if (!definition.releaseScoped && Date.now() - Date.parse(result.at) > maxAge * 1000) return "stale";
  if (result.status !== "pass" && result.status !== "warn" && result.status !== "fail") return "unknown";
  const release = activeCommit?.trim().toLowerCase() || "";
  const tested = result.commit?.trim().toLowerCase() || "";
  if (!fullSha.test(release) || !fullSha.test(tested)) return "unattributed";
  if (release !== tested) return "outdated";
  return result.status;
}

/** A "warn" result works but reports an advisory: it counts as proof, coloured yellow.
 * Green requires a successful E2E tied to both the installed SHA and the
 * Debian environment. A CI-only E2E or an API preflight does not qualify.
 */
export function verifiedLiveE2E(
  definition: HealthCheckDefinition | undefined,
  result: HealthResult | undefined,
  activeCommit: string | null,
): boolean {
  return definition?.kind === "e2e" &&
    ["pass", "warn"].includes(checkState(definition, result, activeCommit)) &&
    isDebian(result);
}

/** Owner-witnessed manual evidence from the map's versioned notes.
 * This records a narrow observation, not a health-check pass, an installed SHA,
 * or a proof that a whole parent/star and all its children are operational.
 */
export function manualEvidence(node: Node): {kind:"ok"|"plan";date:string;text:string}|null {
  const records = (node.observations||[]).filter(o=>
    (o.type==="manual_pass"||o.type==="manual_followup") &&
    /^\d{4}-\d{2}-\d{2}$/.test(o.observedAt||"") && !!o.text
  );
  if(!records.length)return null;
  const latest=[...records].sort((a,b)=>(b.observedAt||"").localeCompare(a.observedAt||""))[0];
  return {kind:latest.type==="manual_pass"?"ok":"plan",date:latest.observedAt!,text:latest.text};
}

/** Future scope is absent, not an untested implementation. */
export const isFuture = (node: Node): boolean => node.status === "planned" || node.status === "idea";

/** Green requires a functional check on the running release. */
export function starTone(
  node: Node,
  health: HealthDashboardData | null,
  activeCommit: string | null,
  mapping: CheckMapping,
  nodes: readonly Node[] = [],
): string {
  const children = nodes.filter(child => child.parent === node.id);
  const childTones = children.map(child => starTone(child, health, activeCommit, mapping, nodes));
  const aggregate = node.classification === "area" || node.role === "ramo" ||
    ["radici", "tronco", "rami"].includes(node.id);
  if (aggregate) {
    const active = childTones.filter(t => t !== "unknown");
    if (!active.length) return "unknown";
    if (active.every(t => t === "problem")) return "problem";
    if (active.some(t => ["problem", "minor"].includes(t))) return "minor";
    return fromChildren(active);
  }
  if (!["star", "planet", "moon"].includes(node.classification || "")) return "unknown";
  if (isFuture(node)) return "unknown";
  const evidence = (mapping[node.id] || []).map(id => ({def: health?.catalog.find(c => c.id === id), result: health?.latest[id]}));
  const state = (e: typeof evidence[number]) => isDebian(e.result) ? checkState(e.def, e.result, activeCommit) : "unknown";
  const failed = evidence.filter(e => state(e) === "fail");
  // A failed real E2E means the function does not work; other failures need checking.
  if (failed.some(e => e.def?.kind === "e2e")) return "problem";
  if (failed.length) return "minor";
  if (childTones.some(t => ["problem", "minor"].includes(t))) return "minor";
  if (node.knownIssues?.length) return "minor";
  const manual = manualEvidence(node);
  if (manual?.kind === "plan") return "plan";
  const valid = evidence.filter(e => ["pass", "warn"].includes(state(e)));
  if (valid.some(e => state(e) === "warn")) return "plan";
  if(valid.some(e=>verifiedLiveE2E(e.def,e.result,activeCommit)))
    return valid.length===evidence.length?"ok":"plan";
  if(valid.length||manual?.kind==="ok"||node.observations?.some(o=>o.type==="server_record"))return "limited";
  return fromChildren(childTones.filter(t => t !== "unknown"));
}
/** Proof through children: green only when every present child works. */
function fromChildren(tones: string[]): string {
  if (tones.length && tones.every(t => t === "ok")) return "ok";
  if (tones.some(t => t === "ok" || t === "plan")) return "plan";
  if (tones.includes("limited")) return "limited";
  return "unverified";
}

export const toneLabels: Record<string, string> = {
  ok: "Verde · funziona", problem: "Rosso · non funziona",
  minor: "Arancione · problemi da controllare", plan: "Giallo · verifica parziale o avviso",
  limited: "Blu · prova circoscritta",
  unknown: "Grigio tratteggiato · non ancora presente", unverified: "Grigio · non verificato",
};

/** Runtime text shares the same decision as the map, never the static project status. */
export function verificationSummary(node: Node, health: HealthDashboardData | null,
  activeCommit: string | null, mapping: CheckMapping, nodes: readonly Node[] = []): string {
  const tone = starTone(node, health, activeCommit, mapping, nodes);
  const container = node.classification === "area" || node.role === "ramo" || ["radici", "tronco", "rami"].includes(node.id);
  const ids = mapping[node.id] || [];
  const latest = (id: string) => health?.latest[id];
  const state = (id: string) => isDebian(latest(id))
    ? checkState(health?.catalog.find(c => c.id === id), latest(id), activeCommit) : "unknown";
  const manual = manualEvidence(node);
  if (tone === "unknown") return "Non ancora presente: obiettivo futuro, escluso dalla verifica del genitore.";
  if (tone === "limited") {
    if(manual?.kind==="ok")return "Osservazione manuale circoscritta del "+manual.date+": "+manual.text;
    if(node.observations?.some(o=>o.type==="server_record"))return "Uso osservato sul server. L’ambito è indicato nel riscontro storico.";
    return "Prove circoscritte disponibili. Collaudo funzionale sulla release attiva da completare.";
  }
  if (container) return {
    ok: "Funziona: tutti i sottoelementi presenti sono verificati.",
    plan: "Funziona in parte: alcuni sottoelementi sono da migliorare o non ancora verificati.",
    minor: "Problemi da controllare in uno o più sottoelementi.",
    problem: "Non funziona: tutti i sottoelementi verificati hanno collaudi falliti.",
  }[tone] || "Non verificato: nessun sottoelemento ha prove valide sulla versione attiva.";
  if (tone === "problem") return "Non funziona: collaudo reale fallito sulla versione attiva. Consultare gli esiti collegati.";
  if (tone === "minor") {
    if (ids.some(id => state(id) === "fail")) return "Problemi da controllare: un controllo collegato è fallito sulla versione attiva.";
    if (node.knownIssues?.length) return "Problemi da controllare: criticità documentate su questo elemento.";
    return "Problemi da controllare in un sottoelemento.";
  }
  if (tone === "ok") return ids.length
    ? "Funziona: collaudo funzionale superato sulla versione attiva."
    : "Funziona: verificato tramite i sottoelementi.";
  if (tone === "plan") {
    const warns = ids.filter(id => state(id) === "warn").map(id => latest(id)!.detail);
    if (warns.length) return "Funziona, con avvisi da risolvere: "+warns.join(" · ");
    if (manual?.kind === "plan") return "Funziona. Rifinitura da eseguire (osservazione manuale del "+manual.date+"): "+manual.text;
    if (!ids.length) return "Funziona in parte: alcuni sottoelementi sono da migliorare o non ancora verificati.";
    return "Funziona, ma non tutti i controlli collegati hanno un esito valido sulla versione attiva.";
  }
  if (!health || health.historyStore === "unavailable") return "Non verificato: registro dei collaudi non disponibile. Non indica un guasto.";
  if (!activeCommit) return "Non verificato: versione attiva non verificabile. Non indica un guasto.";
  if (!ids.length) return "Non verificato: nessun controllo collegato a questo elemento.";
  const states = ids.map(state);
  if (states.includes("outdated")) return "Non verificato: esiti riferiti a un’altra versione; ripetere il collaudo.";
  if (states.includes("stale")) return "Non verificato: esiti scaduti; ripetere il collaudo.";
  if (states.includes("unattributed")) return "Non verificato: commit del collaudo non verificabile.";
  return "Non verificato: nessun esito valido sul Debian per la versione attiva.";
}


export type NodeIndicator = {label:string;color:string};
export const indicatorColors = {gray:"#8994a5",blue:"#60a5fa",green:"#34d399",yellow:"#facc15",orange:"#fb923c",red:"#f87171"};
/** Declared implementation only: tests and descendants cannot change it. */
export function developmentIndicator(node:Node):NodeIndicator {
  if(isFuture(node))return {label:"Non implementato",color:indicatorColors.gray};
  if(node.status==="partial")return {label:"Sviluppo parziale",color:indicatorColors.blue};
  if(node.status==="present")return {label:"Implementato (dichiarato)",color:indicatorColors.green};
  return {label:"Sviluppo da valutare",color:indicatorColors.gray};
}
/** Exact-node evidence only. Legacy map aggregation remains in starTone. */
export function verificationIndicator(node:Node,health:HealthDashboardData|null,
  activeCommit:string|null,mapping:CheckMapping):NodeIndicator {
  const tone=starTone(node,health,activeCommit,mapping);
  const manual=manualEvidence(node);
  if(tone==="ok")return {label:"Collaudo funzionale superato sulla versione attiva",color:indicatorColors.green};
  if(tone==="problem")return {label:"Collaudo fallito",color:indicatorColors.red};
  if(tone==="minor")return {label:"Verifiche con criticità",color:indicatorColors.orange};
  if(tone==="plan")return {label:"Verifica parziale o avviso",color:indicatorColors.yellow};
  if(tone==="limited")return {label:manual?.kind==="ok"?"Verifica manuale circoscritta del "+manual.date:"Prova circoscritta",color:indicatorColors.blue};
  return {label:tone==="unknown"?"Obiettivo futuro":mapping[node.id]?.length?"Non verificato · esito attuale assente":"Non verificato · nessun controllo diretto",color:indicatorColors.gray};
}
