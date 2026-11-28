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
}

export interface Usage {
  meteredUnits: number;
  requestsThisMinute: number;
  maxRequestsPerMinute: number;
  inFlight: number;
  maxInFlight: number;
  retryAfterSeconds?: number;
  naiveBaselineUnits: number;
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
}
