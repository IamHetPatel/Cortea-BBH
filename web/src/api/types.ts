export type WorkspaceMode = "fixture" | "practice-live" | "final-live";
export type DatasetId = "practice" | "final";
export type PersonStatus = "unproven" | "ready" | "accused" | "cleared";
export type SeverityLevel = "low" | "medium" | "high";
export type DocKind = "pdf" | "image" | "html" | "csv";

export interface CoActorSummary {
  personId: string;
  name: string;
  role: string;
  department: string;
  sharedEntries: number;
  sampleEntry: string;
  reasonNotBlamed?: string;
  isFixture?: boolean;
  /** Live engine only: the engine's role-record verdict, null when it has none. */
  verdict?: string | null;
  hypothesisId?: number;
}

export interface Person {
  id: string;
  staffMatched?: boolean;
  name: string;
  employeeId: string;
  role: string;
  department: string;
  site?: string;
  managerId?: string;
  entriesPrepared?: number;
  entriesApproved?: number;
  sampleEntries?: string[];
  coActors?: CoActorSummary[];
  suspicion: number | null;
  severity: SeverityLevel | null;
  status: PersonStatus;
  citedEntries: string[];
  citedDocuments: string[];
  summary?: string;
  clearanceReason?: string;
  isFixture?: boolean;
  /** Live engine only: the lead hypothesis (case) behind this row, and its proof state. */
  hypothesisId?: number | null;
  caseCount?: number;
  caseStatus?: string | null;
  exposure?: number | null;
  proofSlotsFilled?: number | null;
  nextEmptySlot?: string | null;
}

export interface Signal {
  id: string;
  personId: string;
  label: string;
  weight: number;
  entryNumbers: string[];
  documentIds: string[];
  explanation: string;
  isFixture?: boolean;
  /** Live engine only: the evidence row behind the signal. */
  hypothesisId?: number;
  kind?: string;
  slot?: string;
  fillsSlot?: string | null;
  weightDb?: number;
  countedDb?: number;
  capReason?: string | null;
  fieldLabel?: string | null;
  fieldValue?: string | null;
  note?: string | null;
  source?: string;
}

export interface LedgerEntry {
  entryNumber: string;
  lineId: string;
  date: string;
  account: string;
  amount: number;
  currency: string;
  preparerId: string;
  approverId: string;
  memo: string;
}

export interface ExtractedFact {
  id: string;
  label: string;
  value: string;
  ledgerField?: keyof LedgerEntry;
  ledgerValue?: string;
  relation: "match" | "contradiction" | "context";
  confidence?: number;
  /** Live engine only: the evidence row that cites this field. */
  evidenceId?: number;
  hypothesisId?: number;
  evidenceKind?: string;
  slot?: string | null;
  note?: string | null;
  countedDb?: number;
}

export interface LedgerRowSummary {
  entryNumber: string;
  lineId: string;
  date: string;
  source: string;
  documentNumber: string;
  account: string;
  amount: number;
  preparerId: string;
  approverId: string;
  memo: string;
  lineCount: number;
  selfApproved: boolean;
}

export interface LedgerQueryResult {
  dataset: DatasetId;
  sourceFile: string;
  totalCount: number;
  filteredCount: number;
  sources: string[];
  rows: LedgerRowSummary[];
  /** Live engine only: server-side paging. */
  offset?: number;
  limit?: number;
  truncated?: boolean;
}

export interface RequestQueueItem {
  id: string;
  entryNumber: string;
  personId?: string;
  personName?: string;
  rationale: string;
  expectedGain: number;
  status: "queued" | "in_flight" | "received" | "cached";
  isFixture?: boolean;
  idempotencyKey?: string;
  requestedAt?: string;
  /** Live engine only: the planner row. */
  hypothesisId?: number | null;
  slot?: string | null;
  score?: number;
  entryType?: string | null;
  kindsExpected?: string[];
}

export interface Doc {
  id: string;
  entryNumber: string;
  kind: DocKind;
  downloadPath: string;
  sha256: string;
  title?: string;
  htmlPreview?: string;
  csvRows?: string[][];
  facts: ExtractedFact[];
  isFixture?: boolean;
  /** Live engine only. viewPath serves PDFs and images to the browser viewer (no CSP sandbox). */
  viewPath?: string;
  docKind?: string;
  filename?: string;
  contentType?: string | null;
  entries?: string[];
  parsed?: number;
  factsTruncated?: number;
}

export interface RequestPlan {
  id: string;
  personId?: string;
  personName?: string;
  candidateEntryNumbers: string[];
  cachedEntryNumbers: string[];
  rationale: string;
  estimatedUnits: number;
  expectedGain?: number;
  isFixture?: boolean;
}

export interface Accusation {
  id: string;
  personId: string;
  personName: string;
  entryNumbers: string[];
  documentIds: string[];
  reasoning: string;
  status: "draft" | "standing" | "withdrawn";
  practiceResult?: {
    correct: boolean;
    entriesMatched: number;
    entriesCited: number;
  };
  isFixture?: boolean;
  /** Live engine only. */
  hypothesisId?: number;
  httpStatus?: number | null;
  sentAt?: string;
}

export interface Usage {
  meteredUnits: number;
  requestsThisMinute: number;
  maxRequestsPerMinute: number;
  inFlight: number;
  maxInFlight: number;
  retryAfterSeconds?: number;
  naiveBaselineUnits: number;
  /** Live engine only: whether the server may contact Cortea (started with --live). */
  liveApi?: boolean;
  unitsSource?: "request_log" | "cortea";
  localUnits?: number;
  entriesWithDocuments?: number;
  documentsHeld?: number;
}

export interface DescriptiveLedgerFact {
  id: string;
  label: string;
  value: string;
  detail: string;
  citation: string;
  citationKind: "entry" | "file";
  ledgerFilter: string;
  filterLabel: string;
}

export interface MonthlyEntryCount {
  month: string;
  count: number;
  volume?: number;
}

export interface LedgerSummary {
  dataset: DatasetId;
  companyName: string;
  sourceFile: string;
  recordsStaffFile?: string | null;
  preambleLines: number;
  staffPreambleLines?: number;
  entryCount: number;
  lineCount: number;
  dateRange: {
    start: string;
    end: string;
  };
  distinctPreparers: number;
  distinctApprovers: number;
  staffDirectoryCount?: number;
  ledgerOnlyIdCount?: number;
  monthlyEntries: MonthlyEntryCount[];
  descriptiveFacts: DescriptiveLedgerFact[];
  generatedAt: string;
}

export interface ActivityEvent {
  id: string;
  timestamp: string;
  kind:
    | "ledger_loaded"
    | "pbc_requested"
    | "pbc_cached"
    | "accusation_sent"
    | "accusation_withdrawn"
    | "engine_sync";
  actor: string;
  summary: string;
  entryNumbers?: string[];
  documentIds?: string[];
  unitsDelta?: number;
  isFixture?: boolean;
}

export interface CommandCenterSnapshot {
  engineConnected: boolean;
  isFixtureData: boolean;
  ledgerSummary: LedgerSummary;
  usage: Usage;
  people: Person[];
  nextBestRequest: RequestPlan | null;
  activity: ActivityEvent[];
  /** Live engine only. */
  counterpartyLeads?: unknown[];
  hypothesesByStatus?: Record<string, number>;
  planNote?: string;
}

export interface PeopleDirectorySnapshot {
  engineConnected: boolean;
  isFixtureData: boolean;
  sourceLedger: string;
  sourceStaff: string | null;
  people: Person[];
}

export interface PersonDossierSnapshot {
  engineConnected: boolean;
  isFixtureData: boolean;
  person: Person;
  signals: Signal[];
  documents: Doc[];
  whyNotThem: CoActorSummary[];
  standingAccusation: Accusation | null;
  /** Live engine only. */
  cases?: CaseSummary[];
  accusableHypothesisId?: number | null;
  reasoningDraft?: string | null;
  requestPlan?: RequestQueueItem[];
  planNote?: string;
}

export interface CaseSlot {
  slot: string;
  label: string;
  filled: boolean;
  evidenceIds: number[];
}

/** One engine hypothesis (person x act x party) with its proof slots and exposure. */
export interface CaseSummary {
  hypothesisId: number;
  rank: number;
  personId: string;
  personName: string | null;
  isPerson: boolean;
  act: string;
  party: string;
  status: string;
  computedStatus: string;
  storedStatus: string;
  accusable: boolean;
  scoreDb: number;
  probability: number;
  slots: CaseSlot[];
  proofSlotsFilled: number;
  nextEmptySlot: string | null;
  nextEmptySlotLabel: string | null;
  vetoes: {
    evidenceId: number;
    kind: string | null;
    note: string | null;
    entryNumber: string | null;
    documentId: string | null;
  }[];
  citedEntries: string[];
  citedDocuments: string[];
  exposure: { amount: number; entryCount: number; basis: string };
  severity: SeverityLevel;
  roleRecords: {
    personId: string;
    personName: string | null;
    roleOnCase: string;
    verdict: string;
    reason: string | null;
  }[];
}

/** GET /engine/{dataset}/entries/{entryNumber}: one entry and every held document for it. */
export interface EntryEvidenceSnapshot {
  engineConnected: boolean;
  isFixtureData: boolean;
  entry: LedgerRowSummary;
  documents: Doc[];
  held: boolean;
  cached: boolean;
  requested: {
    hypothesisId: number | null;
    reason: string | null;
    expectedSlot: string | null;
    requestedAt: string;
  } | null;
  evidence: {
    id: number;
    hypothesisId: number;
    personId: string | null;
    personName: string | null;
    kind: string;
    slot: string;
    documentId: string | null;
    fieldLabel: string | null;
    fieldValue: string | null;
    note: string | null;
  }[];
  plannedRequest: RequestQueueItem | null;
}

/** GET /engine/{dataset}/request-plan */
export interface RequestPlanSnapshot {
  engineConnected: boolean;
  isFixtureData: boolean;
  items: RequestQueueItem[];
  liveApi?: boolean;
  planNote?: string;
}
