import { apiBaseUrl } from "./api";
import { authenticatedFetch } from "./transport";

export type TrialResult = { status: "pass" | "fail" | "unsupported"; detail: string };
export type Trial = {
  id: string; status: "running" | "completed" | "failed"; started_at: string; finished_at?: string;
  results: Record<string, TrialResult>; error?: string;
  metrics: { generation_tps?: number | null; prompt_tps?: number | null; load_s?: number | null; total_s?: number | null };
};
export type Declared = { capabilities?: string[] | null; context_max?: number | null };
export type Usage = { runs: number; completed: number; failed: number; errors: Record<string, number>; last_used: string | null };
export type HubModel = { name: string; size: number | null; running: boolean | null; declared: Declared; last_trial: Trial | null; usage: Usage | null };
export type HubMachine = {
  id: string; name: string; kind: "server" | "worker"; enabled: boolean; reachable: boolean;
  selected_model: string | null; models: HubModel[]; detail?: string;
};
export type HubRole = {
  agent_id: string; role: string; label: string; needs_tools: boolean; model: string; machine_id: string;
  machine_name: string; source: string; details: HubModel | null; warnings: string[];
};
export type Hub = { roles: HubRole[]; machines: HubMachine[]; general_model: string; capabilities: Record<string, string> };

async function call<T>(path: string, init: RequestInit = {}, timeoutMs = 60000): Promise<T> {
  const response = await authenticatedFetch(apiBaseUrl + path, {
    ...init, signal: AbortSignal.timeout(timeoutMs),
    headers: { Accept: "application/json", ...(init.body ? { "Content-Type": "application/json" } : {}) },
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw Error(typeof data?.detail === "string" ? data.detail : `Richiesta non riuscita (HTTP ${response.status}).`);
  return data as T;
}

export const modelsHubApi = {
  async hub() {
    const data = await call<Hub>("/api/v1/models/hub");
    if (!data || !Array.isArray(data.roles) || !Array.isArray(data.machines)) throw Error("Risposta dell'hub modelli non valida.");
    return data;
  },
  startTrial(machineId: string, model: string) {
    return call<{ run_id: string }>("/api/v1/models/trials", { method: "POST", body: JSON.stringify({ machine_id: machineId, model }) }, 15000);
  },
  run(id: string) {
    return call<{ status: string; error_type?: string | null }>("/api/v1/runtime/runs/" + encodeURIComponent(id), {}, 10000);
  },
};
