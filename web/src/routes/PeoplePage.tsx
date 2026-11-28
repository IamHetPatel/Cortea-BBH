import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ArrowUpDown,
  Database,
  FlaskConical,
  RefreshCw,
  Search,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Person, PersonStatus } from "@/api/types";
import { CitationChip } from "@/components/CitationChip";
import { FixtureTag } from "@/components/FixtureTag";
import { SeverityMeter } from "@/components/SeverityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

type SortKey = "name" | "role" | "entriesPrepared" | "entriesApproved" | "status";
type SortDir = "asc" | "desc";

const PAGE_SIZE = 25;

export function PeoplePage() {
  const {
    mode,
    includeSampleFixture,
    setIncludeSampleFixture,
    sessionAccusations,
    setMode,
  } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [searchParams, setSearchParams] = useSearchParams();
  const query = searchParams.get("q") ?? "";
  const departmentFilter = searchParams.get("dept") ?? "all";
  const statusFilter = (searchParams.get("status") ?? "all") as "all" | PersonStatus;
  const activityFilter = searchParams.get("activity") ?? "active";
  const sortKey = (searchParams.get("sort") ?? "entriesPrepared") as SortKey;
  const sortDir = (searchParams.get("dir") ?? "desc") as SortDir;
  const page = Math.max(1, Number(searchParams.get("page") ?? "1") || 1);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["people-directory", mode, dataset, includeSampleFixture],
    queryFn: () =>
      adapter.getPeopleDirectory(dataset, { includeSampleFixture }),
  });

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(searchParams);
    if (!value || value === "all") next.delete(key);
    else next.set(key, value);
    if (key !== "page") next.delete("page");
    setSearchParams(next, { replace: true });
  }

  function handleSort(key: SortKey) {
    const next = new URLSearchParams(searchParams);
    if (sortKey === key) {
      next.set("dir", sortDir === "asc" ? "desc" : "asc");
    } else {
      next.set("sort", key);
      next.set("dir", key === "name" || key === "role" ? "asc" : "desc");
    }
    next.delete("page");
    setSearchParams(next, { replace: true });
  }

  const enrichedPeople: Person[] = useMemo(() => {
    if (!data) return [];
    return data.people.map((p) => {
      const localAcc = sessionAccusations[p.id];
      if (localAcc && localAcc.status === "standing") {
        return { ...p, status: "accused" };
      }
      return p;
    });
  }, [data, sessionAccusations]);

  const departments = useMemo(() => {
    const set = new Set<string>();
    for (const p of enrichedPeople) {
      if (p.department) set.add(p.department);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [enrichedPeople]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const list = enrichedPeople.filter((p) => {
      if (activityFilter === "active") {
        // People with an engine case or verdict stay visible even when they never key or approve entries.
        if (
          (p.entriesPrepared ?? 0) === 0 &&
          (p.entriesApproved ?? 0) === 0 &&
          p.suspicion == null &&
          p.status === "unproven"
        ) {
          return false;
        }
      }
      if (departmentFilter !== "all" && p.department !== departmentFilter) {
        return false;
      }
      if (statusFilter !== "all" && p.status !== statusFilter) {
        return false;
      }
      if (needle) {
        const hay = `${p.id} ${p.name} ${p.employeeId} ${p.role} ${p.department}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      return true;
    });

    list.sort((a, b) => {
      let cmp = 0;
      if (sortKey === "name") cmp = a.name.localeCompare(b.name);
      else if (sortKey === "role") cmp = a.role.localeCompare(b.role);
      else if (sortKey === "entriesPrepared")
        cmp = (a.entriesPrepared ?? 0) - (b.entriesPrepared ?? 0);
      else if (sortKey === "entriesApproved")
        cmp = (a.entriesApproved ?? 0) - (b.entriesApproved ?? 0);
      else if (sortKey === "status") cmp = a.status.localeCompare(b.status);
      return sortDir === "asc" ? cmp : -cmp;
    });

    return list;
  }, [
    enrichedPeople,
    query,
    departmentFilter,
    statusFilter,
    activityFilter,
    sortKey,
    sortDir,
  ]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const clampedPage = Math.min(page, totalPages);
  const pageRows = filtered.slice(
    (clampedPage - 1) * PAGE_SIZE,
    clampedPage * PAGE_SIZE,
  );

  if (isLoading) {
    return (
      <div className="space-y-5" aria-busy="true" aria-label="Loading People directory">
        <div className="skeleton-block h-10 w-64" />
        <div className="console-panel p-5">
          <div className="skeleton-block h-9 w-full" />
          <div className="mt-4 space-y-2.5">
            {[1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="skeleton-block h-12 w-full" />
            ))}
          </div>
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
            <h2>Could not load People directory</h2>
            <p className="mt-1.5 text-[var(--text-sm)] text-ink-2">
              {error instanceof Error ? error.message : "Unknown error loading people."}
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" onClick={() => refetch()} className="btn btn-primary">
                <RefreshCw className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Retry</span>
              </button>
              {mode !== "fixture" && (
                <button type="button" onClick={() => setMode("fixture")} className="btn">
                  Switch to Fixture mode
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  function renderSortIcon(key: SortKey) {
    if (sortKey !== key) {
      return <ArrowUpDown className="h-3.5 w-3.5 text-muted" aria-hidden="true" />;
    }
    return sortDir === "asc" ? (
      <ArrowUp className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
    ) : (
      <ArrowDown className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-4">
        <div className="min-w-0">
          <h1>People and Case Dossiers</h1>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            Real staff directory joined to ledger Preparer and Approver IDs. Unmatched ledger IDs appear as ID only.
          </p>
        </div>
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {data.sourceStaff && <CitationChip value={data.sourceStaff} kind="file" />}
          <CitationChip value={data.sourceLedger} kind="file" />
        </div>
      </div>

      {/* Engine status notice */}
      {!data.engineConnected && (
        <div className="console-well flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-start gap-2.5 min-w-0">
            <Database className="mt-0.5 h-4 w-4 shrink-0 text-cool" aria-hidden="true" />
            <div className="min-w-0">
              <p className="text-[var(--text-sm)] font-medium text-ink">
                {data.isFixtureData
                  ? "No engine output connected (Sample fixture overlay active on p-00262)"
                  : "No engine output connected"}
              </p>
              <p className="mt-0.5 text-[var(--text-xs)] text-ink-2">
                Names, roles, departments, and entry counts are real. Suspicion and severity come only from the engine or fixtures; all unanalysed people default to Unproven.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {data.isFixtureData && <FixtureTag />}
            <button
              type="button"
              onClick={() => setIncludeSampleFixture(!includeSampleFixture)}
              className={`btn whitespace-nowrap ${data.isFixtureData ? "" : "btn-primary"}`}
            >
              <FlaskConical className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                {data.isFixtureData ? "Clear sample fixture" : "Preview sample fixture"}
              </span>
            </button>
          </div>
        </div>
      )}

      {/* Filters toolbar */}
      <section className="console-panel p-4" aria-label="Filter people">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-12">
          <div className="relative lg:col-span-4">
            <label htmlFor="people-search" className="visually-hidden">
              Search people by name, ID, role, or department
            </label>
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
              aria-hidden="true"
            />
            <input
              id="people-search"
              type="search"
              value={query}
              onChange={(e) => updateParam("q", e.target.value)}
              placeholder="Search name, p-#####, role..."
              className="console-input pl-9"
            />
          </div>

          <div className="lg:col-span-3">
            <label htmlFor="people-dept" className="visually-hidden">
              Department
            </label>
            <select
              id="people-dept"
              value={departmentFilter}
              onChange={(e) => updateParam("dept", e.target.value)}
              className="console-input"
            >
              <option value="all">All departments</option>
              {departments.map((dept) => (
                <option key={dept} value={dept}>
                  {dept}
                </option>
              ))}
            </select>
          </div>

          <div className="lg:col-span-2">
            <label htmlFor="people-status" className="visually-hidden">
              Status
            </label>
            <select
              id="people-status"
              value={statusFilter}
              onChange={(e) => updateParam("status", e.target.value)}
              className="console-input"
            >
              <option value="all">All statuses</option>
              <option value="unproven">Unproven</option>
              <option value="ready">Ready to accuse</option>
              <option value="accused">Accused</option>
              <option value="cleared">Cleared</option>
            </select>
          </div>

          <div className="lg:col-span-3">
            <label htmlFor="people-activity" className="visually-hidden">
              Ledger activity
            </label>
            <select
              id="people-activity"
              value={activityFilter}
              onChange={(e) => updateParam("activity", e.target.value)}
              className="console-input"
            >
              <option value="active">Active in ledger</option>
              <option value="all">All staff and ledger IDs</option>
            </select>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-rule pt-3 text-[var(--text-xs)] text-muted">
          <span>
            Showing{" "}
            <strong className="num font-medium text-ink">{filtered.length}</strong> of{" "}
            <span className="num">{enrichedPeople.length}</span> joined people
          </span>
          {(query || departmentFilter !== "all" || statusFilter !== "all") && (
            <button
              type="button"
              onClick={() => setSearchParams(new URLSearchParams(), { replace: true })}
              className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
            >
              Reset filters
            </button>
          )}
        </div>
      </section>

      {/* People Table (Desktop/Tablet) + Sticky-ID Stacked Rows (Phone) */}
      <section className="console-panel overflow-hidden" aria-label="People table">
        {pageRows.length === 0 ? (
          <div className="p-8 text-center">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              No people match the current filters
            </p>
            <p className="mt-1 text-[var(--text-xs)] text-muted">
              Clear your search or switch Ledger activity to All staff and ledger IDs.
            </p>
          </div>
        ) : (
          <>
            {/* Desktop & Tablet table (>= 768px) */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full border-collapse text-left text-[var(--text-sm)]">
                <thead>
                  <tr className="border-b border-rule bg-paper-3 text-[var(--text-xs)] font-medium text-muted">
                    <th className="px-4 py-2.5 font-medium">
                      <button
                        type="button"
                        onClick={() => handleSort("name")}
                        className="inline-flex min-h-[2rem] items-center gap-1.5 text-left font-medium text-muted hover:text-ink"
                      >
                        <span>Person</span>
                        {renderSortIcon("name")}
                      </button>
                    </th>
                    <th className="px-4 py-2.5 font-medium">
                      <button
                        type="button"
                        onClick={() => handleSort("role")}
                        className="inline-flex min-h-[2rem] items-center gap-1.5 text-left font-medium text-muted hover:text-ink"
                      >
                        <span>Role and department</span>
                        {renderSortIcon("role")}
                      </button>
                    </th>
                    <th className="px-4 py-2.5 text-right font-medium">
                      <button
                        type="button"
                        onClick={() => handleSort("entriesPrepared")}
                        className="inline-flex min-h-[2rem] items-center gap-1.5 font-medium text-muted hover:text-ink"
                      >
                        <span>Prepared</span>
                        {renderSortIcon("entriesPrepared")}
                      </button>
                    </th>
                    <th className="px-4 py-2.5 text-right font-medium">
                      <button
                        type="button"
                        onClick={() => handleSort("entriesApproved")}
                        className="inline-flex min-h-[2rem] items-center gap-1.5 font-medium text-muted hover:text-ink"
                      >
                        <span>Approved</span>
                        {renderSortIcon("entriesApproved")}
                      </button>
                    </th>
                    <th className="px-4 py-2.5 font-medium">
                      <button
                        type="button"
                        onClick={() => handleSort("status")}
                        className="inline-flex min-h-[2rem] items-center gap-1.5 font-medium text-muted hover:text-ink"
                      >
                        <span>Status</span>
                        {renderSortIcon("status")}
                      </button>
                    </th>
                    {data.isFixtureData && (
                      <th className="px-4 py-2.5 font-medium">Severity</th>
                    )}
                    <th className="px-4 py-2.5 text-right font-medium">Dossier</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rule">
                  {pageRows.map((person) => (
                    <tr
                      key={person.id}
                      className="transition-colors duration-[var(--dur-micro)] hover:bg-paper-3"
                    >
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link
                            to={`/people/${encodeURIComponent(person.id)}`}
                            className="font-medium text-ink no-underline hover:text-accent"
                          >
                            {person.staffMatched ? person.name : "ID only"}
                          </Link>
                          {person.isFixture && <FixtureTag />}
                        </div>
                        <p className="measured mt-0.5 text-[var(--text-xs)] text-muted">
                          {person.id}
                          {person.employeeId ? ` / ${person.employeeId}` : ""}
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        <p className="text-ink-2">{person.role}</p>
                        <p className="text-[var(--text-xs)] text-muted">
                          {person.department}
                        </p>
                      </td>
                      <td className="num px-4 py-3 text-right font-medium text-ink">
                        {(person.entriesPrepared ?? 0).toLocaleString()}
                      </td>
                      <td className="num px-4 py-3 text-right font-medium text-ink">
                        {(person.entriesApproved ?? 0).toLocaleString()}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={person.status} />
                      </td>
                      {data.isFixtureData && (
                        <td className="px-4 py-3">
                          {person.severity ? (
                            <SeverityMeter level={person.severity} />
                          ) : (
                            <span className="text-[var(--text-xs)] text-muted">None</span>
                          )}
                        </td>
                      )}
                      <td className="px-4 py-3 text-right">
                        <Link
                          to={`/people/${encodeURIComponent(person.id)}`}
                          className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] no-underline whitespace-nowrap"
                        >
                          <span>Open</span>
                          <ArrowRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Phone layout (< 768px): stacked rows with sticky ID column */}
            <div className="overflow-x-auto md:hidden">
              <div className="divide-y divide-rule">
                {pageRows.map((person) => (
                  <div
                    key={person.id}
                    className="grid min-w-[21rem] grid-cols-[6.25rem_minmax(0,1fr)]"
                  >
                    <div className="sticky left-0 z-10 flex flex-col justify-between border-r border-rule bg-paper-2 p-3">
                      <Link
                        to={`/people/${encodeURIComponent(person.id)}`}
                        className="measured text-[var(--text-xs)] font-medium text-cool no-underline"
                      >
                        {person.id}
                      </Link>
                      {person.employeeId && (
                        <span className="measured mt-1 text-[var(--text-xs)] text-muted">
                          {person.employeeId}
                        </span>
                      )}
                    </div>
                    <div className="space-y-2 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <Link
                            to={`/people/${encodeURIComponent(person.id)}`}
                            className="font-medium text-ink no-underline hover:text-accent"
                          >
                            {person.staffMatched ? person.name : "ID only"}
                          </Link>
                          <p className="text-[var(--text-xs)] text-muted">
                            {person.role}, {person.department}
                          </p>
                        </div>
                        <StatusBadge status={person.status} />
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-rule pt-2 text-[var(--text-xs)]">
                        <span className="text-muted">
                          Prepared{" "}
                          <strong className="num text-ink">
                            {(person.entriesPrepared ?? 0).toLocaleString()}
                          </strong>
                          , Approved{" "}
                          <strong className="num text-ink">
                            {(person.entriesApproved ?? 0).toLocaleString()}
                          </strong>
                        </span>
                        <Link
                          to={`/people/${encodeURIComponent(person.id)}`}
                          className="inline-flex min-h-[2rem] items-center gap-1 font-medium text-accent no-underline"
                        >
                          <span>Dossier</span>
                          <ArrowRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        </Link>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Pagination */}
            {totalPages > 1 && (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-rule bg-paper-3 px-4 py-3 text-[var(--text-xs)]">
                <span className="text-muted">
                  Page <strong className="num text-ink">{clampedPage}</strong> of{" "}
                  <span className="num">{totalPages}</span>
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={clampedPage <= 1}
                    onClick={() => updateParam("page", String(clampedPage - 1))}
                    className="btn min-h-[2rem] px-3 text-[var(--text-xs)]"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={clampedPage >= totalPages}
                    onClick={() => updateParam("page", String(clampedPage + 1))}
                    className="btn min-h-[2rem] px-3 text-[var(--text-xs)]"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
