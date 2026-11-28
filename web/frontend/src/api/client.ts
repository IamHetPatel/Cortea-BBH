export type DatasetName = 'practice' | 'final';

export interface SummaryResponse {
  dataset: DatasetName;
  ingest_report: {
    ledger_lines?: number;
    ledger_entries?: number;
    unbalanced_entries?: number;
    tb_accounts_checked?: number;
    tb_max_abs_diff?: number;
    account_join_pct?: number;
    preparer_join_pct?: number;
    approver_join_pct?: number;
    ap_supplier_join_pct?: number;
    customer_join_pct?: number;
    records_parsed?: number;
    records_errors?: number;
    further_pages_warnings?: string[];
  };
  baseline: {
    company_name?: string;
    expense_second_approval_from?: number;
    expense_receipt_required_from?: number;
    payment_run_weekdays?: number[];
  };
  funnel: {
    total_entries: number;
    neutralized_entries: number;
    raw_signals: number;
    total_clusters: number;
    fdr_clusters: number;
    lookalike_groups: number;
  };
  budget: {
    metered_units: number;
    budget_cap: number;
    max_units_per_lead: number;
    cache_hits_saved: number;
    server_usage: Record<string, number> | null;
  };
  progress: {
    cases_total: number;
    cases_ready: number;
    cases_accused: number;
    cases_cleared: number;
    accusations_submitted: number;
    accusations_correct: number;
    accusations_wrong: number;
  };
  gemini_configured: boolean;
}

export interface LeadItem {
  lead_id: string;
  case_id: string;
  scheme_family: string;
  detector_ids: string[];
  entity_type: string;
  entity_id: string;
  entity_label: string;
  signal_count: number;
  cct_p: number;
  bh_q: number;
  priority_score: number;
  dollar_exposure: number;
  first_probe_tx: string;
  first_probe_cached: boolean;
  summaries: string[];
  entry_count: number;
  case_status: string;
  evidence_tier: string;
  posterior_prob: number | null;
  units_spent: number;
  suspect_name: string | null;
  suspect_person_id: string | null;
}

export interface AutoClearedItem {
  clear_id: string;
  category: string;
  entity_id: string;
  entity_name: string;
  entry_count: number;
  dollar_amount: number;
  sample_entries: string[];
  reason: string;
  evidence_path: string;
}

export interface TickmarkCitation {
  tick: string;
  claim: string;
  source_kind: 'pbc' | 'records' | 'ledger' | 'unavailable';
  document_id?: string | null;
  record_path?: string | null;
  entry_number?: string | null;
  verbatim_quote: string;
}

export interface PersonDisposition {
  person_id: string;
  name: string;
  role_on_ledger: string;
  disposition: 'pending' | 'accused' | 'cleared_with_evidence' | 'escalated';
  evidence_doc_id?: string | null;
  notes?: string | null;
}

export interface CaseWorkpaperData {
  case_id: string;
  dataset: DatasetName;
  status: string;
  evidence_tier: string;
  posterior_prob: number | null;
  sprt_llr: number;
  units_spent: number;
  suspect: {
    person_id: string | null;
    name: string | null;
    employee_no: string | null;
  };
  lead: {
    lead_id: string;
    scheme_family: string;
    entity_id: string;
    entity_label: string;
    cct_p: number;
    bh_q: number;
    dollar_exposure: number;
    first_probe_tx: string;
    summaries: string[];
    top_entries: string[];
  };
  prosecutor: Record<string, any> | null;
  defense: Record<string, any> | null;
  tickmarks: TickmarkCitation[];
  reasoning_draft: string;
  dispositions: PersonDisposition[];
  all_clerks_resolved: boolean;
  artifact_tree: {
    ledger: Array<Record<string, any>>;
    records: Array<{ path: string; label: string; kind: string }>;
    pbc_vault: Array<{
      document_id: string;
      filename: string;
      content_type: string;
      doc_type_class: string | null;
      sha256: string | null;
    }>;
    unavailable: Array<{ reference: string; status: string; reason: string; transaction_id?: string }>;
  };
  graph_collisions: Array<Record<string, any>>;
  probed_transactions: string[];
}

export interface PbcPreflightData {
  transaction_id: string;
  valid_format: boolean;
  exists_in_ledger: boolean;
  entry: Record<string, any> | null;
  cache_hit: boolean;
  cached_state: string | null;
  estimated_cost_units: number;
  idempotency_key: string;
  budget: {
    current_used: number;
    projected_used: number;
    dataset_cap: number;
    lead_used: number;
    lead_cap: number;
  };
  rationale: string;
  can_execute: boolean;
  warnings: string[];
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(path);
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status}: ${txt}`);
  }
  return res.json();
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status}: ${txt}`);
  }
  return res.json();
}

export async function apiDelete<T>(path: string): Promise<T> {
  const res = await fetch(path, { method: 'DELETE' });
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status}: ${txt}`);
  }
  return res.json();
}
