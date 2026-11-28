# UI Contract: Audit Clue Frontend (`web/`)

This document defines the TypeScript interfaces, adapter boundary, and JSON shapes expected by `web/src/api/`. The frontend never calls LLMs and never hits the Cortea API directly without explicit user opt-in (`Practice-live` or `Final-live`).

## 1. Core Domain Types (`web/src/api/types.ts`)

### `WorkspaceMode` & `DatasetId`
```ts
export type WorkspaceMode = "fixture" | "practice-live" | "final-live";
export type DatasetId = "practice" | "final";
```

### `Person`
```ts
export type PersonStatus = "unproven" | "ready" | "accused" | "cleared";
export type SeverityLevel = "low" | "medium" | "high";

export interface Person {
  id: string;                 // Ledger person ID, e.g. "p-00159"
  name: string;               // Full name as in company records
  employeeId: string;         // Employee number, e.g. "EMP-0159"
  role: string;               // Job title from staff directory
  department: string;         // Department name
  suspicion: number;          // Posterior probability in [0, 1]
  severity: SeverityLevel;    // Encoded without colour (3-segment bar + word)
  status: PersonStatus;       // "unproven" | "ready" | "accused" | "cleared"
  citedEntries: string[];     // Entry numbers ("GJ-2025-#######") backing this row
  citedDocuments: string[];   // Held document_ids backing this row
  summary?: string;           // One-line plain-text summary (with citations)
  clearanceReason?: string;   // Required when status === "cleared"
  isFixture?: boolean;        // True for recorded fixture records
}
```

### `Signal`
```ts
export interface Signal {
  id: string;
  personId: string;
  label: string;              // Concise signal name (sentence case)
  weight: number;             // Likelihood ratio or score contribution
  entryNumbers: string[];     // Ledger Entry numbers ("GJ-2025-#######")
  documentIds: string[];      // Held document_ids (empty if free-data lead only)
  explanation: string;        // Plain-text rationale citing entry/doc IDs
  isFixture?: boolean;
}
```

### `LedgerEntry`
```ts
export interface LedgerEntry {
  entryNumber: string;        // API transaction_id ("GJ-2025-#######")
  lineId: string;             // Ledger Line ID ("JEL-########", never sent to API)
  date: string;               // ISO or MM/DD/YYYY posting date
  account: string;            // Account code + name
  amount: number;             // Signed or debit/credit amount
  currency: string;           // e.g. "USD" or "EUR"
  preparerId: string;         // "p-#####" or "SYSTEM"
  approverId: string;         // "p-#####" or ""
  memo: string;               // Raw memo text (contains counterparty & ref)
}
```

### `Doc`
```ts
export type DocKind = "pdf" | "image" | "html" | "csv";

export interface ExtractedFact {
  id: string;
  label: string;
  value: string;
  ledgerField?: keyof LedgerEntry;
  ledgerValue?: string;
  relation: "match" | "contradiction" | "context";
  confidence?: number;        // 0..1
}

export interface Doc {
  id: string;                 // document_id from POST /api/{dataset}/pbc
  entryNumber: string;        // Linked ledger Entry number
  kind: DocKind;
  downloadPath: string;       // e.g. "/api/practice/documents/{id}"
  sha256: string;             // X-Content-SHA256 digest
  facts: ExtractedFact[];
  isFixture?: boolean;
}
```

### `RequestPlan`
```ts
export interface RequestPlan {
  id: string;
  personId?: string;
  personName?: string;
  candidateEntryNumbers: string[]; // Capped at 3 per team rule
  cachedEntryNumbers: string[];    // Subset already cached (0 units)
  rationale: string;               // Plain-text expected information gain
  estimatedUnits: number;          // candidateEntryNumbers.length - cachedEntryNumbers.length
  expectedGain?: number;           // Optional scalar for sorting
  isFixture?: boolean;
}
```

### `Accusation`
```ts
export interface Accusation {
  id: string;
  personId: string;
  personName: string;
  entryNumbers: string[];     // 1..100 Entry numbers
  documentIds: string[];      // 1..20 held document_ids
  reasoning: string;          // 50..4000 chars plain text
  status: "draft" | "standing" | "withdrawn";
  practiceResult?: {
    correct: boolean;
    entriesMatched: number;
    entriesCited: number;
  };
  isFixture?: boolean;
}
```

### `Usage`
```ts
export interface Usage {
  meteredUnits: number;       // 0 in Fixture mode; live GET /api/{dataset}/usage in live modes
  requestsThisMinute: number; // Rate-limit window (max 60/min)
  maxRequestsPerMinute: number; // 60
  inFlight: number;           // Concurrent requests (max 4)
  maxInFlight: number;        // 4
  retryAfterSeconds?: number; // Populated on HTTP 429
  naiveBaselineUnits: number; // entryCount * 1 unit (labelled "entry count × 1 unit")
}
```

### `DescriptiveLedgerFact` (descriptive only, never findings)
```ts
export interface DescriptiveLedgerFact {
  id: string;
  label: string;
  value: string;
  detail: string;
  citation: string;           // Real Entry number or source file path
  citationKind: "entry" | "file";
  ledgerFilter: string;       // Query param passed to /evidence?filter=...
  filterLabel: string;
}
```

### `LedgerSummary` (derived from free ledger CSV download)
```ts
export interface LedgerSummary {
  dataset: DatasetId;
  companyName: string;        // e.g. "Anron Manufacturing, Inc."
  sourceFile: string;         // e.g. "data/practice_ledger.csv.gz"
  recordsStaffFile?: string | null; // e.g. "data/practice_records/company/staff-directory.csv"
  preambleLines: number;      // Number of preamble lines skipped before header
  staffPreambleLines?: number;
  entryCount: number;         // Distinct Entry numbers
  lineCount: number;          // Total ledger lines
  dateRange: {
    start: string;            // Earliest Posting date
    end: string;              // Latest Posting date
  };
  distinctPreparers: number;  // Distinct non-empty Preparer IDs (incl. SYSTEM)
  distinctApprovers: number;  // Distinct non-empty Approver IDs
  staffDirectoryCount?: number;
  ledgerOnlyIdCount?: number;
  descriptiveFacts: DescriptiveLedgerFact[];
  generatedAt: string;        // ISO timestamp of derivation
}
```

### Staff-to-Ledger Join (`web/public/data/practice-people.json`)

Generated by `web/scripts/parse-practice-ledger.mjs` from the free downloads in `data/` (gitignored):
1. Reads `data/practice_records/index.csv` to locate `company/staff-directory.csv`.
2. Parses `company/staff-directory.csv` by skipping the preamble up to the first blank line (4 lines in the practice export) and reading the header `Person ID,Employee no,Name,Title,Department,Site,Manager`.
3. Streams `data/practice_ledger.csv.gz` (skipping any preamble before `Entry number`), counting distinct `Entry number` values per `Preparer ID` (falling back to `Preparer`, e.g. `SYSTEM`, when `Preparer ID` is blank) and per `Approver ID`, and recording up to 5 real sample Entry numbers and up to 6 neighbouring co-actors (other IDs appearing on the same Entry numbers).
4. Performs a full outer join on `Person ID`:
   - Matched rows (`staffMatched: true`) carry real `name`, `employeeId`, `role` (`Title`), `department`, `site`, and `managerId`.
   - Unmatched ledger IDs (`staffMatched: false`, such as `SYSTEM`) display `"ID only"` for name, role, and department — never guessed.
   - Without engine or fixture output connected, all people default to `status: "unproven"` with `suspicion: null` and `severity: null`.

### `ActivityEvent`
```ts
export interface ActivityEvent {
  id: string;
  timestamp: string;          // ISO timestamp
  kind: "ledger_loaded" | "pbc_requested" | "pbc_cached" | "accusation_sent" | "accusation_withdrawn" | "engine_sync";
  actor: string;              // Human or "System"
  summary: string;
  entryNumbers?: string[];
  documentIds?: string[];
  unitsDelta?: number;
  isFixture?: boolean;
}
```

### `CommandCenterSnapshot`
```ts
export interface CommandCenterSnapshot {
  engineConnected: boolean;
  isFixtureData: boolean;
  ledgerSummary: LedgerSummary;
  usage: Usage;
  people: Person[];
  nextBestRequest: RequestPlan | null;
  activity: ActivityEvent[];
}
```

## 2. Adapter Interface (`web/src/api/client.ts`)

Both `fixture` (default) and `live` (explicit opt-in) adapters implement:

```ts
export interface AuditClueAdapter {
  readonly mode: WorkspaceMode;
  getCommandCenter(dataset: DatasetId, options?: { includeSampleFixture?: boolean }): Promise<CommandCenterSnapshot>;
  getUsage(dataset: DatasetId): Promise<Usage>;
  requestPbcBatch(dataset: DatasetId, entryNumbers: string[], idempotencyKey: string): Promise<{
    requested: string[];
    skippedCached: string[];
    unitsSpent: number;
    dryRun: boolean;
  }>;
}
```

## 3. Live Engine HTTP Endpoints (expected when `live` adapter is enabled)

The Vite dev proxy (or `VITE_ENGINE_BASE_URL`) forwards `/engine/*` to the Python backend (`engine/`):

| Method | Path | Response |
| --- | --- | --- |
| `GET` | `/engine/{dataset}/command-center` | `CommandCenterSnapshot` |
| `GET` | `/engine/{dataset}/people` | `PeopleDirectorySnapshot` |
| `GET` | `/engine/{dataset}/people/{personId}` | `PersonDossierSnapshot` |
| `GET` | `/engine/{dataset}/ledger?filter=&source=&q=` | `LedgerQueryResult` (server-side paging/filtering for 1M-line Final ledger) |
| `GET` | `/engine/{dataset}/usage` | `Usage` |
| `POST` | `/engine/{dataset}/pbc` | Body `{ transaction_ids: string[] }` (max 3), header `Idempotency-Key` |
| `POST` | `/engine/{dataset}/accuse` | Body matches Cortea `POST /api/{dataset}/accuse` |
| `DELETE` | `/engine/final/accuse/{id}` | Withdraws a standing Final accusation |

## 4. Safety & Provenance Invariants

1. **Zero invented numbers**: `LedgerSummary` figures are derived directly from `data/practice_ledger.csv.gz` (skipping any preamble before the header row).
2. **Explicit fixture labelling**: Every entity loaded from `fixtures/` sets `isFixture: true` and renders a visible `Sample fixture` badge in the UI.
3. **Zero live calls in Fixture mode**: The `fixture` adapter never performs network requests to Cortea or the live engine.
4. **Citation requirement**: Every suspect, signal, request plan, and activity item must reference at least one ledger Entry number (`GJ-2025-#######`), document ID, or source file path.
