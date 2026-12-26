import { apiBaseUrl } from "./api";
import { authenticatedFetch } from "./transport";

export type TrialResult = { status: "pass" | "fail" | "unsupported"; detail: string };
export type Trial = {
  id: string; status: "running" | "completed" | "failed"; started_at: string; finished_at?: string;
  results: Record<string, TrialResult>; error?: string;
  gpu?: { verified: boolean; name: string; mib: number; busy: number } | null;
  metrics: { generation_tps?: number | null; prompt_tps?: number | null; load_s?: number | null; total_s?: number | null };
};
export type Declared = { capabilities?: string[] | null; context_max?: number | null };
export type Usage = { runs: number; completed: number; failed: number; errors: Record<string, number>; last_used: string | null };
export type HubModel = { name: string; size: number | null; running: boolean | null; declared: Declared; last_trial: Trial | null; usage: Usage | null };
export type HubMachine = {
  id: string; name: string; kind: "server" | "worker"; enabled: boolean; reachable: boolean;
  models: HubModel[]; detail?: string; memory_bytes?: number | null;
};
type Measurement = { tps: number; seconds: number; mib: number; tool: boolean };
type Comparison = { model: string; device: string; at: string; context: number; cpu: Measurement; gpu: Measurement };
export type HubRole = {
  evidence?: { reply?: { at: string; matched: boolean }; probe?: { at: string; tool: boolean } };
  agent_id: string; role: string; label: string; needs_tools: boolean; model: string; machine_id: string;
  machine_name: string; source: string; details: HubModel | null; warnings: string[];
};
export type Hub = { comparison?: Comparison | null; roles: HubRole[]; machines: HubMachine[]; general_model: string; capabilities: Record<string, string> };

export type CatalogItem = {
  id: string; source: "ollama" | "huggingface"; name: string; url: string; updated?: string | null;
  tools?: boolean; vision?: boolean; italian?: boolean; description?: string; capabilities?: string[]; sizes?: string[];
  pulls?: number | null; rank?: number; likes?: number | null; downloads?: number | null; trending?: number | null;
  licence?: string | null; languages?: string[]; parameters?: number | null; context?: number | null; base_model?: string | null;
  on_openrouter?: boolean;
};
export type Catalog = { view: string; label: string; items: CatalogItem[]; hidden_unfiltered: number; errors: string[]; sources: string };
export type HfDetails = CatalogItem & {
  files: { file: string; size_bytes: number | null; quant: string }[]; open_discussions: number;
  problem_reports: { title: string; date: string; comments: number | null; status: string; url: string }[];
  base_community: { model: string; likes: number | null; downloads: number | null; url: string } | null; on_openrouter: boolean | null;
};
export type Download = {
  id: string; machine_id: string; machine_name: string; model: string; status: "running" | "completed" | "failed";
  phase: string; completed_bytes: number | null; total_bytes: number | null; started_at: string; error: string | null;
};
export type WhisperModel = {
  model: string; label: string; disk_mb: number; ram_gb: number; hour_minutes: number; quality: string; measured: boolean;
  installed: boolean; path: string | null; size_bytes: number | null; active: boolean;
};
export type WhisperStatus = {
  models: WhisperModel[]; active_path: string; note: string;
  loaded: { model: string; device: string; compute_type: string } | null;
  download: { model: string; status: "running" | "completed" | "failed"; error: string | null; expected_bytes: number; downloaded_bytes?: number } | null;
};

async function call<T>(path: string, init: RequestInit = {}, timeoutMs = 60000): Promise<T> {
  const response = await authenticatedFetch(apiBaseUrl + path, {
    ...init, signal: AbortSignal.timeout(timeoutMs),
    headers: { Accept: "application/json", ...(init.body ? { "Content-Type": "application/json" } : {}) },
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw Error(typeof data?.detail === "string" ? data.detail : `Richiesta non riuscita (HTTP ${response.status}).`);
  return data as T;
}

type GarageJob = {id:string;model:string;action:string;status:string;created:number;finished?:number;detail?:string};
export type GarageState = {
  online:boolean;free:number|null;used:number|null;error?:string;reserve:number;budget:number;
  models:{model:string;digest:string;size:number;verified:number}[];queue:GarageJob[];history:GarageJob[];
  loans?:Record<string,{until:number}>;partials?:{days:number;size:number}[];
  night:boolean;auto:boolean;protected:string[];pinned:string[];rejected:string[];temporary:Record<string,{at:number}>;
  download?:Download;progress:{done?:number;total?:number};
};
export const modelsHubApi = {
  garage() { return call<GarageState>("/api/v1/models/garage",{},12000); },
  manage(action:string,model:string,size:number|null=null,confirm=false) {
    return call<{ok:boolean}>("/api/v1/models/garage",{method:"POST",body:JSON.stringify({action,model,size,confirm})});
  },
  async hub() {
    const data = await call<Hub>("/api/v1/models/hub");
    if (!data || !Array.isArray(data.roles) || !Array.isArray(data.machines)) throw Error("Risposta dell'hub modelli non valida.");
    return data;
  },
  startTrial(machineId: string, model: string) {
    return call<{ run_id: string }>("/api/v1/models/trials", { method: "POST", body: JSON.stringify({ machine_id: machineId, model }) }, 15000);
  },
  catalog(view: string, q: string, unfiltered: boolean) {
    const query = new URLSearchParams({ view, q, unfiltered: String(unfiltered) });
    return call<Catalog>("/api/v1/models/catalog?" + query.toString(), {}, 45000);
  },
  hfDetails(repo: string) { return call<HfDetails>("/api/v1/models/catalog/hf/" + repo.split("/").map(encodeURIComponent).join("/"), {}, 45000); },
  ollamaTags(name: string) { return call<{ tags: { model: string; size_bytes: number | null }[] }>("/api/v1/models/catalog/ollama/" + encodeURIComponent(name) + "/tags", {}, 45000); },
  startDownload(machineId: string, model: string, size:number|null=null) {
    return call<Download|{ok:boolean}>("/api/v1/models/downloads", { method: "POST", body: JSON.stringify({ machine_id: machineId, model, size }) }, 15000);
  },
  downloads() { return call<{ downloads: Download[] }>("/api/v1/models/downloads", {}, 10000); },
  whisper() { return call<WhisperStatus>("/api/v1/models/whisper", {}, 20000); },
  whisperDownload(model: string) { return call<unknown>("/api/v1/models/whisper/downloads", { method: "POST", body: JSON.stringify({ model }) }, 15000); },
  whisperActivate(model: string) {
    return call<{ note: string }>("/api/v1/models/whisper/active", { method: "PUT", body: JSON.stringify({ model }) }, 120000);
  },
  run(id: string) {
    return call<{ status: string; error_type?: string | null }>("/api/v1/runtime/runs/" + encodeURIComponent(id), {}, 10000);
  },
};
