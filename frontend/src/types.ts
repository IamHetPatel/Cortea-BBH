export type DatasetName = 'practice' | 'final';

export interface AuditorUser {
  sub: string;
  name: string;
  email: string;
  phone: string;
  role: 'auditor';
  scope: string;
  amr: string[];
  jti: string;
  iat: number;
  exp: number;
}

export type VonageChannel = 'sms' | 'voice' | 'whatsapp' | 'email';

export interface AuthConfig {
  provider: string;
  auth_mode: 'jwt' | 'basic' | 'sandbox' | 'unconfigured';
  vonage_configured: boolean;
  channels: VonageChannel[];
  code_length: number;
  required_role: 'auditor';
  allowlist_enforced: boolean;
  dev_skip_enabled: boolean;
  sandbox_mode: boolean;
}

export interface OAuthAuthorizeResponse {
  request_id: string;
  state: string;
  channel: VonageChannel;
  masked_phone: string;
  masked_destination?: string;
  expires_in: number;
  sandbox?: boolean;
}

export interface OAuthVerifyResponse {
  code: string;
  state: string;
  expires_in: number;
}

export interface OAuthTokenResponse {
  access_token: string;
  token_type: 'Bearer';
  expires_in: number;
  scope: string;
  user: AuditorUser;
}

export interface UsageInfo {
  metered_units: number;
  transaction_units: number;
  unique_transaction_ids: number;
  requests: number;
  bytes_downloaded: number;
}

export interface DatasetStatus {
  ready: boolean;
  cached_transactions: number;
  cached_documents: number;
  usage: UsageInfo | null;
  accusations: {
    total: number;
    confirmed: number;
    wrong: number;
    standing: number;
  } | null;
}

export interface SystemStatus {
  team: string;
  api_base: string;
  token_configured: boolean;
  datasets: Record<DatasetName, DatasetStatus>;
}

export interface SmokingGun {
  code: string;
  severity: string;
  label: string;
  detail: string;
  document_id?: string;
  filename?: string;
  transaction_ids?: string[];
  linked_person?: {
    person_id: string;
    employee_no: string;
    name: string;
    title: string;
    department: string;
  };
  linked_tx?: string;
}

export interface OverviewData {
  dataset: DatasetName;
  company_name: string;
  company_code: string;
  total_lines: number;
  total_entries: number;
  min_date: string;
  max_date: string;
  total_volume: number;
  staff_count: number;
  supplier_count: number;
  customer_count: number;
  disclosure_count: number;
  sources: { source: string; lines: number; entries: number; total_debit: number }[];
  monthly_trends: { month: string; revenue: number; ap_spend: number; payroll: number; expenses: number }[];
  cached_transactions: number;
  cached_documents: number;
  smoking_gun_count: number;
  smoking_guns: SmokingGun[];
  shared_account_count: number;
  usage: UsageInfo | null;
  accusations_summary: { total: number; confirmed: number; wrong: number };
}

export type LeadResolutionStatus =
  | 'pending'
  | 'pulled_needs_review'
  | 'smoking_gun_ready'
  | 'cleared_by_evidence'
  | 'confirmed_culprit';

export interface NextRecommendedPull {
  lead_id: string;
  title: string;
  category: string;
  entry_id: string;
  voi_score: number;
  voi_reason: string;
  cost_units: number;
}

export interface CategoryPosterior {
  posterior_precision: number;
  hits: number;
  misses: number;
  pulls: number;
}

export interface Lead {
  lead_id: string;
  category: string;
  title: string;
  severity: 'critical' | 'high' | 'medium' | 'low';
  score: number;
  materiality: number;
  description: string;
  involved_entities: Record<string, any>;
  declared_disclosure: { filed_on: string; employee_raw: string; supplier_name: string; nature: string }[] | null;
  recommended_pbc_ids: string[];
  all_transaction_ids: string[];
  free_records_refs: string[];
  cached_rec_count: number;
  uncached_rec_cost: number;
  cached_total_count: number;
  smoking_guns: { code: string; label: string }[];
  corroborating_detectors?: string[];
  resolution_status?: LeadResolutionStatus;
  entity_key?: string;
  voi_score?: number;
  voi_reason?: string;
}

export interface LeadsResponse {
  dataset: DatasetName;
  total: number;
  categories: Record<string, number>;
  leads: Lead[];
  next_recommended_pull?: NextRecommendedPull | null;
  category_posteriors?: Record<string, CategoryPosterior>;
  pending_leads_count?: number;
}

export interface LedgerEntry {
  entry_id: string;
  posting_date: string;
  source: string;
  doc_num: string;
  memo: string;
  preparer: string;
  preparer_id: string;
  approver: string;
  approver_id: string;
  total_debit: number;
  total_credit: number;
  line_count: number;
  accounts_summary: string;
  pbc_cached?: boolean;
}

export interface RedFlag {
  code: string;
  severity: string;
  label: string;
  detail?: string;
  matches?: string[];
}

export interface PBCDocument {
  document_id: string;
  filename: string;
  content_type: string;
  bytes?: number;
  transaction_ids: string[];
  red_flags: RedFlag[];
  accounts?: string[];
  person_ids?: string[];
  entry_ids?: string[];
  text_preview?: string;
  parsed?: {
    kind: string;
    text: string;
    ocr_used?: boolean;
    ocr_engine?: string;
    tables?: any[];
    vision_extraction?: {
      document_type?: string;
      merchant_or_issuer?: string | null;
      document_number?: string | null;
      date?: string | null;
      currency?: string | null;
      subtotal?: number | null;
      tax?: number | null;
      total?: number | null;
      payment_method?: string | null;
      is_cropped_or_partial?: boolean;
      notable_or_handwritten_notes?: string[];
      model?: string;
    } | null;
    ai_analysis?: {
      summary?: string;
      risk_level?: string;
      forensic_labels?: string[];
      suspicious_signals?: { label: string; quote: string; person_ids?: string[]; explanation: string }[];
      innocent_context?: { label: string; quote: string; person_ids?: string[]; explanation: string }[];
      model?: string;
    } | null;
  };
}

export interface PersonAttribution {
  person_id: string;
  employee_no: string;
  name: string;
  title: string;
  department: string;
  ledger_roles: string[];
  classification: 'strong_suspect' | 'suspect' | 'investigate' | 'keyer_only' | 'referenced';
  classification_label: string;
  attribution_score: number;
  independent_doc_types: number;
  benefit: string[];
  knowledge: string[];
  opportunity: string[];
}

export interface EvidenceCheck {
  code: string;
  status: 'pass' | 'fail' | 'caution';
  label: string;
  detail: string;
  document_id?: string | null;
  filename?: string | null;
}

export interface EvidenceVerdict {
  status: 'fraud_indicated' | 'likely_not_fraud' | 'needs_review' | 'no_documents';
  headline: string;
  summary: string;
  checks: EvidenceCheck[];
}

export interface EntryDetail {
  entry: LedgerEntry;
  lines: {
    line_no: number;
    line_id: string;
    parent_line_id: string;
    account: string;
    account_clean: string;
    debit: number;
    credit: number;
    status: string;
  }[];
  doa_check: {
    self_approved: boolean;
    approver_title?: string;
    approver_limit: number | null;
    over_limit: boolean;
    active_delegations: { from: string; to: string; valid_from: string; valid_to: string; scope: string }[];
  };
  related_entries: {
    entry_id: string;
    posting_date: string;
    source: string;
    doc_num: string;
    memo: string;
    total_debit: number;
    preparer: string;
    approver: string;
    pbc_cached?: boolean;
  }[];
  disclosures: { filed_on: string; employee: string; person_id: string; supplier: string; nature: string }[];
  pbc_cached: boolean;
  pbc_cost_if_fetched: number;
  documents: PBCDocument[];
  unavailable: { transaction_id: string; reason?: string; item?: string }[];
  smoking_guns: SmokingGun[];
  trap_warnings: { type: string; code: string; label: string; detail: string }[];
  person_attributions?: PersonAttribution[];
  evidence_verdict?: EvidenceVerdict;
}

export interface GraphNode {
  id: string;
  type: 'person' | 'transaction' | 'document' | 'bank_account';
  label: string;
  meta: Record<string, any>;
}

export interface GraphEdge {
  source: string;
  target: string;
  relation: string;
  risk: 'normal' | 'high' | 'critical';
}

export interface EvidenceGraph {
  dataset: DatasetName;
  node_count: number;
  edge_count: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
  shared_accounts: { account: string; linked_entities: string[] }[];
  smoking_guns: SmokingGun[];
}

export interface StaffMember {
  person_id: string;
  employee_no: string;
  name: string;
  title: string;
  department: string;
  site: string;
  manager_id: string;
  prepared_count: number;
  prepared_volume: number;
  approved_count: number;
  approved_volume: number;
  approval_limit: string;
  access_rights: string[];
  disclosures: { supplier: string; nature: string; filed_on: string }[];
}

export interface Accusation {
  accusation_id: string;
  name: string;
  employee_id?: string;
  transaction_ids: string[];
  document_ids?: string[];
  reasoning?: string;
  correct?: boolean | null;
  withdrawn?: boolean;
  message?: string;
  submitted_at?: string;
  total_amount?: number;
  entry_summaries?: {
    entry_id: string;
    posting_date: string;
    source: string;
    doc_num: string;
    memo: string;
    total_debit: number;
    preparer: string;
    approver: string;
  }[];
  cited_documents?: { document_id: string; filename: string; content_type: string }[];
  smoking_guns?: SmokingGun[];
}
