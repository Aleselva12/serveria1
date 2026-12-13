export type MemoryFamily = "episodic" | "symbolic" | "semantic" | "working" | "context";

export type NucleusItem = {
  id: string;
  title: string;
  detail?: string | null;
  at?: string | null;
  state?: string | null;
  kind?: string | null;
  scope?: string | null;
  source?: string | null;
  relations?: { kind: string; target_id: string }[];
};

export type MemoryNucleusData = Record<MemoryFamily, { total: number; items: NucleusItem[] }>;

export type MemoryInventory = {
  location: string;
  use: string;
  metrics: Record<string, number | string | null>;
};
