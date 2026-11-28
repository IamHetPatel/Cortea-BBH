import fixtureCommandCenter from "@fixtures/command-center.json";
import fixtureDossiers from "@fixtures/dossiers.json";
import fixtureEvidenceDocs from "@fixtures/evidence-doc.json";
import {
  EngineHypothesisDetailSchema,
  EnginePbcResponseSchema,
  EngineSummarySchema,
  mapAccusationResponse,
  mapCommandCenter,
  mapEntriesPage,
  mapPeopleDirectory,
  mapPersonDossier,
} from "./mappers";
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
  getPlannedRequests(dataset: DatasetId, limit?: number): Promise<RequestQueueItem[]>;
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

  async getPlannedRequests(_dataset: DatasetId, _limit?: number): Promise<RequestQueueItem[]> {
    return [];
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
    this.baseUrl = import.meta.env.VITE_ENGINE_API_URL ?? "/api";
  }

  private async getJson(path: string): Promise<unknown> {
    const res = await fetch(`${this.baseUrl}${path}`);
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const err = (await res.json()) as { error?: string };
        if (err.error) detail = err.error;
      } catch {
        // keep HTTP status
      }
      throw new Error(
        `Engine API error on ${path}: ${detail}. Ensure \`python3 -m engine.api practice --port 8800\` is running or switch to Fixture mode.`,
      );
    }
    return res.json();
  }

  async getCommandCenter(dataset: DatasetId): Promise<CommandCenterSnapshot> {
    const [rawSummary, rawVolume, rawHyps] = await Promise.all([
      this.getJson("/summary"),
      this.getJson("/monthly-volume"),
      this.getJson("/hypotheses?limit=50"),
    ]);
    let rawPlan: unknown = undefined;
    try {
      rawPlan = await this.getJson("/plan?n=5");
    } catch {
      rawPlan = undefined;
    }
    return mapCommandCenter(dataset, rawSummary, rawVolume, rawHyps, rawPlan);
  }

  async getPeopleDirectory(_dataset: DatasetId): Promise<PeopleDirectorySnapshot> {
    const rawPersons = await this.getJson("/persons?limit=500");
    return mapPeopleDirectory(rawPersons);
  }

  async getPersonDossier(
    _dataset: DatasetId,
    personId: string,
  ): Promise<PersonDossierSnapshot> {
    const rawPerson = await this.getJson(`/persons/${encodeURIComponent(personId)}`);
    const hyps = (rawPerson as { hypotheses?: { id: number }[] }).hypotheses ?? [];
    let rawHypDetail: unknown | null = null;
    const rawDocs: unknown[] = [];

    if (hyps.length > 0) {
      rawHypDetail = await this.getJson(`/hypotheses/${hyps[0].id}`);
      const parsedHyp = EngineHypothesisDetailSchema.safeParse(rawHypDetail);
      if (parsedHyp.success) {
        const docIds = Array.from(
          new Set(
            parsedHyp.data.evidence
              .map((e) => e.document_id)
              .filter((id): id is string => Boolean(id)),
          ),
        ).slice(0, 8);
        for (const docId of docIds) {
          try {
            rawDocs.push(await this.getJson(`/documents/${encodeURIComponent(docId)}`));
          } catch {
            // skip missing doc file gracefully
          }
        }
      }
    }
    return mapPersonDossier(rawPerson, rawHypDetail, rawDocs);
  }

  async queryLedgerEntries(
    dataset: DatasetId,
    params?: LedgerQueryParams,
  ): Promise<LedgerQueryResult> {
    const qs = new URLSearchParams();
    qs.set("limit", "150");
    if (params?.filter && params.filter !== "all") qs.set("filter", params.filter);
    if (params?.source && params.source !== "all") qs.set("source", params.source);
    if (params?.query) qs.set("q", params.query);
    const rawPage = await this.getJson(`/entries?${qs.toString()}`);
    return mapEntriesPage(dataset, rawPage);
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

  async getPlannedRequests(_dataset: DatasetId, limit = 15): Promise<RequestQueueItem[]> {
    try {
      const raw = (await this.getJson(`/plan?n=${limit}`)) as {
        plan?: {
          entry_number?: string;
          person?: string;
          party?: string;
          slot?: string;
          score?: number;
          reason?: string;
        }[];
      };
      return (raw.plan ?? [])
        .filter((item) => Boolean(item.entry_number))
        .map((item) => ({
          id: `plan-${item.entry_number}`,
          entryNumber: item.entry_number!,
          personId: item.person || undefined,
          rationale: item.reason || `Target slot ${item.slot ?? "S1"}`,
          expectedGain: Math.max(0.05, Math.min(1, Number(item.score ?? 0.25))),
          status: "queued" as const,
          isFixture: false,
        }));
    } catch {
      return [];
    }
  }

  async getUsage(_dataset: DatasetId): Promise<Usage> {
    const raw = await this.getJson("/summary");
    const s = EngineSummarySchema.parse(raw);
    return {
      meteredUnits: s.units_spent,
      requestsThisMinute: 0,
      maxRequestsPerMinute: 60,
      inFlight: 0,
      maxInFlight: 4,
      naiveBaselineUnits: s.entries,
    };
  }

  async requestPbcBatch(
    _dataset: DatasetId,
    entryNumbers: string[],
    idempotencyKey: string,
  ) {
    const capped = entryNumbers.slice(0, 3);
    const res = await fetch(`${this.baseUrl}/pbc`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ transaction_ids: capped }),
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const err = (await res.json()) as { error?: string };
        if (err.error) detail = err.error;
      } catch {
        // keep status
      }
      throw new Error(`PBC request rejected: ${detail}`);
    }
    const parsed = EnginePbcResponseSchema.parse(await res.json());
    return {
      requested: parsed.requested,
      skippedCached: parsed.skipped_cached,
      unitsSpent: parsed.units_spent,
      dryRun: false,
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
    const res = await fetch(`${this.baseUrl}/accuse`, {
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
      let detail = `HTTP ${res.status}`;
      try {
        const err = (await res.json()) as { error?: string };
        if (err.error) detail = err.error;
      } catch {
        // keep status
      }
      throw new Error(`Accusation rejected: ${detail}`);
    }
    const accusation = mapAccusationResponse(payload, await res.json());
    return { accusation, dryRun: false };
  }

  async withdrawAccusation(_dataset: DatasetId, accusationId: string) {
    const res = await fetch(
      `${this.baseUrl}/accuse/${encodeURIComponent(accusationId)}`,
      { method: "DELETE" },
    );
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const err = (await res.json()) as { error?: string };
        if (err.error) detail = err.error;
      } catch {
        // keep status
      }
      throw new Error(`Withdraw rejected: ${detail}`);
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
