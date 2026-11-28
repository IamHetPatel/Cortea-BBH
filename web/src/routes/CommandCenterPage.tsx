import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  ChevronRight,
  FlaskConical,
  RefreshCw,
  Search,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Person } from "@/api/types";
import { CaseDossierDrawer } from "@/components/CaseDossierDrawer";
import { EntryInspectorDrawer } from "@/components/EntryInspectorDrawer";
import { FixtureTag } from "@/components/FixtureTag";
import { MonthlyVolumeChart } from "@/components/MonthlyVolumeChart";
import { SeverityMeter } from "@/components/SeverityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

function formatTimestamp(iso: string): string {
  try {
    return new Date(iso).toISOString().replace("T", " ").slice(0, 19) + " UTC";
  } catch {
    return iso;
  }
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

  const [activeTab, setActiveTab] = useState<"people" | "ledger" | "activity">("people");
  const [search, setSearch] = useState("");
  const [dept, setDept] = useState("all");
  const [openPersonId, setOpenPersonId] = useState<string | null>(null);
  const [inspectEntryId, setInspectEntryId] = useState<string | null>(null);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["command-center", mode, dataset, includeSampleFixture],
    queryFn: () => adapter.getCommandCenter(dataset, { includeSampleFixture }),
  });

  const { data: peopleDir } = useQuery({
    queryKey: ["people-directory", mode, dataset, includeSampleFixture],
    queryFn: () => adapter.getPeopleDirectory(dataset, { includeSampleFixture }),
  });

  const { data: inspectedLedger } = useQuery({
    queryKey: ["ledger-single", mode, dataset, inspectEntryId],
    queryFn: () =>
      adapter.queryLedgerEntries(dataset, { query: inspectEntryId ?? "" }),
    enabled: Boolean(inspectEntryId),
  });

  const inspectedEntry = useMemo(() => {
    if (!inspectEntryId || !inspectedLedger) return null;
    return (
      inspectedLedger.rows.find((r) => r.entryNumber === inspectEntryId) ??
      inspectedLedger.rows[0] ??
      null
    );
  }, [inspectEntryId, inspectedLedger]);

  const peopleList: Person[] = useMemo(() => {
    const raw = peopleDir?.people ?? [];
    const active = raw
      .filter((p) => (p.entriesPrepared ?? 0) > 0 || (p.entriesApproved ?? 0) > 0 || p.isFixture)
      .map((p) => {
        const localAcc = sessionAccusations[p.id];
        if (localAcc?.status === "standing") {
          return { ...p, status: "accused" as const };
        }
        return p;
      });
    // Put fixture-flagged / ready people first so demo clicks are effortless
    active.sort((a, b) => {
      const rank = (p: Person) =>
        p.status === "ready" ? 3 : p.status === "accused" ? 2 : p.isFixture ? 1 : 0;
      const diff = rank(b) - rank(a);
      if (diff !== 0) return diff;
      return (b.entriesPrepared ?? 0) + (b.entriesApproved ?? 0) - ((a.entriesPrepared ?? 0) + (a.entriesApproved ?? 0));
    });
    return active;
  }, [peopleDir, sessionAccusations]);

  const departments = useMemo(() => {
    const set = new Set<string>();
    for (const p of peopleList) {
      if (p.department) set.add(p.department);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [peopleList]);

  const filteredPeople = useMemo(() => {
    const q = search.trim().toLowerCase();
    return peopleList.filter((p) => {
      if (dept !== "all" && p.department !== dept) return false;
      if (q) {
        const hay = `${p.id} ${p.name} ${p.role} ${p.department}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [peopleList, search, dept]);

  if (isLoading) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading workspace">
        <div className="skeleton-block h-10 w-64" />
        <div className="console-panel p-6">
          <div className="skeleton-block h-44 w-full" />
        </div>
        <div className="console-panel p-6">
          <div className="skeleton-block h-64 w-full" />
        </div>
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="console-panel border-bad p-6" role="alert">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" aria-hidden="true" />
          <div className="min-w-0">
            <h2>Could not load investigation workspace</h2>
            <p className="mt-1.5 text-[var(--text-sm)] text-ink-2">
              {error instanceof Error ? error.message : "Unknown error loading workspace."}
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" onClick={() => refetch()} className="btn btn-primary">
                <RefreshCw className="h-4 w-4 shrink-0" aria-hidden="true" />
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
    );
  }

  const { ledgerSummary, usage, activity } = data;

  return (
    <div className="space-y-8">
      {/* Calm executive header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1>{ledgerSummary.companyName}</h1>
          <p className="mt-1 text-[var(--text-sm)] text-muted">
            {dataset === "final" ? "Final engagement" : "Practice engagement, FY2025"}
            {", "}
            {ledgerSummary.dateRange.start} to {ledgerSummary.dateRange.end}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {includeSampleFixture && <FixtureTag />}
          {mode === "fixture" && (
            <button
              type="button"
              onClick={() => setIncludeSampleFixture(!includeSampleFixture)}
              className="btn min-h-[2.125rem] text-[var(--text-xs)] whitespace-nowrap"
            >
              <FlaskConical className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{includeSampleFixture ? "Clear fixture" : "Load sample fixture"}</span>
            </button>
          )}
        </div>
      </div>

      {/* Single calm hero card: focal numbers + 13-month posting volume */}
      <section className="console-panel p-6" aria-label="Ledger overview">
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-12 lg:items-end">
          <div className="space-y-5 lg:col-span-4">
            <div>
              <p className="text-[var(--text-xs)] font-medium text-muted">
                General ledger entries
              </p>
              <p className="hero-figure mt-1.5 text-ink">
                {ledgerSummary.entryCount.toLocaleString()}
              </p>
              <p className="mt-1 text-[var(--text-xs)] text-muted">
                Across{" "}
                <span className="num text-ink-2">
                  {ledgerSummary.lineCount.toLocaleString()}
                </span>{" "}
                posted lines (13-month export)
              </p>
            </div>

            <div className="grid grid-cols-3 gap-4 border-t border-rule pt-4 text-[var(--text-xs)]">
              <div>
                <span className="text-muted">Staff</span>
                <p className="num mt-0.5 text-[var(--text-md)] font-medium text-ink">
                  {ledgerSummary.staffDirectoryCount ?? 350}
                </p>
              </div>
              <div>
                <span className="text-muted">Approvers</span>
                <p className="num mt-0.5 text-[var(--text-md)] font-medium text-ink">
                  {ledgerSummary.distinctApprovers}
                </p>
              </div>
              <div>
                <span className="text-muted">Units spent</span>
                <p className="num mt-0.5 text-[var(--text-md)] font-medium text-ink">
                  {usage.meteredUnits}
                </p>
              </div>
            </div>
          </div>

          <div className="lg:col-span-8">
            <MonthlyVolumeChart
              data={ledgerSummary.monthlyEntries ?? []}
              dateStart={ledgerSummary.dateRange.start}
              dateEnd={ledgerSummary.dateRange.end}
            />
          </div>
        </div>
      </section>

      {/* Single tabbed workspace: People | Ledger overview | Activity */}
      <section className="console-panel overflow-hidden" aria-label="Investigation workspace">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-rule px-6">
          <div className="flex items-center gap-6">
            {(
              [
                { id: "people", label: `People (${peopleList.length})` },
                { id: "ledger", label: "Ledger signals" },
                { id: "activity", label: "Activity" },
              ] as const
            ).map((t) => {
              const active = activeTab === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`relative min-h-[3rem] whitespace-nowrap py-3.5 text-[var(--text-sm)] font-medium transition-colors duration-[var(--dur-micro)] ${
                    active ? "text-ink" : "text-muted hover:text-ink-2"
                  }`}
                >
                  {t.label}
                  {active && (
                    <span className="absolute inset-x-0 bottom-0 h-0.5 bg-accent" />
                  )}
                </button>
              );
            })}
          </div>

          {activeTab === "people" && (
            <div className="flex flex-wrap items-center gap-2 py-2.5">
              <div className="relative w-56">
                <label htmlFor="inv-search" className="visually-hidden">
                  Search people
                </label>
                <Search
                  className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                  aria-hidden="true"
                />
                <input
                  id="inv-search"
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter name or ID..."
                  className="console-input min-h-[2rem] py-1 pl-8 text-[var(--text-xs)]"
                />
              </div>
              <label htmlFor="inv-dept" className="visually-hidden">
                Department
              </label>
              <select
                id="inv-dept"
                value={dept}
                onChange={(e) => setDept(e.target.value)}
                className="console-input min-h-[2rem] w-40 py-1 text-[var(--text-xs)]"
              >
                <option value="all">All departments</option>
                {departments.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {/* Tab 1: People — click any row to slide open Case Dossier Drawer */}
        {activeTab === "people" && (
          <div>
            {!data.engineConnected && !includeSampleFixture && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule bg-paper-3 px-6 py-2.5 text-[var(--text-xs)] text-ink-2">
                <span>
                  Real staff and ledger counts loaded. Click any person to open their dossier drawer; connect the engine or load a sample fixture to score hypotheses.
                </span>
              </div>
            )}

            {/* Desktop table */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full border-collapse text-left text-[var(--text-sm)]">
                <thead>
                  <tr className="border-b border-rule text-[var(--text-xs)] font-medium text-muted">
                    <th className="min-w-[240px] px-6 py-3 font-medium">Person</th>
                    <th className="px-4 py-3 font-medium">Role</th>
                    <th className="px-4 py-3 text-right font-medium">Prepared</th>
                    <th className="px-4 py-3 text-right font-medium">Approved</th>
                    <th className="px-4 py-3 font-medium">Status</th>
                    {includeSampleFixture && (
                      <th className="px-4 py-3 font-medium">Severity</th>
                    )}
                    <th className="w-10 px-4 py-3" aria-label="Open" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule">
                  {filteredPeople.slice(0, 20).map((person) => (
                    <tr
                      key={person.id}
                      onClick={() => setOpenPersonId(person.id)}
                      className="cursor-pointer transition-colors duration-[var(--dur-micro)] hover:bg-paper-3"
                    >
                      <td className="px-6 py-3.5">
                        <div className="flex items-baseline gap-2">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setOpenPersonId(person.id);
                            }}
                            className="min-h-[2rem] whitespace-nowrap text-left font-medium text-ink hover:text-accent"
                          >
                            {person.staffMatched ? person.name : "ID only"}
                          </button>
                          <span className="measured text-[var(--text-xs)] text-muted">
                            {person.id}
                          </span>
                          {person.isFixture && <FixtureTag />}
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-[var(--text-xs)] text-ink-2">
                        {person.role}, {person.department}
                      </td>
                      <td className="num px-4 py-3.5 text-right text-[var(--text-xs)] font-medium text-ink">
                        {(person.entriesPrepared ?? 0).toLocaleString()}
                      </td>
                      <td className="num px-4 py-3.5 text-right text-[var(--text-xs)] font-medium text-ink">
                        {(person.entriesApproved ?? 0).toLocaleString()}
                      </td>
                      <td className="px-4 py-3.5">
                        <StatusBadge status={person.status} />
                      </td>
                      {includeSampleFixture && (
                        <td className="px-4 py-3.5">
                          {person.severity ? (
                            <SeverityMeter level={person.severity} />
                          ) : (
                            <span className="text-[var(--text-xs)] text-muted">None</span>
                          )}
                        </td>
                      )}
                      <td className="px-4 py-3.5 text-right text-muted">
                        <ChevronRight className="ml-auto h-4 w-4" aria-hidden="true" />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile stacked rows (< 768px) */}
            <div className="divide-y divide-rule md:hidden">
              {filteredPeople.slice(0, 20).map((person) => (
                <button
                  key={person.id}
                  type="button"
                  onClick={() => setOpenPersonId(person.id)}
                  className="flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left hover:bg-paper-3"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="font-medium text-ink">
                        {person.staffMatched ? person.name : "ID only"}
                      </span>
                      <span className="measured text-[var(--text-xs)] text-muted">
                        {person.id}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-[var(--text-xs)] text-muted">
                      {person.role}, {(person.entriesPrepared ?? 0).toLocaleString()} prep,{" "}
                      {(person.entriesApproved ?? 0).toLocaleString()} appr
                    </p>
                  </div>
                  <StatusBadge status={person.status} />
                </button>
              ))}
            </div>

            {filteredPeople.length > 20 && (
              <div className="flex items-center justify-between border-t border-rule px-6 py-3 text-[var(--text-xs)] text-muted">
                <span>
                  Showing top 20 of <span className="num text-ink">{filteredPeople.length}</span> active people
                </span>
                <Link
                  to="/people"
                  className="inline-flex min-h-[2rem] items-center gap-1 font-medium text-ink hover:text-accent"
                >
                  <span>View full directory</span>
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
              </div>
            )}
          </div>
        )}

        {/* Tab 2: What the ledger shows (Descriptive, not findings) */}
        {activeTab === "ledger" && (
          <div className="p-6 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] font-medium text-muted">
                Descriptive, not findings
              </span>
              <span className="text-[var(--text-xs)] text-muted">
                Derived from real ledger rows without ranking or blaming anyone
              </span>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {(ledgerSummary.descriptiveFacts ?? []).map((fact) => (
                <div
                  key={fact.id}
                  className="flex flex-col justify-between gap-3 rounded-[var(--radius-pill)] border border-rule bg-paper p-4"
                >
                  <div>
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <p className="text-[var(--text-sm)] font-medium text-ink">
                        {fact.label}
                      </p>
                      <span className="num text-[var(--text-sm)] font-medium text-cool">
                        {fact.value}
                      </span>
                    </div>
                    <p className="mt-1 text-[var(--text-xs)] text-muted">
                      {fact.detail}
                    </p>
                  </div>
                  <div className="flex items-center justify-between gap-2 border-t border-rule pt-2.5">
                    <button
                      type="button"
                      onClick={() => setInspectEntryId(fact.citation)}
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
                      className="inline-flex min-h-[2rem] items-center gap-1 text-[var(--text-xs)] font-medium text-ink-2 hover:text-accent"
                    >
                      <span>{fact.filterLabel}</span>
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Tab 3: Activity log */}
        {activeTab === "activity" && (
          <div className="p-6">
            <ol className="audit-spine space-y-4">
              {activity.map((event) => (
                <li key={event.id} className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2 text-[var(--text-xs)]">
                    <span className="measured text-cool">
                      {formatTimestamp(event.timestamp)}
                    </span>
                    <span className="font-medium text-accent">{event.actor}</span>
                    {event.isFixture && <FixtureTag />}
                  </div>
                  <p className="text-[var(--text-sm)] text-ink">{event.summary}</p>
                </li>
              ))}
            </ol>
          </div>
        )}
      </section>

      {/* Progressive-disclosure slide-over drawers */}
      <CaseDossierDrawer
        personId={openPersonId}
        onClose={() => setOpenPersonId(null)}
        onInspectEntry={(entryId) => {
          setOpenPersonId(null);
          setInspectEntryId(entryId);
        }}
      />

      <EntryInspectorDrawer
        entry={inspectedEntry}
        onClose={() => setInspectEntryId(null)}
      />
    </div>
  );
}
