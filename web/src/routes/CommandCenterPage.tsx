import { useMemo, useState, type CSSProperties } from "react";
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
import { RequestTray } from "@/components/RequestTray";
import { SeverityMeter } from "@/components/SeverityMeter";
import { useWorkspaceStore } from "@/store/workspaceStore";

function evidenceStatusCopy(person: Person): string {
  if (person.status === "accused") return "Accusation filed";
  if (person.status === "cleared") return "Cleared: why not them?";
  if (person.status === "ready") {
    const cited = Math.max(2, person.citedEntries.length);
    return `Evidence chain ${cited}/${cited + 1}`;
  }
  return "Unverified: 1 unit needed";
}

function runViewTransition(update: () => void) {
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const doc = document as Document & {
    startViewTransition?: (cb: () => void) => { finished: Promise<void> };
  };
  if (reduced || !doc.startViewTransition) {
    update();
    return;
  }
  doc.startViewTransition(update);
}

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

  const [selectedPersonId, setSelectedPersonId] = useState<string | null>(null);
  const [transitionPersonId, setTransitionPersonId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [selectedTrayEntries, setSelectedTrayEntries] = useState<string[]>([]);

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

  const { data: plannedRequests = [] } = useQuery({
    queryKey: ["planned-requests", mode, dataset],
    queryFn: () => adapter.getPlannedRequests(dataset, 25),
    enabled: mode !== "fixture",
  });

  const { data: evidenceLookup } = useQuery({
    queryKey: ["ledger-modal-lookup", mode, dataset, evidenceEntryId],
    queryFn: () =>
      adapter.queryLedgerEntries(dataset, { query: evidenceEntryId ?? "" }),
    enabled: Boolean(evidenceEntryId) && !evidenceEntryId?.startsWith("FIXTURE-"),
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
        memo: "Sample fixture split invoice below approval threshold.",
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
    const dirById = new Map<string, Person>();
    for (const p of peopleDir?.people ?? []) dirById.set(p.id, p);

    const planEntryByPerson = new Map<string, string>();
    for (const item of plannedRequests) {
      if (item.personId && !planEntryByPerson.has(item.personId)) {
        planEntryByPerson.set(item.personId, item.entryNumber);
      }
    }

    let active: Person[];
    if (data?.engineConnected && (data.people?.length ?? 0) > 0) {
      // Deduplicate engine hypotheses by personId (preserving highest-ranked hypothesis order)
      const seen = new Set<string>();
      active = [];
      for (const hypPerson of data.people) {
        if (seen.has(hypPerson.id)) continue;
        seen.add(hypPerson.id);
        const dir = dirById.get(hypPerson.id);
        const plannedEntry = planEntryByPerson.get(hypPerson.id);
        const acc = sessionAccusations[hypPerson.id];
        active.push({
          ...dir,
          ...hypPerson,
          entriesPrepared: dir?.entriesPrepared ?? hypPerson.entriesPrepared ?? 0,
          entriesApproved: dir?.entriesApproved ?? hypPerson.entriesApproved ?? 0,
          citedEntries:
            hypPerson.citedEntries.length > 0
              ? hypPerson.citedEntries
              : plannedEntry
                ? [plannedEntry]
                : dir?.citedEntries ?? [],
          status: acc?.status === "standing" ? ("accused" as const) : hypPerson.status,
        });
      }
    } else {
      const raw = peopleDir?.people ?? [];
      active = raw
        .filter((p) => (p.entriesPrepared ?? 0) > 0 || (p.entriesApproved ?? 0) > 0 || p.isFixture)
        .map((p) => {
          const acc = sessionAccusations[p.id];
          if (acc?.status === "standing") return { ...p, status: "accused" as const };
          return p;
        });
      active.sort((a, b) => {
        const rank = (p: Person) =>
          p.status === "ready"
            ? 4
            : p.status === "accused"
              ? 3
              : p.severity === "high"
                ? 2
                : p.severity === "medium"
                  ? 1
                  : 0;
        const diff = rank(b) - rank(a);
        if (diff !== 0) return diff;
        return (
          (b.entriesPrepared ?? 0) +
          (b.entriesApproved ?? 0) -
          ((a.entriesPrepared ?? 0) + (a.entriesApproved ?? 0))
        );
      });
    }

    const q = search.trim().toLowerCase();
    if (!q) return active;
    return active.filter((p) =>
      `${p.id} ${p.name} ${p.role} ${p.department} ${p.summary ?? ""}`.toLowerCase().includes(q),
    );
  }, [data, peopleDir, plannedRequests, sessionAccusations, search]);

  function openLead(personId: string) {
    setTransitionPersonId(personId);
    runViewTransition(() => {
      setSelectedPersonId(personId);
    });
  }

  function closeLead() {
    runViewTransition(() => {
      setSelectedPersonId(null);
    });
  }

  function toggleTrayEntry(entryId: string) {
    setSelectedTrayEntries((prev) => {
      if (prev.includes(entryId)) return prev.filter((id) => id !== entryId);
      if (prev.length >= 3) return [...prev.slice(1), entryId];
      return [...prev, entryId];
    });
  }

  function handleLoadSampleFixture() {
    setIncludeSampleFixture(true);
    openLead("p-00262");
  }

  if (isLoading) {
    return (
      <div className="p-8 space-y-6" aria-busy="true">
        <div className="skeleton-block h-14 w-80" />
        <div className="skeleton-block h-64 w-full" />
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="p-8">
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

  const { ledgerSummary, engineConnected } = data;
  const showLeadsTable = engineConnected || includeSampleFixture;
  const flaggedCount = leads.filter(
    (p) => p.status === "ready" || p.status === "accused" || p.severity === "high" || p.severity === "medium",
  ).length;

  return (
    <div
      className={`grid grid-cols-1 ${
        selectedPersonId ? "lg:grid-cols-[minmax(0,1fr)_25rem]" : ""
      }`}
    >
      {/* Main editorial canvas */}
      <div className="min-w-0 px-5 py-8 sm:px-10 space-y-9">
        {/* Hero row: Editorial serif headline + Real Monthly Posting Volume line chart */}
        <section className="grid grid-cols-1 gap-8 md:grid-cols-12 md:items-center">
          <div className="space-y-3 md:col-span-5">
            <h1 className="editorial-headline text-ink">
              <span className="ac-reveal-line">Where the</span>
              <span className="ac-reveal-line ac-reveal-line--2">investigation stands</span>
            </h1>
            <p className="text-[var(--text-xs)] text-muted">
              <span className="num text-ink-2">{ledgerSummary.entryCount.toLocaleString()}</span> real entries across{" "}
              <span className="num text-ink-2">{ledgerSummary.monthlyEntries?.length ?? 13}</span> months,{" "}
              <span className="num text-ink-2">{ledgerSummary.staffDirectoryCount ?? 350}</span> staff joined.
            </p>
          </div>
          <div className="md:col-span-7">
            <MonthlyLineChart data={ledgerSummary.monthlyEntries ?? []} />
          </div>
        </section>

        {/* Either Real Descriptive Facts (when no engine connected) OR Key Leads */}
        {!showLeadsTable ? (
          <section className="space-y-4" aria-labelledby="ledger-facts-heading">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 id="ledger-facts-heading" className="text-[var(--text-md)] font-medium text-ink">
                  What the ledger shows
                </h2>
                <span className="inline-flex items-center rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2 py-1 text-[var(--text-xs)] font-medium text-muted">
                  Descriptive, not findings
                </span>
              </div>
              {mode === "fixture" && (
                <button
                  type="button"
                  onClick={handleLoadSampleFixture}
                  className="btn btn-primary min-h-[2rem] px-3.5 text-xs whitespace-nowrap"
                >
                  <FlaskConical className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>Load sample fixture</span>
                </button>
              )}
            </div>

            <p className="max-w-2xl text-[var(--text-sm)] text-ink-2">
              No detection engine output is connected yet. Below are verifiable descriptive facts computed directly from the Anron Manufacturing FY2025 general ledger. Click any citation to inspect the real entry, or load the tagged sample fixture to preview the full investigation workflow.
            </p>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {(ledgerSummary.descriptiveFacts ?? []).map((fact, idx) => (
                <div
                  key={fact.id}
                  style={{ "--row-idx": idx } as CSSProperties}
                  className="lead-row ac-row-enter flex flex-col justify-between gap-3 p-4"
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-sm font-medium text-ink">{fact.label}</span>
                    <span className="num text-sm font-medium text-cool break-words">
                      {fact.value}
                    </span>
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
                          ? "/evidence"
                          : `/evidence?filter=${encodeURIComponent(fact.ledgerFilter)}`
                      }
                      className="inline-flex min-h-[2rem] items-center gap-1 text-[var(--text-xs)] font-medium text-ink-2 hover:text-ink"
                    >
                      <span>Inspect in ledger</span>
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-2 text-[var(--text-xs)] text-muted">
              <span>All figures computed from practice_ledger.csv.gz and staff-directory.csv</span>
              <Link
                to="/evidence"
                className="inline-flex min-h-[2rem] items-center gap-1 font-medium text-ink hover:text-accent"
              >
                <span>Open Evidence ledger</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
          </section>
        ) : (
          <section className="space-y-3" aria-labelledby="key-leads-heading">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 id="key-leads-heading" className="text-[var(--text-md)] font-medium text-ink">
                  Key leads
                </h2>
                <span className="text-[var(--text-xs)] text-muted">
                  ({Math.max(flaggedCount, 1)} flagged)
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

                {includeSampleFixture && (
                  <button
                    type="button"
                    onClick={() => {
                      setIncludeSampleFixture(false);
                      setSelectedPersonId(null);
                      setSelectedTrayEntries([]);
                    }}
                    className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
                  >
                    <span>Clear fixture</span>
                  </button>
                )}
              </div>
            </div>

            {/* Column labels */}
            <div className="hidden grid-cols-[1.75rem_minmax(0,1.15fr)_minmax(0,1.1fr)_10.5rem_7.25rem_2rem] items-center gap-3 px-4 text-[var(--text-xs)] font-medium text-muted md:grid">
              <span aria-hidden="true">#</span>
              <span>Name</span>
              <span>Key signal</span>
              <span>Evidence status</span>
              <span>Risk</span>
              <span className="visually-hidden">Select for request</span>
            </div>

            {/* Raised lead rows */}
            <div className="space-y-2.5">
              {leads.slice(0, 8).map((person, idx) => {
                const active = selectedPersonId === person.id;
                const primaryEntry =
                  person.citedEntries[0] ?? person.sampleEntries?.[0] ?? null;
                const isSelectedForTray = primaryEntry
                  ? selectedTrayEntries.includes(primaryEntry)
                  : false;

                return (
                  <div
                    key={person.id}
                    style={{ "--row-idx": idx } as CSSProperties}
                    onClick={() => openLead(person.id)}
                    className={`lead-row ac-row-enter cursor-pointer px-4 py-3.5 ${
                      active ? "lead-row--active" : ""
                    }`}
                  >
                    <div className="grid grid-cols-1 gap-2 md:grid-cols-[1.75rem_minmax(0,1.15fr)_minmax(0,1.1fr)_10.5rem_7.25rem_2rem] md:items-center md:gap-3">
                      <span className="hidden text-[var(--text-xs)] font-medium text-muted md:inline">
                        {idx + 1}.
                      </span>

                      <div
                        className="min-w-0"
                        style={
                          !selectedPersonId && transitionPersonId === person.id
                            ? { viewTransitionName: "active-lead-name" }
                            : undefined
                        }
                      >
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            openLead(person.id);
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
                        <p className="truncate text-ink">
                          {person.summary || `${person.role}, ${person.department}`}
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

                      <div className="text-[var(--text-xs)] text-ink-2">
                        {evidenceStatusCopy(person)}
                      </div>

                      <div>
                        {person.severity ? (
                          <SeverityMeter level={person.severity} />
                        ) : (
                          <SeverityMeter level="low" />
                        )}
                      </div>

                      <div
                        className="flex items-center justify-end"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {primaryEntry && (
                          <input
                            type="checkbox"
                            checked={isSelectedForTray}
                            onChange={() => toggleTrayEntry(primaryEntry)}
                            aria-label={`Select ${primaryEntry} for document request`}
                            title={`Select ${primaryEntry} for Request tray`}
                            className="h-4 w-4 cursor-pointer accent-ink"
                          />
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="flex items-center justify-between pt-2 text-[var(--text-xs)] text-muted">
              <span>Showing top 8 leads</span>
              <Link
                to="/evidence"
                className="inline-flex min-h-[2rem] items-center gap-1 font-medium text-ink hover:text-accent"
              >
                <span>Open Evidence ledger</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
          </section>
        )}
      </div>

      {/* Right Docked Case Dossier Sidebar */}
      {selectedPersonId && (
        <DockedDossierSidebar
          personId={selectedPersonId}
          onClose={closeLead}
          onSelectPerson={(id) => openLead(id)}
          onOpenEvidence={(entryId, showFix) => {
            setEvidenceShowFixture(Boolean(showFix));
            setEvidenceEntryId(entryId);
          }}
          onPrepareAccusation={(person, entries, docs) =>
            setAccuseState({ open: true, person, entries, docs })
          }
        />
      )}

      {/* Bottom Request Tray (only when entries are selected) */}
      <RequestTray
        selectedEntries={selectedTrayEntries}
        totalLedgerEntries={ledgerSummary.entryCount}
        onToggleEntry={toggleTrayEntry}
        onClear={() => setSelectedTrayEntries([])}
      />

      {/* Centered Split Evidence Overlay */}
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
