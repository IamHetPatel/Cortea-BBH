import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Virtuoso } from "react-virtuoso";
import {
  AlertTriangle,
  Bookmark,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  FileText,
  FlaskConical,
  Pin,
  PlusCircle,
  RefreshCw,
  Search,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, LedgerRowSummary } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { useWorkspaceStore } from "@/store/workspaceStore";

const BUILTIN_FILTERS = [
  { id: "all", label: "All entries" },
  { id: "post-2025", label: "Post-2025 cutoff" },
  { id: "self-approved", label: "Self-approved" },
  { id: "no-approver", label: "No approver" },
  { id: "general-journal", label: "General journals" },
];

function formatAmount(value: number): string {
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function EvidenceLedgerPage() {
  const {
    mode,
    pinnedEntries,
    togglePinEntry,
    savedLedgerFilters,
    addSavedLedgerFilter,
    requestQueue,
    addToRequestQueue,
    cachedEntryIds,
    setMode,
  } = useWorkspaceStore();

  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [searchParams, setSearchParams] = useSearchParams();
  const activeFilter = searchParams.get("filter") ?? "all";
  const query = searchParams.get("q") ?? "";
  const sourceFilter = searchParams.get("source") ?? "all";
  const selectedEntryParam = searchParams.get("entry") ?? "";

  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [showFixtureDoc, setShowFixtureDoc] = useState(false);
  const [fixtureDocIdx, setFixtureDocIdx] = useState(0);
  const [activeFactField, setActiveFactField] = useState<string | null>(null);
  const [showRawExtraction, setShowRawExtraction] = useState(false);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["ledger-entries", mode, dataset, activeFilter, query, sourceFilter],
    queryFn: () =>
      adapter.queryLedgerEntries(dataset, {
        filter: activeFilter,
        query,
        source: sourceFilter,
      }),
  });

  function updateParam(key: string, value: string) {
    const next = new URLSearchParams(searchParams);
    if (!value || value === "all") next.delete(key);
    else next.set(key, value);
    setSearchParams(next, { replace: true });
  }

  function handleCopy(id: string) {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(id).catch(() => {});
    }
    setCopiedId(id);
    setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1500);
  }

  function handleSaveCurrentFilter() {
    const labelParts = [];
    if (activeFilter !== "all") labelParts.push(activeFilter);
    if (sourceFilter !== "all") labelParts.push(sourceFilter);
    if (query.trim()) labelParts.push(`"${query.trim()}"`);
    if (labelParts.length === 0) return;
    addSavedLedgerFilter({
      id: `sf-${Date.now()}`,
      label: labelParts.join(" / "),
      filter: activeFilter,
      query: query.trim(),
      source: sourceFilter,
    });
  }

  const rows = data?.rows ?? [];

  const selectedEntry: LedgerRowSummary | null = useMemo(() => {
    if (selectedEntryParam) {
      const exact = rows.find((r) => r.entryNumber === selectedEntryParam);
      if (exact) return exact;
    }
    return rows[0] ?? null;
  }, [rows, selectedEntryParam]);

  const pinnedRows = useMemo(
    () => rows.filter((r) => pinnedEntries.includes(r.entryNumber)),
    [rows, pinnedEntries],
  );

  const fixtureDocs: Doc[] = useMemo(
    () => adapter.getSampleFixtureDocuments(),
    [adapter],
  );
  const activeDoc: Doc | null = showFixtureDoc
    ? (fixtureDocs[fixtureDocIdx] ?? fixtureDocs[0] ?? null)
    : null;

  if (isLoading) {
    return (
      <div className="space-y-5" aria-busy="true" aria-label="Loading Ledger and Evidence">
        <div className="skeleton-block h-10 w-72" />
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          <div className="console-panel p-5 xl:col-span-7">
            <div className="skeleton-block h-10 w-full" />
            <div className="mt-4 space-y-2">
              {[1, 2, 3, 4, 5, 6].map((i) => (
                <div key={i} className="skeleton-block h-11 w-full" />
              ))}
            </div>
          </div>
          <div className="console-panel p-5 xl:col-span-5">
            <div className="skeleton-block h-64 w-full" />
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
            <h2>Could not load Ledger Explorer</h2>
            <p className="mt-1.5 text-[var(--text-sm)] text-ink-2">
              {error instanceof Error ? error.message : "Unknown error loading ledger."}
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

  const isSelectedQueued = selectedEntry
    ? requestQueue.some((q) => q.entryNumber === selectedEntry.entryNumber)
    : false;
  const isSelectedCached = selectedEntry
    ? cachedEntryIds.includes(selectedEntry.entryNumber)
    : false;

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-4">
        <div className="min-w-0">
          <h1>Evidence Viewer and Ledger Explorer</h1>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            Virtualised general ledger beside source document inspection. Click any entry row to inspect fields or queue a PBC document request.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="Row density"
            className="inline-flex rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-0.5"
          >
            {(["comfortable", "compact"] as const).map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDensity(d)}
                aria-pressed={density === d}
                className={`min-h-[1.875rem] rounded-[var(--radius-chip)] px-2.5 py-1 text-[var(--text-xs)] font-medium transition-colors duration-[var(--dur-micro)] ${
                  density === d ? "bg-paper-2 text-ink" : "text-muted hover:text-ink"
                }`}
              >
                {d === "comfortable" ? "Comfortable" : "Compact"}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Filters + Saved Filter Chips */}
      <section className="console-panel p-4 space-y-3" aria-label="Ledger filters">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-12">
          <div className="relative lg:col-span-5">
            <label htmlFor="ledger-search" className="visually-hidden">
              Search Entry number, memo, account, preparer, or approver
            </label>
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
              aria-hidden="true"
            />
            <input
              id="ledger-search"
              type="search"
              value={query}
              onChange={(e) => updateParam("q", e.target.value)}
              placeholder="Search GJ-2025-..., memo, account, p-#####..."
              className="console-input pl-9"
            />
          </div>

          <div className="lg:col-span-4">
            <label htmlFor="ledger-source" className="visually-hidden">
              Journal source
            </label>
            <select
              id="ledger-source"
              value={sourceFilter}
              onChange={(e) => updateParam("source", e.target.value)}
              className="console-input"
            >
              <option value="all">All journal sources</option>
              {data.sources.map((src) => (
                <option key={src} value={src}>
                  {src}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center justify-end gap-2 lg:col-span-3">
            <button
              type="button"
              onClick={handleSaveCurrentFilter}
              disabled={activeFilter === "all" && sourceFilter === "all" && !query.trim()}
              className="btn w-full whitespace-nowrap sm:w-auto"
            >
              <Bookmark className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>Save filter</span>
            </button>
          </div>
        </div>

        {/* Built-in & user-saved filter chips */}
        <div className="flex flex-wrap items-center gap-2 border-t border-rule pt-3">
          {BUILTIN_FILTERS.map((f) => {
            const active = activeFilter === f.id;
            return (
              <button
                key={f.id}
                type="button"
                onClick={() => updateParam("filter", f.id)}
                aria-pressed={active}
                className={`min-h-[2rem] rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] font-medium transition-colors duration-[var(--dur-micro)] ${
                  active
                    ? "border-accent bg-accent-soft text-accent"
                    : "border-rule bg-paper-3 text-ink-2 hover:border-rule-2 hover:text-ink"
                }`}
              >
                {f.label}
              </button>
            );
          })}

          {savedLedgerFilters.map((sf) => (
            <button
              key={sf.id}
              type="button"
              onClick={() => {
                const next = new URLSearchParams();
                if (sf.filter !== "all") next.set("filter", sf.filter);
                if (sf.source !== "all") next.set("source", sf.source);
                if (sf.query) next.set("q", sf.query);
                setSearchParams(next, { replace: true });
              }}
              className="inline-flex min-h-[2rem] items-center gap-1 rounded-[var(--radius-chip)] border border-cool bg-cool-soft px-2.5 py-1 text-[var(--text-xs)] font-medium text-cool"
            >
              <Bookmark className="h-3 w-3 shrink-0" aria-hidden="true" />
              <span>{sf.label}</span>
            </button>
          ))}

          <span className="ml-auto text-[var(--text-xs)] text-muted">
            <strong className="num text-ink">
              {data.filteredCount.toLocaleString()}
            </strong>{" "}
            of <span className="num">{data.totalCount.toLocaleString()}</span> entries
          </span>
        </div>
      </section>

      {/* Split Workspace: Virtualised Ledger (7 cols) + Evidence Viewer (5 cols) */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* Virtualised Ledger Panel */}
        <section
          className="console-panel flex flex-col overflow-hidden xl:col-span-7"
          aria-label="Virtualised ledger entries"
        >
          {/* Pinned rows tray */}
          {pinnedRows.length > 0 && (
            <div className="border-b border-rule bg-accent-soft px-4 py-2.5">
              <p className="text-[var(--text-xs)] font-medium text-accent">
                Pinned entries ({pinnedRows.length})
              </p>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {pinnedRows.map((row) => (
                  <button
                    key={row.entryNumber}
                    type="button"
                    onClick={() => updateParam("entry", row.entryNumber)}
                    className="citation-chip"
                  >
                    <Pin className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span>{row.entryNumber}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Sticky table header */}
          <div className="hidden grid-cols-[10.5rem_6.25rem_minmax(0,1fr)_7.25rem_4.5rem] items-center gap-2 border-b border-rule bg-paper-3 px-4 py-2.5 text-[var(--text-xs)] font-medium text-muted sm:grid">
            <span>Entry number</span>
            <span>Date</span>
            <span>Source and memo</span>
            <span className="text-right">Amount</span>
            <span className="text-right">Actions</span>
          </div>

          {rows.length === 0 ? (
            <div className="p-8 text-center">
              <p className="text-[var(--text-sm)] font-medium text-ink">
                No ledger entries match this filter
              </p>
              <p className="mt-1 text-[var(--text-xs)] text-muted">
                Clear your search or switch back to All entries.
              </p>
            </div>
          ) : (
            <div className="h-[34rem]">
              <Virtuoso
                data={rows}
                itemContent={(_index, row) => {
                  const isSelected = selectedEntry?.entryNumber === row.entryNumber;
                  const isPinned = pinnedEntries.includes(row.entryNumber);
                  const padY = density === "compact" ? "py-2" : "py-3";
                  return (
                    <div
                      className={`border-b border-rule px-4 ${padY} transition-colors duration-[var(--dur-micro)] ${
                        isSelected
                          ? "bg-accent-soft"
                          : "bg-paper-2 hover:bg-paper-3"
                      }`}
                    >
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-[10.5rem_6.25rem_minmax(0,1fr)_7.25rem_4.5rem] sm:items-center">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <button
                            type="button"
                            onClick={() => updateParam("entry", row.entryNumber)}
                            className="measured min-h-[2rem] truncate text-left text-[var(--text-xs)] font-medium text-cool hover:text-accent"
                          >
                            {row.entryNumber}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleCopy(row.entryNumber)}
                            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[var(--radius-chip)] border border-transparent text-muted hover:border-rule hover:bg-paper-3 hover:text-ink"
                            aria-label={`Copy ${row.entryNumber}`}
                            title="Copy Entry number"
                          >
                            {copiedId === row.entryNumber ? (
                              <Check className="h-3.5 w-3.5 text-ok" />
                            ) : (
                              <Copy className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>

                        <span className="measured text-[var(--text-xs)] text-ink-2">
                          {row.date}
                        </span>

                        <div className="min-w-0">
                          <p className="truncate text-[var(--text-xs)] font-medium text-ink">
                            {row.source}
                          </p>
                          <p className="truncate text-[var(--text-xs)] text-muted">
                            {row.memo || row.account}
                          </p>
                        </div>

                        <span className="num text-[var(--text-xs)] font-medium text-ink sm:text-right">
                          {formatAmount(row.amount)}
                        </span>

                        <div className="flex items-center justify-end gap-1">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              togglePinEntry(row.entryNumber);
                            }}
                            aria-pressed={isPinned}
                            aria-label={isPinned ? `Unpin ${row.entryNumber}` : `Pin ${row.entryNumber}`}
                            className={`inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-chip)] border ${
                              isPinned
                                ? "border-accent bg-accent-soft text-accent"
                                : "border-rule bg-paper-3 text-muted hover:text-ink"
                            }`}
                          >
                            <Pin className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                }}
              />
            </div>
          )}
        </section>

        {/* Split Evidence Viewer Panel */}
        <section
          className="console-panel p-5 space-y-5 xl:col-span-5"
          aria-label="Selected entry and source document"
        >
          {!selectedEntry ? (
            <p className="text-[var(--text-sm)] text-muted">
              Select a ledger entry from the table to inspect its fields and linked documents.
            </p>
          ) : (
            <>
              {/* Selected Ledger Entry Fields */}
              <div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <h2 className="measured text-[var(--text-lg)] text-ink">
                      {selectedEntry.entryNumber}
                    </h2>
                    <button
                      type="button"
                      onClick={() => handleCopy(selectedEntry.entryNumber)}
                      className="btn min-h-[2rem] px-2 text-[var(--text-xs)]"
                      aria-label="Copy selected Entry number"
                    >
                      {copiedId === selectedEntry.entryNumber ? (
                        <Check className="h-3.5 w-3.5 text-ok" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                      <span>{copiedId === selectedEntry.entryNumber ? "Copied" : "Copy ID"}</span>
                    </button>
                  </div>
                  <span className="measured text-[var(--text-xs)] text-muted">
                    {selectedEntry.lineCount} lines
                  </span>
                </div>

                <dl className="mt-3 grid grid-cols-2 gap-2.5 text-[var(--text-xs)]">
                  <div
                    className={`console-well p-2.5 ${
                      activeFactField === "amount" ? "border-accent bg-accent-soft" : ""
                    }`}
                  >
                    <dt className="text-muted">Amount</dt>
                    <dd className="num mt-0.5 text-[var(--text-sm)] font-medium text-ink">
                      {formatAmount(selectedEntry.amount)}
                    </dd>
                  </div>
                  <div className="console-well p-2.5">
                    <dt className="text-muted">Posting date</dt>
                    <dd className="measured mt-0.5 text-[var(--text-sm)] font-medium text-ink">
                      {selectedEntry.date}
                    </dd>
                  </div>
                  <div className="console-well p-2.5">
                    <dt className="text-muted">Preparer ID</dt>
                    <dd className="mt-0.5">
                      {selectedEntry.preparerId ? (
                        <Link
                          to={`/people/${encodeURIComponent(selectedEntry.preparerId)}`}
                          className="measured font-medium text-cool hover:text-accent"
                        >
                          {selectedEntry.preparerId}
                        </Link>
                      ) : (
                        <span className="text-muted">None</span>
                      )}
                    </dd>
                  </div>
                  <div className="console-well p-2.5">
                    <dt className="text-muted">Approver ID</dt>
                    <dd className="mt-0.5">
                      {selectedEntry.approverId ? (
                        <Link
                          to={`/people/${encodeURIComponent(selectedEntry.approverId)}`}
                          className="measured font-medium text-cool hover:text-accent"
                        >
                          {selectedEntry.approverId}
                        </Link>
                      ) : (
                        <span className="text-muted">None</span>
                      )}
                    </dd>
                  </div>
                  <div
                    className={`console-well col-span-2 p-2.5 ${
                      activeFactField === "account" ? "border-accent bg-accent-soft" : ""
                    }`}
                  >
                    <dt className="text-muted">Account</dt>
                    <dd className="mt-0.5 text-ink">{selectedEntry.account}</dd>
                  </div>
                  <div
                    className={`console-well col-span-2 p-2.5 ${
                      activeFactField === "memo" ? "border-accent bg-accent-soft" : ""
                    }`}
                  >
                    <dt className="text-muted">Memo</dt>
                    <dd className="mt-0.5 text-ink">{selectedEntry.memo || "None"}</dd>
                  </div>
                </dl>
              </div>

              {/* Linked Document Viewer */}
              <div className="border-t border-rule pt-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3>Source document</h3>
                  {activeDoc?.isFixture && <FixtureTag />}
                </div>

                {!activeDoc ? (
                  <div className="console-well p-4 space-y-3">
                    <p className="text-[var(--text-sm)] font-medium text-ink">
                      No PBC document received for {selectedEntry.entryNumber}
                    </p>
                    <p className="text-[var(--text-xs)] text-ink-2">
                      Documents are metered (1 unit per Entry number). Queue this entry in the Request Planner or inspect a synthetic fixture document below.
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={isSelectedQueued}
                        onClick={() =>
                          addToRequestQueue({
                            id: `rq-${selectedEntry.entryNumber}`,
                            entryNumber: selectedEntry.entryNumber,
                            personId: selectedEntry.preparerId || undefined,
                            rationale: `Queued from Ledger Explorer (${selectedEntry.source}, ${selectedEntry.date}).`,
                            expectedGain: 0.25,
                            status: isSelectedCached ? "cached" : "queued",
                          })
                        }
                        className="btn btn-primary whitespace-nowrap"
                      >
                        <PlusCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>
                          {isSelectedQueued
                            ? "Queued in Request Planner"
                            : isSelectedCached
                              ? "Already cached (0 units)"
                              : "Add to Request Planner (1 unit)"}
                        </span>
                      </button>

                      <button
                        type="button"
                        onClick={() => setShowFixtureDoc(true)}
                        className="btn whitespace-nowrap"
                      >
                        <FlaskConical className="h-4 w-4 shrink-0" aria-hidden="true" />
                        <span>Load sample fixture</span>
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        {fixtureDocs.map((d, idx) => (
                          <button
                            key={d.id}
                            type="button"
                            onClick={() => setFixtureDocIdx(idx)}
                            className={`min-h-[2rem] rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] font-medium ${
                              fixtureDocIdx === idx
                                ? "border-accent bg-accent-soft text-accent"
                                : "border-rule bg-paper-3 text-muted hover:text-ink"
                            }`}
                          >
                            {d.id} ({d.kind.toUpperCase()})
                          </button>
                        ))}
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          setShowFixtureDoc(false);
                          setActiveFactField(null);
                        }}
                        className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
                      >
                        Close fixture
                      </button>
                    </div>

                    {/* Checksum bar */}
                    <div className="console-well px-3 py-2 text-[var(--text-xs)]">
                      <span className="text-muted">X-Content-SHA256: </span>
                      <span className="measured break-all text-ink">
                        {activeDoc.sha256}
                      </span>
                    </div>

                    {/* Document body by kind */}
                    {activeDoc.kind === "html" && activeDoc.htmlPreview && (
                      <iframe
                        title={activeDoc.title ?? activeDoc.id}
                        sandbox=""
                        srcDoc={activeDoc.htmlPreview}
                        className="h-36 w-full rounded-[var(--radius-pill)] border border-rule bg-paper"
                      />
                    )}

                    {activeDoc.kind === "csv" && activeDoc.csvRows && (
                      <div className="overflow-x-auto rounded-[var(--radius-pill)] border border-rule bg-paper-3">
                        <table className="w-full border-collapse text-left text-[var(--text-xs)]">
                          <thead>
                            <tr className="border-b border-rule">
                              {activeDoc.csvRows[0]?.map((h) => (
                                <th key={h} className="px-2.5 py-2 font-medium text-muted">
                                  {h}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {activeDoc.csvRows.slice(1).map((r, ri) => (
                              <tr key={ri} className="border-b border-rule last:border-b-0">
                                {r.map((cell, ci) => (
                                  <td key={ci} className="px-2.5 py-2 text-ink">
                                    {cell}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {/* Bidirectional extracted facts */}
                    <div className="space-y-2">
                      <p className="text-[var(--text-xs)] font-medium text-muted">
                        Extracted facts (click to highlight linked ledger field)
                      </p>
                      {activeDoc.facts.map((fact) => {
                        const isContradiction = fact.relation === "contradiction";
                        const isLinked =
                          activeFactField !== null &&
                          fact.ledgerField === activeFactField;
                        return (
                          <div
                            key={fact.id}
                            className={`rounded-[var(--radius-pill)] border p-3 transition-colors duration-[var(--dur-micro)] ${
                              isLinked
                                ? "border-accent bg-accent-soft"
                                : isContradiction
                                  ? "border-bad bg-bad-soft"
                                  : "border-cool bg-cool-soft"
                            }`}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span
                                className={`text-[var(--text-xs)] font-medium ${
                                  isContradiction ? "text-bad" : "text-cool"
                                }`}
                              >
                                {isContradiction ? "Proven contradiction" : "Verified match"}:{" "}
                                {fact.label}
                              </span>
                              {fact.ledgerField && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    setActiveFactField(
                                      isLinked ? null : (fact.ledgerField ?? null),
                                    )
                                  }
                                  className="btn min-h-[2rem] px-2 text-[var(--text-xs)] whitespace-nowrap"
                                >
                                  {isLinked ? "Linked" : "Highlight field"}
                                </button>
                              )}
                            </div>
                            <p className="measured mt-1 text-[var(--text-xs)] text-ink">
                              {fact.value}
                            </p>
                            {fact.ledgerValue && (
                              <p className="mt-0.5 text-[var(--text-xs)] text-muted">
                                Ledger: {fact.ledgerValue}
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>

                    {/* Raw extraction collapsible well */}
                    <div className="console-well p-3">
                      <button
                        type="button"
                        onClick={() => setShowRawExtraction(!showRawExtraction)}
                        aria-expanded={showRawExtraction}
                        className="inline-flex min-h-[2rem] items-center gap-1.5 text-[var(--text-xs)] font-medium text-ink-2 hover:text-ink"
                      >
                        {showRawExtraction ? (
                          <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Raw extraction JSON</span>
                      </button>
                      {showRawExtraction && (
                        <pre className="measured mt-2 overflow-x-auto text-[var(--text-xs)] text-muted">
                          {JSON.stringify(activeDoc.facts, null, 2)}
                        </pre>
                      )}
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
