import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  FlaskConical,
  RefreshCw,
  Search,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, Person } from "@/api/types";
import { AccusationModal } from "@/components/AccusationModal";
import { DockedDossierSidebar } from "@/components/DockedDossierSidebar";
import { EvidenceModal } from "@/components/EvidenceModal";
import { FixtureTag } from "@/components/FixtureTag";
import { MonthlyLineChart } from "@/components/MonthlyLineChart";
import { SeverityMeter } from "@/components/SeverityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

export function CommandCenterPage() {
  const {
    mode,
    includeSampleFixture,
    setIncludeSampleFixture,
    sessionAccusations,
    setMode,
  } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [selectedPersonId, setSelectedPersonId] = useState<string | null>("p-00262");
  const [search, setSearch] = useState("");
  const [showDescriptive, setShowDescriptive] = useState(false);

  // Evidence modal state
  const [evidenceEntryId, setEvidenceEntryId] = useState<string | null>(null);
  const [evidenceShowFixture, setEvidenceShowFixture] = useState(false);

  // Accusation 4-step modal state
  const [accuseState, setAccuseState] = useState<{
    open: boolean;
    person: Person | null;
    entries: string[];
    docs: Doc[];
  }>({ open: false, person: null, entries: [], docs: [] });

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["command-center", mode, dataset, includeSampleFixture],
    queryFn: () => adapter.getCommandCenter(dataset, { includeSampleFixture }),
  });

  const { data: peopleDir } = useQuery({
    queryKey: ["people-directory", mode, dataset, includeSampleFixture],
    queryFn: () => adapter.getPeopleDirectory(dataset, { includeSampleFixture }),
  });

  const { data: evidenceLookup } = useQuery({
    queryKey: ["ledger-modal-lookup", mode, dataset, evidenceEntryId],
    queryFn: () =>
      adapter.queryLedgerEntries(dataset, { query: evidenceEntryId ?? "" }),
    enabled: Boolean(evidenceEntryId),
  });

  const evidenceEntry = useMemo(() => {
    if (!evidenceEntryId) return null;
    if (evidenceEntryId.startsWith("FIXTURE-")) {
      return {
        entryNumber: evidenceEntryId,
        lineId: "FIX-LINE-0001",
        date: "2025-10-14",
        source: "Accounts Payable (Sample fixture)",
        documentNumber: "INV-FIX-9001",
        account: "AP 001 Accounts payable",
        amount: 4214.16,
        preparerId: "p-00159",
        approverId: "p-00262",
        memo: "Sample fixture entry for Evidence overlay preview.",
        lineCount: 2,
        selfApproved: false,
      };
    }
    if (!evidenceLookup) return null;
    return (
      evidenceLookup.rows.find((r) => r.entryNumber === evidenceEntryId) ??
      evidenceLookup.rows[0] ??
      null
    );
  }, [evidenceEntryId, evidenceLookup]);

  const leads: Person[] = useMemo(() => {
    const raw = peopleDir?.people ?? [];
    const active = raw
      .filter((p) => (p.entriesPrepared ?? 0) > 0 || (p.entriesApproved ?? 0) > 0 || p.isFixture)
      .map((p) => {
        const acc = sessionAccusations[p.id];
        if (acc?.status === "standing") return { ...p, status: "accused" as const };
        return p;
      });
    active.sort((a, b) => {
      const rank = (p: Person) =>
        p.status === "ready" ? 3 : p.status === "accused" ? 2 : p.id === "p-00262" ? 1 : 0;
      const diff = rank(b) - rank(a);
      if (diff !== 0) return diff;
      return (b.entriesPrepared ?? 0) + (b.entriesApproved ?? 0) - ((a.entriesPrepared ?? 0) + (a.entriesApproved ?? 0));
    });
    const q = search.trim().toLowerCase();
    if (!q) return active;
    return active.filter((p) =>
      `${p.id} ${p.name} ${p.role} ${p.department}`.toLowerCase().includes(q),
    );
  }, [peopleDir, sessionAccusations, search]);

  if (isLoading) {
    return (
      <div className="p-6 space-y-6" aria-busy="true">
        <div className="skeleton-block h-12 w-72" />
        <div className="skeleton-block h-64 w-full" />
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="p-6">
        <div className="console-panel border-bad p-6" role="alert">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" aria-hidden="true" />
            <div>
              <h2>Could not load workspace</h2>
              <p className="mt-1 text-[var(--text-sm)] text-ink-2">
                {error instanceof Error ? error.message : "Unknown error."}
              </p>
              <div className="mt-4 flex gap-2">
                <button type="button" onClick={() => refetch()} className="btn btn-primary">
                  <RefreshCw className="h-4 w-4" aria-hidden="true" />
                  <span>Retry</span>
                </button>
                {mode !== "fixture" && (
                  <button type="button" onClick={() => setMode("fixture")} className="btn">
                    Return to Fixture
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const { ledgerSummary } = data;

  return (
    <div
      className={`grid grid-cols-1 ${
        selectedPersonId ? "lg:grid-cols-[minmax(0,1fr)_22rem]" : ""
      }`}
    >
      {/* Left main editorial canvas */}
      <div className="min-w-0 px-5 py-7 sm:px-8 space-y-8">
        {/* Hero row: Editorial headline + Minimalist Monthly Posting Volume line chart */}
        <section className="grid grid-cols-1 gap-6 md:grid-cols-12 md:items-center">
          <div className="space-y-2 md:col-span-5">
            <h1 className="text-[2rem] font-medium leading-[1.1] tracking-[-0.03em] text-ink">
              Where the investigation stands
            </h1>
            <p className="text-[var(--text-xs)] text-muted">
              <span className="num text-ink-2">{ledgerSummary.entryCount.toLocaleString()}</span> real entries,{" "}
              <span className="num text-ink-2">{ledgerSummary.staffDirectoryCount ?? 350}</span> staff joined from company records.
            </p>
          </div>
          <div className="md:col-span-7">
            <MonthlyLineChart data={ledgerSummary.monthlyEntries ?? []} />
          </div>
        </section>

        {/* Key Leads / People section */}
        <section className="space-y-3" aria-labelledby="key-leads-heading">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-baseline gap-2">
              <h2 id="key-leads-heading" className="text-[var(--text-md)] font-medium text-ink">
                Key Leads
              </h2>
              <span className="text-[var(--text-xs)] text-muted">
                ({leads.length} active in ledger)
              </span>
              {includeSampleFixture && <FixtureTag />}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-44 sm:w-52">
                <label htmlFor="leads-search" className="visually-hidden">
                  Filter leads
                </label>
                <Search
                  className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                  aria-hidden="true"
                />
                <input
                  id="leads-search"
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter name or ID..."
                  className="console-input min-h-[2rem] py-1 pl-8 text-[var(--text-xs)]"
                />
              </div>

              <button
                type="button"
                onClick={() => setShowDescriptive(!showDescriptive)}
                className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
              >
                {showDescriptive ? "Hide ledger facts" : "Ledger facts"}
              </button>

              {mode === "fixture" && (
                <button
                  type="button"
                  onClick={() => setIncludeSampleFixture(!includeSampleFixture)}
                  className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
                >
                  <FlaskConical className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>{includeSampleFixture ? "Clear fixture" : "Sample fixture"}</span>
                </button>
              )}
            </div>
          </div>

          {/* Optional progressive-disclosure descriptive ledger facts */}
          {showDescriptive && (
            <div className="console-panel p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[var(--text-xs)] font-medium text-muted">
                  What the ledger shows (Descriptive, not findings)
                </span>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {(ledgerSummary.descriptiveFacts ?? []).map((fact) => (
                  <div
                    key={fact.id}
                    className="flex flex-col justify-between gap-2 rounded-[var(--radius-pill)] border border-rule bg-paper p-3 text-[var(--text-xs)]"
                  >
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="font-medium text-ink">{fact.label}</span>
                      <span className="num font-medium text-cool">{fact.value}</span>
                    </div>
                    <div className="flex items-center justify-between gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => {
                          setEvidenceShowFixture(false);
                          setEvidenceEntryId(fact.citation);
                        }}
                        className="citation-chip"
                      >
                        <span>{fact.citation}</span>
                      </button>
                      <Link
                        to={
                          fact.ledgerFilter === "top-preparers"
                            ? "/people?sort=entriesPrepared&dir=desc"
                            : `/evidence?filter=${encodeURIComponent(fact.ledgerFilter)}`
                        }
                        className="inline-flex items-center gap-1 font-medium text-ink-2 hover:text-accent"
                      >
                        <span>Filter</span>
                        <ArrowRight className="h-3 w-3" aria-hidden="true" />
                      </Link>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Column labels */}
          <div className="hidden grid-cols-[2rem_minmax(0,1.2fr)_minmax(0,1.1fr)_9.5rem_6.5rem] items-center gap-3 px-4 text-[var(--text-xs)] font-medium text-muted md:grid">
            <span aria-hidden="true">#</span>
            <span>Name</span>
            <span>Role and ledger activity</span>
            <span>Status</span>
            <span>Risk</span>
          </div>

          {/* Crisp floating numbered lead cards (exact mockup grammar) */}
          <div className="space-y-2.5">
            {leads.slice(0, 12).map((person, idx) => {
              const active = selectedPersonId === person.id;
              return (
                <div
                  key={person.id}
                  onClick={() => setSelectedPersonId(person.id)}
                  className={`lead-row cursor-pointer px-4 py-3.5 ${
                    active ? "lead-row--active" : ""
                  }`}
                >
                  <div className="grid grid-cols-1 gap-2 md:grid-cols-[2rem_minmax(0,1.2fr)_minmax(0,1.1fr)_9.5rem_6.5rem] md:items-center md:gap-3">
                    <span className="hidden text-[var(--text-xs)] font-medium text-muted md:inline">
                      {idx + 1}.
                    </span>

                    <div className="min-w-0">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedPersonId(person.id);
                        }}
                        className="min-h-[2rem] whitespace-nowrap text-left text-[var(--text-sm)] font-medium text-ink hover:text-accent"
                      >
                        {person.staffMatched ? person.name : "ID only"}
                      </button>
                      <p className="measured text-[var(--text-xs)] text-muted">
                        {person.id}
                        {person.employeeId ? ` / ${person.employeeId}` : ""}
                      </p>
                    </div>

                    <div className="min-w-0 text-[var(--text-xs)]">
                      <p className="truncate text-ink-2">
                        {person.role}, {person.department}
                      </p>
                      <p className="text-muted">
                        <span className="num text-ink-2">
                          {(person.entriesPrepared ?? 0).toLocaleString()}
                        </span>{" "}
                        prep,{" "}
                        <span className="num text-ink-2">
                          {(person.entriesApproved ?? 0).toLocaleString()}
                        </span>{" "}
                        appr
                      </p>
                    </div>

                    <div>
                      <StatusBadge status={person.status} />
                    </div>

                    <div>
                      {person.severity ? (
                        <SeverityMeter level={person.severity} />
                      ) : (
                        <span className="text-[var(--text-xs)] text-muted">Unscored</span>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="flex items-center justify-between pt-2 text-[var(--text-xs)] text-muted">
            <span>Showing top 12 active people</span>
            <Link
              to="/people"
              className="inline-flex min-h-[2rem] items-center gap-1 font-medium text-ink hover:text-accent"
            >
              <span>Browse all 351 staff</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </section>
      </div>

      {/* Right Docked Case Dossier Sidebar */}
      {selectedPersonId && (
        <DockedDossierSidebar
          personId={selectedPersonId}
          onClose={() => setSelectedPersonId(null)}
          onSelectPerson={(id) => setSelectedPersonId(id)}
          onOpenEvidence={(entryId, showFix) => {
            setEvidenceShowFixture(Boolean(showFix));
            setEvidenceEntryId(entryId);
          }}
          onPrepareAccusation={(person, entries, docs) =>
            setAccuseState({ open: true, person, entries, docs })
          }
        />
      )}

      {/* Centered Split Evidence Modal */}
      <EvidenceModal
        entry={evidenceEntry}
        defaultShowFixture={evidenceShowFixture}
        onClose={() => setEvidenceEntryId(null)}
      />

      {/* 4-Step Accusation Overlay */}
      <AccusationModal
        open={accuseState.open}
        person={accuseState.person}
        citedEntries={accuseState.entries}
        documents={accuseState.docs}
        onClose={() => setAccuseState((s) => ({ ...s, open: false }))}
      />
    </div>
  );
}
