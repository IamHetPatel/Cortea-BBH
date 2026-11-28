import fixtureCommandCenter from "@fixtures/command-center.json";
import fixtureDossiers from "@fixtures/dossiers.json";
import fixtureEvidenceDocs from "@fixtures/evidence-doc.json";
import type {
  Accusation,
  ActivityEvent,
  CommandCenterSnapshot,
  CoActorSummary,
  DatasetId,
  Doc,
  LedgerQueryResult,
  LedgerRowSummary,
  LedgerSummary,
  PeopleDirectorySnapshot,
  Person,
  PersonDossierSnapshot,
  PersonStatus,
  RequestPlan,
  RequestQueueItem,
  SeverityLevel,
  Signal,
  Usage,
  WorkspaceMode,
} from "./types";

export interface LedgerQueryParams {
  filter?: string;
  query?: string;
  source?: string;
}

export interface AuditClueAdapter {
  readonly mode: WorkspaceMode;
  getCommandCenter(
    dataset: DatasetId,
    options?: { includeSampleFixture?: boolean },
  ): Promise<CommandCenterSnapshot>;
  getPeopleDirectory(
    dataset: DatasetId,
    options?: { includeSampleFixture?: boolean },
  ): Promise<PeopleDirectorySnapshot>;
  getPersonDossier(
    dataset: DatasetId,
    personId: string,
    options?: { includeSampleFixture?: boolean },
  ): Promise<PersonDossierSnapshot>;
  queryLedgerEntries(
    dataset: DatasetId,
    params?: LedgerQueryParams,
  ): Promise<LedgerQueryResult>;
  getSampleFixtureDocuments(): Doc[];
  getSampleFixtureQueue(): RequestQueueItem[];
  getUsage(dataset: DatasetId): Promise<Usage>;
  requestPbcBatch(
    dataset: DatasetId,
    entryNumbers: string[],
    idempotencyKey: string,
  ): Promise<{
    requested: string[];
    skippedCached: string[];
    unitsSpent: number;
    dryRun: boolean;
  }>;
  submitAccusation(
    dataset: DatasetId,
    payload: {
      name: string;
      employeeId: string;
      personId: string;
      transactionIds: string[];
      documentIds: string[];
      reasoning: string;
    },
  ): Promise<{ accusation: Accusation; dryRun: boolean }>;
  withdrawAccusation(
    dataset: DatasetId,
    accusationId: string,
  ): Promise<{ withdrawn: boolean; dryRun: boolean }>;
}

interface RawJoinedPeopleFile {
  dataset: DatasetId;
  sourceLedger: string;
  sourceStaff: string | null;
  generatedAt: string;
  people: {
    id: string;
    staffMatched: boolean;
    name: string;
    employeeId: string;
    role: string;
    department: string;
    site: string;
    managerId: string;
    entriesPrepared: number;
    entriesApproved: number;
    sampleEntries: string[];
    coActors: CoActorSummary[];
  }[];
}

interface FixtureDossierOverlay {
  status: PersonStatus;
  suspicion: number;
  severity: SeverityLevel;
  citedEntries: string[];
  citedDocuments: string[];
  summary: string;
  signals: Signal[];
  documents: Doc[];
  whyNotThemNote: string;
}

async function fetchRealPracticeSummary(): Promise<LedgerSummary> {
  const res = await fetch("/data/practice-ledger-summary.json");
  if (!res.ok) {
    throw new Error(
      `Could not load practice ledger summary (HTTP ${res.status}). Run npm run ledger:summary.`,
    );
  }
  return (await res.json()) as LedgerSummary;
}

interface RawLedgerEntriesFile {
  dataset: DatasetId;
  sourceFile: string;
  generatedAt: string;
  rows: {
    e: string;
    l: string;
    d: string;
    s: string;
    n: string;
    a: string;
    amt: number;
    p: string;
    ap: string;
    m: string;
    c: number;
    sa: boolean;
  }[];
}

let cachedPracticeEntries: {
  sourceFile: string;
  sources: string[];
  rows: LedgerRowSummary[];
} | null = null;

async function loadRealPracticeEntries() {
  if (cachedPracticeEntries) return cachedPracticeEntries;
  const res = await fetch("/data/practice-ledger-entries.json");
  if (!res.ok) {
    throw new Error(
      `Could not load practice ledger entries (HTTP ${res.status}). Run npm run ledger:summary.`,
    );
  }
  const raw = (await res.json()) as RawLedgerEntriesFile;
  const sourceSet = new Set<string>();
  const rows: LedgerRowSummary[] = raw.rows.map((r) => {
    if (r.s) sourceSet.add(r.s);
    return {
      entryNumber: r.e,
      lineId: r.l,
      date: r.d,
      source: r.s,
      documentNumber: r.n,
      account: r.a,
      amount: r.amt,
      preparerId: r.p,
      approverId: r.ap,
      memo: r.m,
      lineCount: r.c,
      selfApproved: r.sa,
    };
  });
  cachedPracticeEntries = {
    sourceFile: raw.sourceFile,
    sources: Array.from(sourceSet).sort((a, b) => a.localeCompare(b)),
    rows,
  };
  return cachedPracticeEntries;
}

const SAMPLE_FIXTURE_QUEUE: RequestQueueItem[] = [
  {
    id: "rq-fix-1",
    entryNumber: "FIXTURE-0001",
    personId: "FIX-P-001",
    personName: "Sample Lead A",
    rationale: "Already cached synthetic fixture entry (0 units, excluded from spend).",
    expectedGain: 0.45,
    status: "cached",
    isFixture: true,
  },
  {
    id: "rq-fix-2",
    entryNumber: "FIXTURE-0002",
    personId: "FIX-P-002",
    personName: "Sample Lead B",
    rationale: "Verify payee bank details against supplier master record (1 unit).",
    expectedGain: 0.41,
    status: "queued",
    isFixture: true,
  },
  {
    id: "rq-fix-3",
    entryNumber: "FIXTURE-0003",
    personId: "FIX-P-002",
    personName: "Sample Lead B",
    rationale: "Confirm goods receipt and stores log entry for second invoice (1 unit).",
    expectedGain: 0.34,
    status: "queued",
    isFixture: true,
  },
  {
    id: "rq-fix-4",
    entryNumber: "FIXTURE-0004",
    personId: "FIX-P-003",
    personName: "Sample Colleague C",
    rationale: "Verify approval delegation covering period-end posting (1 unit).",
    expectedGain: 0.19,
    status: "queued",
    isFixture: true,
  },
];

async function fetchRealJoinedPeople(): Promise<RawJoinedPeopleFile> {
  const res = await fetch("/data/practice-people.json");
  if (!res.ok) {
    throw new Error(
      `Could not load joined staff-to-ledger directory (HTTP ${res.status}). Run npm run ledger:summary.`,
    );
  }
  return (await res.json()) as RawJoinedPeopleFile;
}

class FixtureAdapter implements AuditClueAdapter {
  readonly mode: WorkspaceMode = "fixture";

  async getCommandCenter(
    dataset: DatasetId,
    options?: { includeSampleFixture?: boolean },
  ): Promise<CommandCenterSnapshot> {
    const ledgerSummary = await fetchRealPracticeSummary();
    const includeFixture = options?.includeSampleFixture ?? false;

    const baseActivity: ActivityEvent[] = [
      {
        id: "act-ledger-real",
        timestamp: ledgerSummary.generatedAt,
        kind: "ledger_loaded",
        actor: "Local parser",
        summary: `Parsed ${ledgerSummary.lineCount.toLocaleString()} ledger lines (${ledgerSummary.entryCount.toLocaleString()} distinct entries) from ${ledgerSummary.sourceFile} (${ledgerSummary.preambleLines} preamble lines skipped).`,
        unitsDelta: 0,
        isFixture: false,
      },
    ];

    const usage: Usage = {
      meteredUnits: 0,
      requestsThisMinute: 0,
      maxRequestsPerMinute: 60,
      inFlight: 0,
      maxInFlight: 4,
      naiveBaselineUnits: ledgerSummary.entryCount,
    };

    if (!includeFixture) {
      return {
        engineConnected: false,
        isFixtureData: false,
        ledgerSummary: { ...ledgerSummary, dataset },
        usage,
        people: [],
        nextBestRequest: null,
        activity: baseActivity,
      };
    }

    const fixturePeople = (fixtureCommandCenter.people as Person[]).map((p) => ({
      ...p,
      isFixture: true,
    }));
    const fixturePlan: RequestPlan = {
      ...(fixtureCommandCenter.nextBestRequest as RequestPlan),
      isFixture: true,
    };
    const fixtureActivity = (fixtureCommandCenter.activity as ActivityEvent[]).map(
      (event) => ({
        ...event,
        isFixture: true,
      }),
    );

    return {
      engineConnected: false,
      isFixtureData: true,
      ledgerSummary: { ...ledgerSummary, dataset },
      usage,
      people: fixturePeople,
      nextBestRequest: fixturePlan,
      activity: [...fixtureActivity, ...baseActivity],
    };
  }

  async getPeopleDirectory(
    _dataset: DatasetId,
    options?: { includeSampleFixture?: boolean },
  ): Promise<PeopleDirectorySnapshot> {
    const raw = await fetchRealJoinedPeople();
    const includeFixture = options?.includeSampleFixture ?? false;
    const overlays = (fixtureDossiers.overlays ?? {}) as Record<
      string,
      FixtureDossierOverlay
    >;

    const people: Person[] = raw.people.map((row) => {
      const overlay = includeFixture ? overlays[row.id] : undefined;
      return {
        id: row.id,
        staffMatched: row.staffMatched,
        name: row.name,
        employeeId: row.employeeId,
        role: row.role,
        department: row.department,
        site: row.site,
        managerId: row.managerId,
        entriesPrepared: row.entriesPrepared,
        entriesApproved: row.entriesApproved,
        sampleEntries: row.sampleEntries,
        coActors: row.coActors,
        suspicion: overlay ? overlay.suspicion : null,
        severity: overlay ? overlay.severity : null,
        status: overlay ? overlay.status : "unproven",
        citedEntries: overlay ? overlay.citedEntries : row.sampleEntries.slice(0, 3),
        citedDocuments: overlay ? overlay.citedDocuments : [],
        summary: overlay?.summary,
        isFixture: Boolean(overlay),
      };
    });

    return {
      engineConnected: false,
      isFixtureData: includeFixture,
      sourceLedger: raw.sourceLedger,
      sourceStaff: raw.sourceStaff,
      people,
    };
  }

  async getPersonDossier(
    dataset: DatasetId,
    personId: string,
    options?: { includeSampleFixture?: boolean },
  ): Promise<PersonDossierSnapshot> {
    const directory = await this.getPeopleDirectory(dataset, options);
    const person = directory.people.find((p) => p.id === personId);
    if (!person) {
      throw new Error(`Person ${personId} was not found in the joined directory.`);
    }

    const includeFixture = options?.includeSampleFixture ?? false;
    const overlays = (fixtureDossiers.overlays ?? {}) as Record<
      string,
      FixtureDossierOverlay
    >;
    const overlay = includeFixture ? overlays[person.id] : undefined;

    const whyNotThem: CoActorSummary[] = (person.coActors ?? []).map((co) => ({
      ...co,
      reasonNotBlamed: overlay
        ? overlay.whyNotThemNote
        : co.role === "ID only"
          ? "System or unmatched ledger ID; verify role in access_rights/all.csv before drawing conclusions."
          : `Role (${co.role}, ${co.department}) appears on ${co.sharedEntries.toLocaleString()} shared entries; verify routine duties before attributing blame.`,
      isFixture: Boolean(overlay),
    }));

    return {
      engineConnected: false,
      isFixtureData: Boolean(overlay),
      person,
      signals: overlay ? overlay.signals : [],
      documents: overlay ? overlay.documents : [],
      whyNotThem,
      standingAccusation: null,
    };
  }

  async queryLedgerEntries(
    dataset: DatasetId,
    params?: LedgerQueryParams,
  ): Promise<LedgerQueryResult> {
    const loaded = await loadRealPracticeEntries();
    const filter = params?.filter ?? "all";
    const source = params?.source ?? "all";
    const needle = (params?.query ?? "").trim().toLowerCase();

    const filtered = loaded.rows.filter((row) => {
      if (filter === "post-2025" && row.date <= "2025-12-31") return false;
      if (filter === "self-approved" && !row.selfApproved) return false;
      if (filter === "no-approver" && row.approverId !== "") return false;
      if (filter === "general-journal" && row.source !== "General") return false;
      if (source !== "all" && row.source !== source) return false;
      if (needle) {
        const hay = `${row.entryNumber} ${row.lineId} ${row.date} ${row.account} ${row.memo} ${row.preparerId} ${row.approverId} ${row.documentNumber}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });

    return {
      dataset,
      sourceFile: loaded.sourceFile,
      totalCount: loaded.rows.length,
      filteredCount: filtered.length,
      sources: loaded.sources,
      rows: filtered,
    };
  }

  getSampleFixtureDocuments(): Doc[] {
    return (fixtureEvidenceDocs.documents as Doc[]).map((d) => ({
      ...d,
      isFixture: true,
    }));
  }

  getSampleFixtureQueue(): RequestQueueItem[] {
    return SAMPLE_FIXTURE_QUEUE;
  }

  async getUsage(_dataset: DatasetId): Promise<Usage> {
    const ledgerSummary = await fetchRealPracticeSummary();
    return {
      meteredUnits: 0,
      requestsThisMinute: 0,
      maxRequestsPerMinute: 60,
      inFlight: 0,
      maxInFlight: 4,
      naiveBaselineUnits: ledgerSummary.entryCount,
    };
  }

  async requestPbcBatch(
    _dataset: DatasetId,
    entryNumbers: string[],
    _idempotencyKey: string,
  ) {
    const capped = entryNumbers.slice(0, 3);
    return {
      requested: capped,
      skippedCached: [],
      unitsSpent: 0,
      dryRun: true,
    };
  }

  async submitAccusation(
    _dataset: DatasetId,
    payload: {
      name: string;
      employeeId: string;
      personId: string;
      transactionIds: string[];
      documentIds: string[];
      reasoning: string;
    },
  ) {
    const accusation: Accusation = {
      id: `acc-fixture-${Date.now()}`,
      personId: payload.personId,
      personName: payload.name,
      entryNumbers: payload.transactionIds,
      documentIds: payload.documentIds,
      reasoning: payload.reasoning,
      status: "standing",
      isFixture: true,
    };
    return { accusation, dryRun: true };
  }

  async withdrawAccusation(_dataset: DatasetId, _accusationId: string) {
    return { withdrawn: true, dryRun: true };
  }
}

class LiveEngineAdapter implements AuditClueAdapter {
  readonly mode: WorkspaceMode;
  private readonly baseUrl: string;

  constructor(mode: "practice-live" | "final-live") {
    this.mode = mode;
    this.baseUrl = import.meta.env.VITE_ENGINE_BASE_URL ?? "/engine";
  }

  async getCommandCenter(dataset: DatasetId): Promise<CommandCenterSnapshot> {
    const res = await fetch(`${this.baseUrl}/${dataset}/command-center`);
    if (!res.ok) {
      throw new Error(
        `Engine endpoint unavailable at ${this.baseUrl}/${dataset}/command-center (HTTP ${res.status}). Start the Python engine or switch to Fixture mode.`,
      );
    }
    return (await res.json()) as CommandCenterSnapshot;
  }

  async getPeopleDirectory(dataset: DatasetId): Promise<PeopleDirectorySnapshot> {
    const res = await fetch(`${this.baseUrl}/${dataset}/people`);
    if (!res.ok) {
      throw new Error(
        `People endpoint unavailable at ${this.baseUrl}/${dataset}/people (HTTP ${res.status}).`,
      );
    }
    return (await res.json()) as PeopleDirectorySnapshot;
  }

  async getPersonDossier(
    dataset: DatasetId,
    personId: string,
  ): Promise<PersonDossierSnapshot> {
    const res = await fetch(`${this.baseUrl}/${dataset}/people/${encodeURIComponent(personId)}`);
    if (!res.ok) {
      throw new Error(
        `Dossier endpoint unavailable for ${personId} (HTTP ${res.status}).`,
      );
    }
    return (await res.json()) as PersonDossierSnapshot;
  }

  async queryLedgerEntries(
    dataset: DatasetId,
    params?: LedgerQueryParams,
  ): Promise<LedgerQueryResult> {
    const qs = new URLSearchParams();
    if (params?.filter && params.filter !== "all") qs.set("filter", params.filter);
    if (params?.source && params.source !== "all") qs.set("source", params.source);
    if (params?.query) qs.set("q", params.query);
    const res = await fetch(`${this.baseUrl}/${dataset}/ledger?${qs.toString()}`);
    if (!res.ok) {
      throw new Error(
        `Ledger endpoint unavailable at ${this.baseUrl}/${dataset}/ledger (HTTP ${res.status}).`,
      );
    }
    return (await res.json()) as LedgerQueryResult;
  }

  getSampleFixtureDocuments(): Doc[] {
    return (fixtureEvidenceDocs.documents as Doc[]).map((d) => ({
      ...d,
      isFixture: true,
    }));
  }

  getSampleFixtureQueue(): RequestQueueItem[] {
    return SAMPLE_FIXTURE_QUEUE;
  }

  async getUsage(dataset: DatasetId): Promise<Usage> {
    const res = await fetch(`${this.baseUrl}/${dataset}/usage`);
    if (!res.ok) {
      throw new Error(`Usage endpoint unavailable (HTTP ${res.status}).`);
    }
    return (await res.json()) as Usage;
  }

  async requestPbcBatch(
    dataset: DatasetId,
    entryNumbers: string[],
    idempotencyKey: string,
  ) {
    const capped = entryNumbers.slice(0, 3);
    const res = await fetch(`${this.baseUrl}/${dataset}/pbc`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ transaction_ids: capped }),
    });
    if (!res.ok) {
      throw new Error(`PBC request rejected (HTTP ${res.status}).`);
    }
    const data = (await res.json()) as {
      requested: string[];
      skippedCached: string[];
      unitsSpent: number;
    };
    return { ...data, dryRun: false };
  }

  async submitAccusation(
    dataset: DatasetId,
    payload: {
      name: string;
      employeeId: string;
      personId: string;
      transactionIds: string[];
      documentIds: string[];
      reasoning: string;
    },
  ) {
    const res = await fetch(`${this.baseUrl}/${dataset}/accuse`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: payload.name,
        employee_id: payload.employeeId || payload.personId,
        transaction_ids: payload.transactionIds,
        document_ids: payload.documentIds,
        reasoning: payload.reasoning,
      }),
    });
    if (!res.ok) {
      throw new Error(`Accusation rejected (HTTP ${res.status}).`);
    }
    const accusation = (await res.json()) as Accusation;
    return { accusation, dryRun: false };
  }

  async withdrawAccusation(dataset: DatasetId, accusationId: string) {
    const res = await fetch(
      `${this.baseUrl}/${dataset}/accuse/${encodeURIComponent(accusationId)}`,
      { method: "DELETE" },
    );
    if (!res.ok) {
      throw new Error(`Withdraw rejected (HTTP ${res.status}).`);
    }
    return { withdrawn: true, dryRun: false };
  }
}

const fixtureAdapter = new FixtureAdapter();
const practiceLiveAdapter = new LiveEngineAdapter("practice-live");
const finalLiveAdapter = new LiveEngineAdapter("final-live");

export function getAdapter(mode: WorkspaceMode): AuditClueAdapter {
  if (mode === "practice-live") return practiceLiveAdapter;
  if (mode === "final-live") return finalLiveAdapter;
  return fixtureAdapter;
}
