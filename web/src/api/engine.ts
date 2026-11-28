/**
 * Read-only client for the engine's /api endpoints (engine/api.py, docs/45_engine_api.md).
 *
 * The dataset is fixed when the engine server starts, so these calls work in any workspace mode once
 * the engine runs. Nothing here posts, spends a unit, or calls Cortea or a language model.
 */
import { useQuery } from "@tanstack/react-query";

const API_BASE: string = import.meta.env.VITE_API_BASE_URL ?? "/api";

export type SlotId = "S1" | "S2" | "S3" | "S4" | "S5";
export const SLOT_IDS: SlotId[] = ["S1", "S2", "S3", "S4", "S5"];

export interface ApiPersonRef {
  id: string;
  name: string | null;
  title: string | null;
}

export interface ApiHypothesisSummary {
  id: number;
  person: ApiPersonRef | null;
  act: string;
  party: string;
  score_db: number;
  probability: number;
  slots: Record<SlotId, boolean>;
  vetoes: number;
  status: string;
  computed_status: string;
  stored_status: string;
  next_empty_slot: SlotId | null;
  rank?: number;
}

export interface ApiEvidenceRow {
  id: number;
  kind: string;
  weight_db: number;
  counted_db: number;
  cap_reason: string | null;
  slot: string;
  fills_slot: SlotId | null;
  group_key: string;
  entry_number: string | null;
  document_id: string | null;
  field_label: string | null;
  field_value: string | null;
  source: string;
  note: string | null;
  created_at: string;
}

export interface ApiRoleRecord {
  person: ApiPersonRef | null;
  role_on_case: string;
  verdict: string;
  reason: string | null;
}

export interface ApiHypothesisDetail extends ApiHypothesisSummary {
  prior_db: number;
  evidence: ApiEvidenceRow[];
  slot_evidence: Record<SlotId, number[]>;
  veto_evidence: number[];
  role_records: ApiRoleRecord[];
}

export interface ApiDocField {
  id: number;
  section: string;
  row_index: number | null;
  label: string;
  value: string;
  person_id: string | null;
}

export interface ApiDocument {
  document: {
    document_id: string;
    kind: string;
    filename: string;
    content_type: string | null;
    content_sha: string | null;
    parsed: number;
    raw_url: string;
  };
  entries: string[];
  fields: ApiDocField[];
}

export interface ApiPlanRow {
  entry_number: string;
  hypothesis_id: number | null;
  person: string | null;
  party: string | null;
  slot: SlotId | string | null;
  kinds_expected: string[];
  score: number;
  reason: string;
  entry_type: string | null;
  link?: string | null;
}

export interface KgNode {
  id: string;
  type: string;
  label: string;
  attrs: Record<string, unknown>;
  depth: number | null;
  seed: boolean;
  hub: boolean;
  suspect?: boolean;
  verdict?: { role: string; verdict: string; reason: string | null };
  slots?: string[];
}

export interface KgEdge {
  id: string;
  src: string;
  dst: string;
  type: string;
  source: "free" | "doc" | "inferred" | string;
  entry_number: string | null;
  document_id: string | null;
  field_label: string | null;
  field_value: string | null;
  inferred: boolean;
  collision: boolean;
  evidence?: boolean;
}

export interface KgCollisionBrief {
  key: { id: string; type: string; label: string };
  kind: string;
  strength: string;
  flags: string[];
  score: number;
  staff_ids: string[];
  entries: string[];
  documents: string[];
  summary: string;
}

export interface KgSubgraph {
  seeds: string[];
  hops: number;
  max_nodes: number;
  truncated: boolean;
  nodes: KgNode[];
  edges: KgEdge[];
  hypothesis?: { id: number; person_id: string; act: string; party: string; party_node: string | null };
  collisions?: KgCollisionBrief[];
}

export interface KgCollisionSide {
  node: { id: string; type: string; label: string; attrs?: Record<string, unknown> };
  via: KgEdge[];
}

export interface KgCollision extends KgCollisionBrief {
  staff: KgCollisionSide[];
  counterparties: KgCollisionSide[];
}

export interface KgCollisionsResult {
  count: number;
  collisions: KgCollision[];
}

async function getJson<T>(path: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`);
  } catch {
    throw new Error(`The engine at ${API_BASE} is not reachable. Start it with python3 -m engine.api <dataset> --port 8800.`);
  }
  if (!res.ok) {
    let detail = "";
    try {
      detail = ((await res.json()) as { error?: string }).error ?? "";
    } catch {
      // not JSON: usually the dev proxy could not reach the engine
    }
    if (!detail && (res.status === 502 || res.status === 504 || res.status === 500)) {
      detail = "the engine is not reachable: start python3 -m engine.api <dataset> --port 8800";
    }
    throw new Error(`${path} (HTTP ${res.status})${detail ? `: ${detail}` : ""}`);
  }
  return (await res.json()) as T;
}

export const engineApi = {
  health: () => getJson<{ ok: boolean; dataset: "practice" | "final" }>("/health"),
  hypotheses: (status?: string, limit = 50) =>
    getJson<{ total: number; matched: number; hypotheses: ApiHypothesisSummary[] }>(
      `/hypotheses?limit=${limit}${status ? `&status=${encodeURIComponent(status)}` : ""}`,
    ),
  hypothesis: (id: number) => getJson<ApiHypothesisDetail>(`/hypotheses/${id}`),
  document: (id: string) => getJson<ApiDocument>(`/documents/${encodeURIComponent(id)}`),
  plan: (n = 25) => getJson<{ n: number; plan: ApiPlanRow[] }>(`/plan?n=${n}`),
  kg: (params: { hypothesis?: number; person?: string; hops?: number }) => {
    const qs = new URLSearchParams();
    if (params.hypothesis != null) qs.set("hypothesis", String(params.hypothesis));
    if (params.person) qs.set("person", params.person);
    qs.set("hops", String(params.hops ?? 2));
    return getJson<KgSubgraph>(`/kg?${qs.toString()}`);
  },
  collisions: (person?: string, limit = 20) =>
    getJson<KgCollisionsResult>(
      `/kg/collisions?limit=${limit}${person ? `&person=${encodeURIComponent(person)}` : ""}`,
    ),
};

/** The raw file of a document as served by /api (CSP sandbox; fine for fetch and sandboxed iframes). */
export function rawDocumentUrl(id: string): string {
  return `${API_BASE}/documents/${encodeURIComponent(id)}/raw`;
}

/** PDFs and images for the browser viewer: /engine/{dataset}/documents/{id}/raw (no CSP sandbox). */
export function viewableDocumentUrl(dataset: string, id: string): string {
  const base = import.meta.env.VITE_ENGINE_BASE_URL ?? "/engine";
  return `${base}/${dataset}/documents/${encodeURIComponent(id)}/raw`;
}

// ---------------------------------------------------------------------------- hooks

export function useEngineHealth() {
  return useQuery({
    queryKey: ["api", "health"],
    queryFn: engineApi.health,
    retry: 0,
    staleTime: 60_000,
  });
}

export function useHypothesis(id: number | null | undefined) {
  return useQuery({
    queryKey: ["api", "hypothesis", id],
    queryFn: () => engineApi.hypothesis(id as number),
    enabled: id != null,
  });
}

export function useHypotheses(status?: string, limit = 50) {
  return useQuery({
    queryKey: ["api", "hypotheses", status ?? "all", limit],
    queryFn: () => engineApi.hypotheses(status, limit),
  });
}

export function usePlan(n = 25, enabled = true) {
  return useQuery({
    queryKey: ["api", "plan", n],
    queryFn: () => engineApi.plan(n),
    enabled,
    retry: 0,
  });
}

export function useApiDocument(id: string | null | undefined) {
  return useQuery({
    queryKey: ["api", "document", id],
    queryFn: () => engineApi.document(id as string),
    enabled: Boolean(id),
    staleTime: 5 * 60_000,
  });
}

// ---------------------------------------------------------------------------- display helpers

export interface SlotMeta {
  id: SlotId;
  short: string;
  label: string;
  proves: string;
  /** What kind of document request would fill the slot when the planner has nothing for it. */
  fillHint: string;
}

/** The five proof slots of docs/33 section 4, in the words the UI shows. */
export const SLOT_META: Record<SlotId, SlotMeta> = {
  S1: {
    id: "S1",
    short: "Actor",
    label: "Who acted",
    proves: "A document names this person doing the non-routine act: an override, a manual entry, approving their own entry.",
    fillHint: "Request the entry's approval or change records (journal voucher, change history, payee setup): they name who keyed, approved or overrode it.",
  },
  S2: {
    id: "S2",
    short: "Benefit",
    label: "Benefit or control",
    proves: "The money reaches the person, or they control the counterparty: a shared account, address or owner.",
    fillHint: "Request the person's own records (personnel file, payslip) or the counterparty's (payee setup, registry extract) to compare accounts, addresses and owners.",
  },
  S3: {
    id: "S3",
    short: "Contradiction",
    label: "Contradiction or bypassed control",
    proves: "A document contradicts the ledger or shows a control that was skipped.",
    fillHint: "Request the supporting documents of a cited entry (invoice, goods receipt, approval record) to compare them field by field with the ledger.",
  },
  S4: {
    id: "S4",
    short: "Innocence tested",
    label: "Innocent explanations tested",
    proves: "Every innocent explanation the engine knows was checked against the evidence and none applies.",
    fillHint: "Filled by the engine once every innocence check can run on the S1 and S2 documents; it needs no request of its own.",
  },
  S5: {
    id: "S5",
    short: "Citable",
    label: "Citable document held",
    proves: "We hold the documents that show it, so the accusation can cite them by id.",
    fillHint: "Filled as soon as a document for a cited entry is held.",
  },
};

export function humanKind(kind: string | null | undefined): string {
  if (!kind) return "";
  const text = kind.replace(/_/g, " ");
  return text
    .replace(/\bsod\b/g, "SoD")
    .replace(/\bap\b/g, "AP")
    .replace(/\bar\b/g, "AR")
    .replace(/^./, (c) => c.toUpperCase());
}

export interface InnocenceCheck {
  test: string;
  result: string;
  detail: string | null;
}

/** Split an innocence_checked note ("tested against evidence 1,2. test: clear (why); test: n/a (why)"). */
export function parseInnocenceNote(note: string | null | undefined): { tested: number[]; checks: InnocenceCheck[] } {
  if (!note) return { tested: [], checks: [] };
  let body = note;
  let tested: number[] = [];
  const m = /^tested against evidence\s+([\d,\s]+)\.\s*/.exec(note);
  if (m) {
    tested = m[1]
      .split(",")
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isFinite(n) && n > 0);
    body = note.slice(m[0].length);
  }
  // split on "; " outside parentheses
  const parts: string[] = [];
  let depth = 0;
  let cur = "";
  for (let i = 0; i < body.length; i += 1) {
    const ch = body[i];
    if (ch === "(") depth += 1;
    if (ch === ")") depth = Math.max(0, depth - 1);
    if (ch === ";" && depth === 0) {
      parts.push(cur.trim());
      cur = "";
      continue;
    }
    cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  const checks = parts.map((p) => {
    const cm = /^(.*?):\s*([^()]+?)\s*(?:\((.*)\))?\.?$/.exec(p);
    if (!cm) return { test: p, result: "", detail: null };
    return { test: cm[1].trim(), result: cm[2].trim(), detail: cm[3]?.trim() ?? null };
  });
  return { tested, checks };
}

export interface PersonOnCase {
  personId: string;
  name: string | null;
  title: string | null;
  verdict: string;
  roles: string[];
  reasons: string[];
}

/** One card per person: role records grouped, the least cleared verdict wins (open beats did_their_job). */
export function groupRoleRecords(records: ApiRoleRecord[], suspectId?: string | null): PersonOnCase[] {
  const order: Record<string, number> = { open: 0, did_their_job: 2, cleared: 2 };
  const map = new Map<string, PersonOnCase>();
  for (const r of records) {
    const pid = r.person?.id;
    if (!pid || pid === suspectId) continue;
    let p = map.get(pid);
    if (!p) {
      p = { personId: pid, name: r.person?.name ?? null, title: r.person?.title ?? null, verdict: r.verdict, roles: [], reasons: [] };
      map.set(pid, p);
    }
    if ((order[r.verdict] ?? 1) < (order[p.verdict] ?? 1)) p.verdict = r.verdict;
    if (!p.roles.includes(r.role_on_case)) p.roles.push(r.role_on_case);
    if (r.reason && !p.reasons.includes(r.reason)) p.reasons.push(r.reason);
  }
  return Array.from(map.values()).sort((a, b) => (order[a.verdict] ?? 1) - (order[b.verdict] ?? 1));
}

export function verdictLabel(verdict: string | null | undefined): string {
  if (verdict === "did_their_job") return "Did their job";
  if (verdict === "cleared") return "Cleared";
  if (verdict === "open") return "Open";
  return verdict ? humanKind(verdict) : "No verdict";
}

export function isClearedVerdict(verdict: string | null | undefined): boolean {
  return verdict === "did_their_job" || verdict === "cleared";
}

export function formatMoney(amount: number | null | undefined): string {
  if (amount == null || !Number.isFinite(amount)) return "-";
  return amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Evidence rows that fill a slot, documents with a quoted field first. */
export function slotRows(h: ApiHypothesisDetail, slot: SlotId): ApiEvidenceRow[] {
  const ids = new Set(h.slot_evidence[slot] ?? []);
  const rows = h.evidence.filter((e) => ids.has(e.id));
  return rows.sort((a, b) => {
    const score = (e: ApiEvidenceRow) => (e.document_id ? 2 : 0) + (e.field_label ? 1 : 0) + (e.counted_db > 0 ? 1 : 0);
    return score(b) - score(a) || b.counted_db - a.counted_db || a.id - b.id;
  });
}

/** The cited entries and documents of a case, in slot order (no veto or bookkeeping rows). */
export function citedOf(h: ApiHypothesisDetail): { entries: string[]; documents: string[] } {
  const entries: string[] = [];
  const documents: string[] = [];
  const order: SlotId[] = ["S1", "S2", "S3", "S5", "S4"];
  const seenRows = new Set<number>();
  const push = (e: ApiEvidenceRow) => {
    if (seenRows.has(e.id)) return;
    seenRows.add(e.id);
    if (e.entry_number && !entries.includes(e.entry_number)) entries.push(e.entry_number);
    if (e.document_id && !documents.includes(e.document_id)) documents.push(e.document_id);
  };
  for (const s of order) slotRows(h, s).forEach(push);
  return { entries, documents };
}
