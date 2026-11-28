import { z } from "zod";
import type {
  Accusation,
  CoActorSummary,
  CommandCenterSnapshot,
  DatasetId,
  Doc,
  LedgerQueryResult,
  LedgerRowSummary,
  PeopleDirectorySnapshot,
  Person,
  PersonDossierSnapshot,
  PersonStatus,
  RequestPlan,
  SeverityLevel,
  Signal,
  Usage,
} from "./types";

const PersonRefSchema = z.object({
  id: z.string(),
  name: z.string().nullable(),
  title: z.string().nullable(),
});

const SlotsSchema = z.object({
  S1: z.boolean(),
  S2: z.boolean(),
  S3: z.boolean(),
  S4: z.boolean(),
  S5: z.boolean(),
});

export const EngineSummarySchema = z.object({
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

export const EngineMonthlyVolumeSchema = z.object({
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
  descriptive_facts: z.array(
    z.object({
      id: z.string(),
      label: z.string(),
      value: z.string(),
      citation: z.string(),
      ledgerFilter: z.string(),
    }),
  ),
});

export const EngineHypothesisSummarySchema = z.object({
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

export const EngineHypothesesListSchema = z.object({
  total: z.number(),
  matched: z.number(),
  hypotheses: z.array(EngineHypothesisSummarySchema),
});

export const EngineHypothesisDetailSchema = EngineHypothesisSummarySchema.extend({
  prior_db: z.number(),
  evidence: z.array(
    z.object({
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
    }),
  ),
  role_records: z.array(
    z.object({
      person: PersonRefSchema.nullable(),
      role_on_case: z.string(),
      verdict: z.string(),
      reason: z.string().nullable(),
    }),
  ),
});

export const EnginePersonsListSchema = z.object({
  dataset: z.string(),
  total: z.number(),
  persons: z.array(
    z.object({
      person_id: z.string(),
      employee_no: z.string().nullable(),
      name: z.string(),
      title: z.string().nullable(),
      department: z.string().nullable(),
      site: z.string().nullable(),
      manager_id: z.string().nullable(),
      role: z.string().nullable(),
      entries_prepared: z.number(),
      entries_approved: z.number(),
      top_hypothesis: EngineHypothesisSummarySchema.nullable(),
    }),
  ),
});

export const EnginePersonDetailSchema = z.object({
  person: z.object({
    person_id: z.string(),
    employee_no: z.string().nullable(),
    name: z.string(),
    title: z.string().nullable(),
    department: z.string().nullable(),
    site: z.string().nullable(),
    manager_id: z.string().nullable(),
    role: z.string().nullable(),
  }),
  hypotheses: z.array(EngineHypothesisSummarySchema),
  entries: z.object({
    prepared: z.array(z.object({ memo_kind: z.string().nullable(), entries: z.number(), amount: z.number().nullable() })),
    approved: z.array(z.object({ memo_kind: z.string().nullable(), entries: z.number(), amount: z.number().nullable() })),
    about: z.array(z.object({ memo_kind: z.string().nullable(), entries: z.number(), amount: z.number().nullable() })),
  }),
});

export const EngineEntriesPageSchema = z.object({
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

export const EngineDocumentSchema = z.object({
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

export const EnginePlanSchema = z.object({
  n: z.number(),
  plan: z.array(z.record(z.string(), z.unknown())),
});

export const EnginePbcResponseSchema = z.object({
  dataset: z.string(),
  requested: z.array(z.string()),
  skipped_cached: z.array(z.string()),
  units_spent: z.number(),
});

function mapStatus(status: string): PersonStatus {
  if (status === "accusable") return "ready";
  if (status === "accused") return "accused";
  if (status === "vetoed" || status === "dropped") return "cleared";
  return "unproven";
}

function mapSeverity(prob: number, status: string): SeverityLevel {
  if (status === "accusable" || prob >= 0.4) return "high";
  if (prob >= 0.1) return "medium";
  return "low";
}

export function mapCommandCenter(
  dataset: DatasetId,
  rawSummary: unknown,
  rawVolume: unknown,
  rawHyps: unknown,
  rawPlan?: unknown,
): CommandCenterSnapshot {
  const s = EngineSummarySchema.parse(rawSummary);
  const v = EngineMonthlyVolumeSchema.parse(rawVolume);
  const h = EngineHypothesesListSchema.parse(rawHyps);

  const usage: Usage = {
    meteredUnits: s.units_spent,
    requestsThisMinute: 0,
    maxRequestsPerMinute: 60,
    inFlight: 0,
    maxInFlight: 4,
    naiveBaselineUnits: s.entries,
  };

  const people: Person[] = h.hypotheses
    .filter((hyp) => hyp.person && !hyp.person.id.startsWith("party:"))
    .map((hyp) => ({
      id: hyp.person!.id,
      staffMatched: Boolean(hyp.person?.name),
      name: hyp.person?.name || "ID only",
      employeeId: hyp.person!.id,
      role: hyp.person?.title || "Staff member",
      department: hyp.act,
      suspicion: hyp.probability,
      severity: mapSeverity(hyp.probability, hyp.status),
      status: mapStatus(hyp.status),
      citedEntries: [],
      citedDocuments: [],
      summary: `${hyp.act}${hyp.party ? ` / ${hyp.party}` : ""} (${hyp.score_db} dB, next: ${hyp.next_empty_slot ?? "ready"})`,
      isFixture: false,
    }));

  let nextBestRequest: RequestPlan | null = null;
  if (rawPlan) {
    const parsedPlan = EnginePlanSchema.safeParse(rawPlan);
    if (parsedPlan.success && parsedPlan.data.plan.length > 0) {
      const top3 = parsedPlan.data.plan.slice(0, 3);
      const ids = top3
        .map((item) => String(item.entry_number ?? item.entry ?? ""))
        .filter(Boolean);
      if (ids.length > 0) {
        nextBestRequest = {
          id: `plan-${ids[0]}`,
          candidateEntryNumbers: ids,
          cachedEntryNumbers: [],
          estimatedUnits: ids.length,
          expectedGain: 0.3,
          rationale: String(top3[0].reason ?? "Top planned request from engine.planner"),
          isFixture: false,
        };
      }
    }
  }

  return {
    engineConnected: true,
    isFixtureData: false,
    ledgerSummary: {
      dataset,
      companyName: dataset === "final" ? "Final Dataset" : "Anron Manufacturing (2025)",
      sourceFile: `data/${dataset}/engine.sqlite`,
      generatedAt: new Date().toISOString(),
      lineCount: v.line_count,
      entryCount: v.entry_count,
      preambleLines: 0,
      dateRange: { start: v.date_range.min ?? "", end: v.date_range.max ?? "" },
      distinctPreparers: v.preparer_count,
      distinctApprovers: v.approver_count,
      staffDirectoryCount: s.persons,
      monthlyEntries: v.monthly.map((m) => ({
        month: m.month,
        count: m.count,
        volume: m.volume ?? 0,
      })),
      descriptiveFacts: v.descriptive_facts.map((f) => ({
        ...f,
        detail: "Computed directly from engine SQLite ledger.",
        citationKind: "entry" as const,
        filterLabel: "Inspect in ledger",
      })),
    },
    usage,
    people,
    nextBestRequest,
    activity: [],
  };
}

export function mapPeopleDirectory(rawPersons: unknown): PeopleDirectorySnapshot {
  const data = EnginePersonsListSchema.parse(rawPersons);
  const people: Person[] = data.persons.map((row) => {
    const hyp = row.top_hypothesis;
    return {
      id: row.person_id,
      staffMatched: true,
      name: row.name,
      employeeId: row.employee_no || row.person_id,
      role: row.title || "Staff",
      department: row.department || "Unassigned",
      site: row.site ?? undefined,
      managerId: row.manager_id ?? undefined,
      entriesPrepared: row.entries_prepared,
      entriesApproved: row.entries_approved,
      suspicion: hyp ? hyp.probability : null,
      severity: hyp ? mapSeverity(hyp.probability, hyp.status) : null,
      status: hyp ? mapStatus(hyp.status) : "unproven",
      citedEntries: [],
      citedDocuments: [],
      summary: hyp
        ? `${hyp.act}${hyp.party ? ` / ${hyp.party}` : ""} (${hyp.score_db} dB)`
        : undefined,
      isFixture: false,
    };
  });
  return {
    engineConnected: true,
    isFixtureData: false,
    sourceLedger: `data/${data.dataset}/engine.sqlite`,
    sourceStaff: `data/${data.dataset}/records/company/staff-directory.csv`,
    people,
  };
}

export function mapPersonDossier(
  rawPerson: unknown,
  rawHypothesisDetail: unknown | null,
  rawDocs: unknown[],
): PersonDossierSnapshot {
  const p = EnginePersonDetailSchema.parse(rawPerson);
  const hypDetail = rawHypothesisDetail
    ? EngineHypothesisDetailSchema.parse(rawHypothesisDetail)
    : null;

  const signals: Signal[] = (hypDetail?.evidence ?? []).map((evRow) => {
    const hasCitation = Boolean(evRow.entry_number || evRow.document_id);
    return {
      id: `ev-${evRow.id}`,
      personId: p.person.person_id,
      label: hasCitation ? evRow.kind.replace(/_/g, " ") : `${evRow.kind.replace(/_/g, " ")} (No citation)`,
      weight: evRow.counted_db,
      entryNumbers: evRow.entry_number ? [evRow.entry_number] : [],
      documentIds: evRow.document_id ? [evRow.document_id] : [],
      explanation:
        evRow.note ||
        (evRow.field_label && evRow.field_value
          ? `${evRow.field_label}: ${evRow.field_value}`
          : hasCitation
            ? `Slot ${evRow.fills_slot ?? evRow.slot} (${evRow.counted_db} dB)`
            : "No citation attached — cannot be accused until supported by ledger entry and document."),
      isFixture: false,
    };
  });

  const citedEntries = Array.from(
    new Set(signals.flatMap((s) => s.entryNumbers).filter(Boolean)),
  );
  const citedDocuments = Array.from(
    new Set(signals.flatMap((s) => s.documentIds).filter(Boolean)),
  );

  const documents: Doc[] = rawDocs.map((rd) => {
    const d = EngineDocumentSchema.parse(rd);
    const kind = d.document.content_type?.includes("pdf")
      ? "pdf"
      : d.document.content_type?.includes("image")
        ? "image"
        : d.document.content_type?.includes("csv")
          ? "csv"
          : "html";
    return {
      id: d.document.document_id,
      entryNumber: d.entries[0] ?? "",
      kind,
      downloadPath: d.document.raw_url,
      sha256: d.document.content_sha ?? "pending",
      title: d.document.filename,
      facts: d.fields.slice(0, 12).map((f) => ({
        id: `f-${f.id}`,
        label: f.label,
        value: f.value ?? "",
        ledgerField: undefined,
        relation: "context" as const,
      })),
      isFixture: false,
    };
  });

  const whyNotThem: CoActorSummary[] = (hypDetail?.role_records ?? []).map((rr) => ({
    personId: rr.person?.id ?? "unknown",
    name: rr.person?.name ?? "ID only",
    role: rr.person?.title ?? rr.role_on_case,
    department: rr.verdict.replace(/_/g, " "),
    sharedEntries: 0,
    sampleEntry: citedEntries[0] ?? "",
    reasonNotBlamed: rr.reason ?? `${rr.role_on_case}: ${rr.verdict.replace(/_/g, " ")}`,
    isFixture: false,
  }));

  const prepTotal = p.entries.prepared.reduce((sum, r) => sum + r.entries, 0);
  const apprTotal = p.entries.approved.reduce((sum, r) => sum + r.entries, 0);
  const top = hypDetail ?? p.hypotheses[0] ?? null;

  const person: Person = {
    id: p.person.person_id,
    staffMatched: true,
    name: p.person.name,
    employeeId: p.person.employee_no || p.person.person_id,
    role: p.person.title || "Staff",
    department: p.person.department || "Unassigned",
    site: p.person.site ?? undefined,
    managerId: p.person.manager_id ?? undefined,
    entriesPrepared: prepTotal,
    entriesApproved: apprTotal,
    suspicion: top ? top.probability : null,
    severity: top ? mapSeverity(top.probability, top.status) : null,
    status: top ? mapStatus(top.status) : "unproven",
    citedEntries,
    citedDocuments,
    summary: top ? `${top.act}${top.party ? ` / ${top.party}` : ""} (${top.score_db} dB)` : undefined,
    isFixture: false,
  };

  return {
    engineConnected: true,
    isFixtureData: false,
    person,
    signals,
    documents,
    whyNotThem,
    standingAccusation: null,
  };
}

export function mapEntriesPage(dataset: DatasetId, rawPage: unknown): LedgerQueryResult {
  const data = EngineEntriesPageSchema.parse(rawPage);
  const rows: LedgerRowSummary[] = data.rows.map((r) => ({
    entryNumber: r.entry_number,
    lineId: r.line_id ?? "",
    date: r.posting_date,
    source: r.source,
    documentNumber: r.document_number ?? "",
    account: r.account ?? "",
    amount: r.amount,
    preparerId: r.preparer_id ?? "",
    approverId: r.approver_id ?? "",
    memo: r.memo ?? "",
    lineCount: r.line_count,
    selfApproved: Boolean(r.preparer_id && r.preparer_id === r.approver_id),
  }));
  return {
    dataset,
    sourceFile: `data/${data.dataset}/engine.sqlite`,
    totalCount: data.total,
    filteredCount: data.filtered,
    sources: data.sources,
    rows,
  };
}

export function mapAccusationResponse(
  payload: {
    name: string;
    personId: string;
    transactionIds: string[];
    documentIds: string[];
    reasoning: string;
  },
  rawResp: unknown,
): Accusation {
  const parsed = z.object({ result: z.record(z.string(), z.unknown()) }).parse(rawResp);
  const r = parsed.result;
  return {
    id: String(r.accusation_id ?? r.id ?? `acc-live-${Date.now()}`),
    personId: payload.personId,
    personName: payload.name,
    entryNumbers: payload.transactionIds,
    documentIds: payload.documentIds,
    reasoning: payload.reasoning,
    status: "standing",
    practiceResult:
      typeof r.correct === "boolean"
        ? {
            correct: r.correct,
            entriesMatched: Number(r.entries_matched ?? 0),
            entriesCited: Number(r.entries_cited ?? payload.transactionIds.length),
          }
        : undefined,
    isFixture: false,
  };
}
