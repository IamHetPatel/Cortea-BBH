import { z } from "zod";

const API_BASE = import.meta.env.VITE_ENGINE_API_URL ?? "/api";

async function fetchJson<T>(
  path: string,
  schema: z.ZodType<T>,
  init?: RequestInit,
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = (await res.json()) as { error?: string };
      if (err.error) detail = err.error;
    } catch {
      // keep status text
    }
    throw new Error(detail);
  }
  const raw = await res.json();
  return schema.parse(raw);
}

export const PersonRefSchema = z.object({
  id: z.string(),
  name: z.string().nullable(),
  title: z.string().nullable(),
});

export const SlotsSchema = z.object({
  S1: z.boolean(),
  S2: z.boolean(),
  S3: z.boolean(),
  S4: z.boolean(),
  S5: z.boolean(),
});

export const SummarySchema = z.object({
  dataset: z.string(),
  entries: z.number(),
  persons: z.number(),
  documents_held: z.number(),
  documents_parsed: z.number(),
  entries_with_documents: z.number(),
  units_spent: z.number(),
  hypotheses: z.object({
    total: z.number(),
    by_status: z.record(z.string(), z.number()),
  }),
  prior_db: z.number().nullable(),
});

export const MonthlyVolumeSchema = z.object({
  dataset: z.string(),
  entry_count: z.number(),
  line_count: z.number(),
  date_range: z.object({
    min: z.string().nullable(),
    max: z.string().nullable(),
  }),
  preparer_count: z.number(),
  approver_count: z.number(),
  monthly: z.array(
    z.object({
      month: z.string(),
      count: z.number(),
      volume: z.number().nullable(),
    }),
  ),
});

export const HypothesisSummarySchema = z.object({
  id: z.number(),
  person: PersonRefSchema.nullable(),
  act: z.string(),
  party: z.string(),
  score_db: z.number(),
  probability: z.number(),
  slots: SlotsSchema,
  vetoes: z.number(),
  status: z.string(),
  computed_status: z.string(),
  stored_status: z.string(),
  next_empty_slot: z.string().nullable(),
  rank: z.number().optional(),
});

export const HypothesesListSchema = z.object({
  total: z.number(),
  matched: z.number(),
  hypotheses: z.array(HypothesisSummarySchema),
});

export const EvidenceRowSchema = z.object({
  id: z.number(),
  kind: z.string(),
  weight_db: z.number(),
  counted_db: z.number(),
  cap_reason: z.string().nullable(),
  slot: z.string(),
  fills_slot: z.string().nullable(),
  group_key: z.string(),
  entry_number: z.string().nullable(),
  document_id: z.string().nullable(),
  field_label: z.string().nullable(),
  field_value: z.string().nullable(),
  source: z.string(),
  note: z.string().nullable(),
  created_at: z.string(),
});

export const RoleRecordSchema = z.object({
  person: PersonRefSchema.nullable(),
  role_on_case: z.string(),
  verdict: z.string(),
  reason: z.string().nullable(),
});

export const HypothesisDetailSchema = HypothesisSummarySchema.extend({
  prior_db: z.number(),
  evidence: z.array(EvidenceRowSchema),
  slot_evidence: z.record(z.string(), z.array(z.number())),
  veto_evidence: z.array(z.unknown()),
  role_records: z.array(RoleRecordSchema),
});

export const EntriesPageSchema = z.object({
  dataset: z.string(),
  total: z.number(),
  filtered: z.number(),
  page: z.number(),
  limit: z.number(),
  sources: z.array(z.string()),
  rows: z.array(
    z.object({
      entry_number: z.string(),
      posting_date: z.string(),
      source: z.string(),
      document_number: z.string().nullable(),
      memo: z.string().nullable(),
      amount: z.number(),
      preparer_id: z.string().nullable(),
      approver_id: z.string().nullable(),
      party_name: z.string().nullable(),
      line_count: z.number(),
      account: z.string().nullable(),
      line_id: z.string().nullable(),
    }),
  ),
});

export const EntryDetailSchema = z.object({
  entry: z.object({
    entry_number: z.string(),
    posting_date: z.string(),
    source: z.string(),
    document_number: z.string().nullable(),
    memo: z.string().nullable(),
    amount: z.number(),
    preparer_id: z.string().nullable(),
    approver_id: z.string().nullable(),
    party_kind: z.string().nullable(),
    party_name: z.string().nullable(),
    ref: z.string().nullable(),
    memo_kind: z.string().nullable(),
  }),
  preparer: PersonRefSchema.nullable(),
  approver: PersonRefSchema.nullable(),
  employee: PersonRefSchema.nullable(),
  lines: z.array(
    z.object({
      line_id: z.string(),
      account: z.string(),
      debit: z.number().nullable(),
      credit: z.number().nullable(),
    }),
  ),
  documents: z.array(
    z.object({
      document_id: z.string(),
      kind: z.string(),
      filename: z.string(),
      content_type: z.string().nullable(),
      parsed: z.number(),
    }),
  ),
  payments: z.array(z.record(z.string(), z.unknown())),
  invoices: z.array(z.record(z.string(), z.unknown())),
  requested: z.record(z.string(), z.unknown()).nullable(),
  evidence: z.array(
    z.object({
      id: z.number(),
      hypothesis_id: z.number(),
      kind: z.string(),
      slot: z.string(),
      document_id: z.string().nullable(),
    }),
  ),
});

export const DocumentDetailSchema = z.object({
  document: z.object({
    document_id: z.string(),
    kind: z.string(),
    filename: z.string(),
    content_type: z.string().nullable(),
    content_sha: z.string().nullable(),
    parsed: z.number(),
    raw_url: z.string(),
  }),
  entries: z.array(z.string()),
  fields: z.array(
    z.object({
      id: z.number(),
      section: z.string().nullable(),
      row_index: z.number().nullable(),
      label: z.string(),
      value: z.string().nullable(),
      person_id: z.string().nullable(),
    }),
  ),
});

export const PlanItemSchema = z.object({
  entry_number: z.string(),
  hypothesis_id: z.number().nullable().optional(),
  person: z.string().nullable().optional(),
  party: z.string().nullable().optional(),
  slot: z.string().nullable().optional(),
  score: z.number().nullable().optional(),
  reason: z.string().nullable().optional(),
  entry_type: z.string().nullable().optional(),
});

export const PlanResponseSchema = z.object({
  n: z.number(),
  plan: z.array(PlanItemSchema),
});

export const GraphResponseSchema = z.object({
  hypothesis: z.number(),
  nodes: z.array(
    z.object({
      id: z.string(),
      type: z.string(),
      label: z.string(),
      ref: z.string(),
      suspect: z.boolean().optional(),
      verdict: z.string().optional(),
    }),
  ),
  edges: z.array(
    z.object({
      from: z.string(),
      to: z.string(),
      label: z.string(),
    }),
  ),
});

export const KgCollisionSchema = z.object({
  kind: z.string(),
  strength: z.string(),
  score: z.number(),
  summary: z.string(),
  entries: z.array(z.string()),
  documents: z.array(z.string()),
});

export const KgSubgraphSchema = z.object({
  nodes: z.array(
    z.object({
      id: z.string(),
      type: z.string(),
      label: z.string(),
    }),
  ),
  edges: z.array(
    z.object({
      src: z.string(),
      dst: z.string(),
      type: z.string(),
      source: z.string(),
      collision: z.boolean().optional(),
    }),
  ),
  collisions: z.array(KgCollisionSchema).optional(),
});

export const ReasoningResponseSchema = z.object({
  hypothesis_id: z.number(),
  draft: z.boolean(),
  reasoning: z.string(),
});

export const AccusationsListSchema = z.object({
  dataset: z.string(),
  live: z.boolean(),
  accusations: z.array(z.record(z.string(), z.unknown())),
});

export const PbcResponseSchema = z.object({
  dataset: z.string(),
  requested: z.array(z.string()),
  skipped_cached: z.array(z.string()),
  units_spent: z.number(),
});

export type Summary = z.infer<typeof SummarySchema>;
export type MonthlyVolume = z.infer<typeof MonthlyVolumeSchema>;
export type HypothesisSummary = z.infer<typeof HypothesisSummarySchema>;
export type HypothesisDetail = z.infer<typeof HypothesisDetailSchema>;
export type EntriesPage = z.infer<typeof EntriesPageSchema>;
export type EntryDetail = z.infer<typeof EntryDetailSchema>;
export type DocumentDetail = z.infer<typeof DocumentDetailSchema>;
export type PlanItem = z.infer<typeof PlanItemSchema>;
export type GraphResponse = z.infer<typeof GraphResponseSchema>;

export const engineApi = {
  getSummary: () => fetchJson("/summary", SummarySchema),
  getMonthlyVolume: () => fetchJson("/monthly-volume", MonthlyVolumeSchema),
  getHypotheses: (params?: { status?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.status && params.status !== "all") qs.set("status", params.status);
    qs.set("limit", String(params?.limit ?? 100));
    return fetchJson(`/hypotheses?${qs.toString()}`, HypothesesListSchema);
  },
  getHypothesis: (id: number) => fetchJson(`/hypotheses/${id}`, HypothesisDetailSchema),
  getGraph: (hypothesisId: number) =>
    fetchJson(`/graph?hypothesis=${hypothesisId}`, GraphResponseSchema),
  getKg: (hypothesisId: number) =>
    fetchJson(`/kg?hypothesis=${hypothesisId}&hops=2`, KgSubgraphSchema),
  getEntries: (params: {
    page?: number;
    limit?: number;
    filter?: string;
    source?: string;
    q?: string;
  }) => {
    const qs = new URLSearchParams();
    qs.set("page", String(params.page ?? 1));
    qs.set("limit", String(params.limit ?? 100));
    if (params.filter && params.filter !== "all") qs.set("filter", params.filter);
    if (params.source && params.source !== "all") qs.set("source", params.source);
    if (params.q?.trim()) qs.set("q", params.q.trim());
    return fetchJson(`/entries?${qs.toString()}`, EntriesPageSchema);
  },
  getEntry: (entryNumber: string) =>
    fetchJson(`/entries/${encodeURIComponent(entryNumber)}`, EntryDetailSchema),
  getDocument: (docId: string) =>
    fetchJson(`/documents/${encodeURIComponent(docId)}`, DocumentDetailSchema),
  getPlan: (n = 20) => fetchJson(`/plan?n=${n}`, PlanResponseSchema),
  getReasoning: (hypothesisId: number, draft = true) =>
    fetchJson(
      `/hypotheses/${hypothesisId}/reasoning${draft ? "?draft=1" : ""}`,
      ReasoningResponseSchema,
      { method: "POST" },
    ),
  getAccusations: () => fetchJson("/accuse", AccusationsListSchema),
  requestPbc: (transactionIds: string[]) =>
    fetchJson("/pbc", PbcResponseSchema, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": `ui-${transactionIds.join("-")}-${Date.now()}`,
      },
      body: JSON.stringify({ transaction_ids: transactionIds.slice(0, 3) }),
    }),
  submitAccusation: (payload: {
    name: string;
    employee_id: string;
    transaction_ids: string[];
    document_ids: string[];
    reasoning: string;
  }) =>
    fetchJson("/accuse", z.object({ dataset: z.string(), result: z.record(z.string(), z.unknown()) }), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  withdrawAccusation: (accusationId: string) =>
    fetchJson(`/accuse/${encodeURIComponent(accusationId)}`, z.object({ withdrawn: z.boolean() }), {
      method: "DELETE",
    }),
};
