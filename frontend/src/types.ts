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
  block_api_requests?: boolean;
  server_boot_id?: string;
  practice_clean_slate?: boolean;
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
  | 'filed_standing'
  | 'confirmed_culprit';

export interface MatchedAccusation {
  accusation_id: string;
  name: string;
  employee_id?: string;
  correct: boolean | null;
}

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
  /** Entries of this lead whose documents are already held, recommended ones first. */
  cached_entry_ids?: string[];
  smoking_guns: { code: string; label: string }[];
  corroborating_detectors?: string[];
  resolution_status?: LeadResolutionStatus;
  matched_accusation?: MatchedAccusation | null;
  entity_key?: string;
  voi_score?: number;
  voi_reason?: string;
  engine_proof?: EngineProofBadge | null;
  /** The engine's accusable case is about this lead's person (or the person behind a supplier/payee lead): 0 more units. */
  proof_complete?: boolean;
  /** Proof entries whose documents are already held; "Inspect proof" opens one of them for 0 units. */
  proof_entries_held?: string[];
}

export interface EngineSlotEvidenceItem {
  id: number;
  kind: string;
  entry_number: string | null;
  document_id: string | null;
  field_label: string | null;
  field_value: string | null;
  note: string | null;
}

export interface EngineSlotDetail {
  filled: boolean;
  label: string;
  desc: string;
  count: number;
  items: EngineSlotEvidenceItem[];
}

export interface EngineVetoDetail {
  id: number;
  kind: string;
  entry_number: string | null;
  document_id: string | null;
  note: string | null;
}

export interface EnginePersonRef {
  id: string;
  name: string | null;
  title: string | null;
}

export interface EngineProofBadge {
  hypothesis_id: number;
  status: 'accusable' | 'open' | 'vetoed' | 'accused' | 'dropped';
  slots_filled: number;
  slots: { S1: boolean; S2: boolean; S3: boolean; S4: boolean; S5: boolean };
  vetoes: number;
  score_db: number;
  act: string;
  party: string;
  person: EnginePersonRef | null;
  next_empty_slot: string | null;
  entry_numbers?: string[];
}

export interface EngineHypothesis {
  id: number;
  rank?: number;
  person: EnginePersonRef | null;
  act: string;
  party: string;
  score_db: number;
  probability: number;
  slots: { S1: boolean; S2: boolean; S3: boolean; S4: boolean; S5: boolean };
  slots_filled: number;
  slot_details: Record<'S1' | 'S2' | 'S3' | 'S4' | 'S5', EngineSlotDetail>;
  vetoes: number;
  veto_details: EngineVetoDetail[];
  status: 'accusable' | 'open' | 'vetoed' | 'accused' | 'dropped';
  next_empty_slot: string | null;
  entry_numbers: string[];
  document_ids: string[];
  role_records: {
    person: EnginePersonRef | null;
    role_on_case: string;
    verdict: string;
    reason: string;
  }[];
}

export interface EngineKGCollision {
  key: { id: string; type: string; label: string };
  kind: string;
  strength: 'doc' | 'inferred' | string;
  flags: string[];
  score: number;
  staff_ids: string[];
  entries: string[];
  documents: string[];
  summary: string;
  staff?: any[];
  counterparties?: any[];
}

export interface EnginePlanRow {
  entry_number: string;
  hypothesis_id: number;
  slot: string;
  reason: string;
  score: number;
  kinds_expected?: string[];
  person: EnginePersonRef | null;
  act: string | null;
  party: string | null;
  hypothesis_status: string | null;
  slots_filled: number;
  pbc_cached?: boolean;
}

export interface EngineSummary {
  ready: boolean;
  dataset: DatasetName;
  entries: number;
  persons: number;
  documents_held: number;
  documents_parsed: number;
  units_spent: number;
  hypotheses: { total: number; by_status: Record<string, number> };
  accusable_count: number;
  vetoed_count: number;
  open_count: number;
  kg_counts: {
    nodes: Record<string, number>;
    edges: Record<string, number>;
    edge_sources: Record<string, number>;
  };
  kg_collisions_count: number;
  kg_doc_collisions_count: number;
  plan_count?: number;
  final_only_detectors: { name: string; label: string; desc: string }[];
}

export interface EngineEntryContext {
  ready: boolean;
  hypotheses: EngineHypothesis[];
  kg_collisions: EngineKGCollision[];
}

export interface EngineVerification {
  available: boolean;
  matched_hypothesis_id?: number | null;
  status: 'accusable' | 'open' | 'vetoed' | 'no_hypothesis' | 'unavailable';
  slots_filled: number;
  slots: { S1: boolean; S2: boolean; S3: boolean; S4: boolean; S5: boolean };
  slot_details?: Record<'S1' | 'S2' | 'S3' | 'S4' | 'S5', EngineSlotDetail>;
  vetoes: EngineVetoDetail[];
  score_db?: number | null;
  probability?: number | null;
  act?: string | null;
  party?: string | null;
  next_empty_slot?: string | null;
  entry_numbers?: string[];
  document_ids?: string[];
  summary: string;
}

export interface PartnersStatus {
  clickhouse: {
    available: boolean;
    mode: string;
    chdb_installed: boolean;
    chdb_version: string | null;
    cloud_configured: boolean;
    cloud_host: string | null;
    telemetry_engine: string | null;
  };
  aikido: {
    installed: boolean;
    version: string | null;
    active: boolean;
    middleware_attached: boolean;
    mode: string;
    token_configured: boolean;
    error: string | null;
  };
  vonage: {
    configured: boolean;
    sandbox_mode: boolean;
    oauth_enabled: boolean;
    channels: string[];
  };
  gemini: {
    configured: boolean;
    model: string;
  };
}

export interface ClickHouseOlapAnalytics {
  available: boolean;
  dataset: DatasetName;
  error?: string;
  engine?: PartnersStatus['clickhouse'];
  elapsed_ms?: number;
  query_stats?: {
    rows_read: number;
    bytes_read: number;
    throughput_rows_per_sec: number;
    ledger_file: string;
  };
  core?: Record<string, any>;
  sources?: {
    source: string;
    lines: number;
    entries: number;
    human_preparers: number;
    unapproved_entries: number;
    self_approved_entries: number;
    total_debit: number;
    p50_debit: number;
    p95_debit: number;
    max_debit: number;
  }[];
  benford?: {
    sample_entries: number;
    chi_squared: number;
    mad: number;
    conformity: string;
    digits: {
      digit: number;
      count: number;
      observed_pct: number;
      expected_pct: number;
      delta_pct: number;
    }[];
  };
  top_preparers?: Record<string, any>[];
  monthly?: {
    month: string;
    entries: number;
    total_debit: number;
    weekend_entries: number;
    round_hundred_entries: number;
  }[];
  preset_queries?: { id: string; label: string; sql: string }[];
  telemetry?: {
    available: boolean;
    engine?: string;
    total_events: number;
    total_cache_hits?: number;
    total_units_logged?: number;
    by_event_type: {
      event_type: string;
      events: number;
      p50_ms: number;
      p95_ms: number;
      metered_units: number;
      cache_hits: number;
    }[];
    recent_events: {
      ts: string;
      dataset: string;
      event_type: string;
      actor: string;
      elapsed_ms: number;
      units_delta: number;
      cache_hit: number;
      detail: string;
    }[];
  };
}

export interface ClickHouseQueryResult {
  dataset: DatasetName;
  engine: string;
  elapsed_ms: number;
  rows_read: number;
  bytes_read: number;
  row_count: number;
  columns: string[];
  rows: Record<string, any>[];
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

export interface DetectorSample {
  lead_id: string;
  title: string;
  category: string;
  score: number;
  materiality: number;
  tx_count: number;
  sample_entry_id: string | null;
}

export interface DetectorTrace {
  index: number;
  fn_name: string;
  name: string;
  family: string;
  method_type: string;
  scope_source: string;
  rows_scanned: number;
  summary: string;
  raw_hits: number;
  surviving_leads: number;
  elapsed_ms: number;
  error: string | null;
  top_samples: DetectorSample[];
}

/** One "just under a policy limit" band from /statistics (band_low <= amount < threshold). */
export interface NearThresholdBand {
  key: string;
  threshold: number;
  band_low: number;
  entries: number;
  /** "parsed" = read from the company's policy/authority files; "inferred"/"default" = fallback. */
  source: 'parsed' | 'inferred' | 'default' | string;
}

export interface PipelineTrace {
  dataset: DatasetName;
  funnel: {
    ledger_lines: number;
    journal_entries: number;
    detectors_run: number;
    detectors_with_hits: number;
    raw_detector_hits: number;
    merged_duplicates: number;
    corroborated_leads: number;
    final_leads: number;
    fusion_ms: number;
    voi_picker_ms: number;
    total_elapsed_ms: number;
  };
  source_counts: Record<string, number>;
  policy_thresholds: Record<string, any>;
  detectors: DetectorTrace[];
  category_posteriors: Record<string, CategoryPosterior>;
  next_recommended_pull?: NextRecommendedPull | null;
  pending_leads_count?: number;
  het_engine?: EngineSummary;
}

export type AutonomyMode = 'manual' | 'assisted' | 'autonomous';

export interface AutonomySettings {
  mode: AutonomyMode;
  autoClearLookalikes: boolean;
  requireMultiDocForAutoAccuse: boolean;
}

export interface EvidenceChainItem {
  step: string;
  detail: string;
}

export interface DocumentProposal {
  lead_id: string;
  entity_name: string;
  category: string;
  score: number;
  voi_score: number;
  voi_reason: string;
  materiality: number;
  entry_id: string;
  posting_date: string;
  source: string;
  doc_num?: string;
  memo: string;
  preparer?: string;
  approver?: string;
  total_debit: number;
  lines?: { account: string; debit: number; credit: number }[];
  doa_check?: {
    self_approved: boolean;
    over_limit: boolean;
    approver_limit: number | null;
  };
  already_retrieved: boolean;
  cost_units: number;
  has_disclosure: boolean;
  evidence_chain: EvidenceChainItem[];
}

export interface AccusationProposal {
  lead_id: string | null;
  entity_name: string;
  category: string;
  entry_id: string;
  suspect: {
    person_id: string;
    employee_no: string;
    name: string;
    title: string;
    department: string;
    classification: string;
    classification_label: string;
    independent_doc_types: number;
    benefit: string[];
    knowledge: string[];
  };
  innocent_staff: {
    person_id: string;
    name: string;
    title: string;
    classification_label: string;
  }[];
  transaction_ids: string[];
  document_ids: string[];
  cited_documents: { document_id: string; filename: string; content_type: string }[];
  total_amount: number;
  draft_reasoning: string;
  evidence_chain: EvidenceChainItem[];
  checks: EvidenceCheck[];
  auto_accuse_eligible: boolean;
  auto_accuse_reason: string;
  /** Set when autopilot stopped before filing (a person approves every accusation). */
  filing_note?: string;
  /** Server-side false-accusation safety check for this proposal (same shape as /accusations/preflight). */
  safety_check?: AccusationSafetyCheck | null;
}

export interface AutopilotProposalResponse {
  dataset: DatasetName;
  pending_leads_count: number;
  pending_accusations: AccusationProposal[];
  next_document: DocumentProposal | null;
}

export interface AccusationSafetyCheck {
  verdict: 'safe_to_submit' | 'caution' | 'high_false_accusation_risk';
  can_auto_accuse: boolean;
  /** Optional explicit eligibility flags (newer backend builds); treated as extra vetoes when false. */
  auto_accuse_eligible?: boolean;
  eligible?: boolean;
  person_id: string;
  person_name: string;
  has_factual_contradiction: boolean;
  contradictions: { code: string; label: string; detail: string; filename: string }[];
  person_classification: string;
  person_classification_label: string;
  is_keyer_only: boolean;
  independent_doc_types: number;
  collusion_signals: { code: string; severity: string; label: string; detail: string; linked_actors?: string[] }[];
  blockers: string[];
  warnings: string[];
  exculpatory_notes: string[];
  engine_verification?: EngineVerification;
}

export interface AutopilotStepResponse {
  done: boolean;
  outcome: 'cleared_innocent' | 'proposal_ready' | 'auto_accused' | 'needs_review' | 'no_more_leads';
  lead_id?: string | null;
  entity_name?: string;
  category?: string;
  entry_id?: string;
  metered_units_spent: number;
  documents_count?: number;
  message?: string;
  verdict?: EvidenceVerdict;
  proposal?: AccusationProposal | null;
  accusation_result?: any;
  /** Set when this step was a benefit check (the person's own record) and it completed an engine case. */
  engine_case_ready?: boolean;
  benefit_probe?: {
    hypothesis_id: number;
    person_id: string;
    person_name: string;
    act: string;
    party: string;
    entry_id: string;
    case_ready_id: number | null;
  } | null;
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

export interface DocumentHighlight {
  match: string;
  reason: string;
  severity: 'fraud' | 'caution' | 'cleared';
  source: string;
}

export interface PBCDocument {
  document_id: string;
  filename: string;
  content_type: string;
  bytes?: number;
  transaction_ids: string[];
  red_flags: RedFlag[];
  highlights?: DocumentHighlight[];
  cross_referenced?: boolean;
  cross_ref_reason?: string;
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
  engine_context?: EngineEntryContext;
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

export interface PersonProfile {
  dataset: DatasetName;
  staff: StaffMember & {
    manager_name: string | null;
    manager_title: string | null;
    direct_reports: { person_id: string; name: string; title: string; department: string }[];
  };
  extracted_profile: {
    home_address: string | null;
    payroll_accounts: string[];
    personnel_doc_id: string | null;
    personnel_filename: string | null;
  };
  delegations: {
    direction: 'received' | 'granted';
    from: string;
    from_id: string;
    to: string;
    to_id: string;
    valid_from: string;
    valid_to: string;
    scope: string;
  }[];
  accounts: string[];
  entries: {
    entry_id: string;
    posting_date: string;
    source: string;
    doc_num: string;
    memo: string;
    total_debit: number;
    preparer: string;
    approver: string;
    roles: string[];
    pbc_cached: boolean;
  }[];
  documents: {
    document_id: string;
    filename: string;
    content_type: string;
    transaction_ids: string[];
    red_flags: RedFlag[];
    accounts: string[];
    is_personnel_file: boolean;
    text_preview: string;
  }[];
  engine_context?: EngineEntryContext;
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

export interface FileSearchHit {
  filename: string;
  match_in: 'name' | 'content';
  content_matched: boolean;
  snippet: string;
  line_no: number | null;
}

export interface DocumentSearchHit extends FileSearchHit {
  document_id: string;
  transaction_ids: string[];
}

export interface RecordSearchHit extends FileSearchHit {
  path: string;
  title: string;
}

export interface FileSearchResponse {
  dataset: DatasetName;
  terms: string[];
  documents: { total: number; hits: DocumentSearchHit[] };
  records: { total: number; hits: RecordSearchHit[] };
}
