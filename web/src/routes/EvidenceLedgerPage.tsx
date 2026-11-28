import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Virtuoso } from "react-virtuoso";
import {
  AlertTriangle,
  ChevronRight,
  Pin,
  RefreshCw,
  Search,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { LedgerRowSummary } from "@/api/types";
import { EntryInspectorDrawer } from "@/components/EntryInspectorDrawer";
import { useWorkspaceStore } from "@/store/workspaceStore";

const FILTERS = [
  { id: "all", label: "All entries" },
  { id: "post-2025", label: "Post-2025" },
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
  const { mode, pinnedEntries, setMode } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [searchParams, setSearchParams] = useSearchParams();
  const activeFilter = searchParams.get("filter") ?? "all";
  const query = searchParams.get("q") ?? "";
  const sourceFilter = searchParams.get("source") ?? "all";
  const openEntryParam = searchParams.get("entry") ?? "";
  const openDocParam = searchParams.get("doc") ?? "";

  const [density, setDensity] = useState<"comfortable" | "compact">("comfortable");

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

  const rows = data?.rows ?? [];

  const inPage = rows.find((r) => r.entryNumber === openEntryParam) ?? null;
  // The live engine pages the ledger server-side: a linked entry may not be on this page, so look it up.
  const { data: openLookup } = useQuery({
    queryKey: ["ledger-entry-lookup", mode, dataset, openEntryParam],
    queryFn: () => adapter.queryLedgerEntries(dataset, { query: openEntryParam }),
    enabled: Boolean(openEntryParam) && !inPage && Boolean(data),
  });

  const activeEntry: LedgerRowSummary | null = useMemo(() => {
    if (!openEntryParam) return null;
    return inPage ?? openLookup?.rows.find((r) => r.entryNumber === openEntryParam) ?? null;
  }, [inPage, openLookup, openEntryParam]);

  if (isLoading) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading General Ledger">
        <div className="skeleton-block h-10 w-56" />
        <div className="console-panel p-6">
          <div className="skeleton-block h-96 w-full" />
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
            <h2>Could not load General Ledger</h2>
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
                  Return to Fixture
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Calm Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1>General Ledger</h1>
          <p className="mt-1 text-[var(--text-sm)] text-muted">
            <span className="num text-ink-2">{data.filteredCount.toLocaleString()}</span> of{" "}
            <span className="num">{data.totalCount.toLocaleString()}</span> entries
            {data.truncated ? ` (first ${rows.length.toLocaleString()} shown; search or filter to narrow)` : ""}. Click any row to inspect fields and source documents.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {pinnedEntries.length > 0 && (
            <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-accent bg-accent-soft px-2.5 py-1 text-[var(--text-xs)] font-medium text-accent">
              <Pin className="h-3 w-3" aria-hidden="true" />
              <span className="num">{pinnedEntries.length}</span> pinned
            </span>
          )}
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
                className={`min-h-[1.875rem] rounded-[var(--radius-chip)] px-2.5 py-1 text-[var(--text-xs)] font-medium ${
                  density === d ? "bg-paper-2 text-ink" : "text-muted hover:text-ink"
                }`}
              >
                {d === "comfortable" ? "Comfortable" : "Compact"}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Single calm table surface with integrated search & filter strip */}
      <section className="console-panel overflow-hidden" aria-label="Virtualised ledger">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule px-5 py-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {FILTERS.map((f) => {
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
                      : "border-transparent text-muted hover:bg-paper-3 hover:text-ink"
                  }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-56">
              <label htmlFor="gl-search" className="visually-hidden">
                Search ledger entries
              </label>
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                aria-hidden="true"
              />
              <input
                id="gl-search"
                type="search"
                value={query}
                onChange={(e) => updateParam("q", e.target.value)}
                placeholder="Search ID, memo, account..."
                className="console-input min-h-[2rem] py-1 pl-8 text-[var(--text-xs)]"
              />
            </div>

            <label htmlFor="gl-source" className="visually-hidden">
              Journal source
            </label>
            <select
              id="gl-source"
              value={sourceFilter}
              onChange={(e) => updateParam("source", e.target.value)}
              className="console-input min-h-[2rem] w-40 py-1 text-[var(--text-xs)]"
            >
              <option value="all">All sources</option>
              {data.sources.map((src) => (
                <option key={src} value={src}>
                  {src}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Sticky header */}
        <div className="hidden grid-cols-[10rem_6.5rem_8.5rem_minmax(0,1fr)_7.5rem_2rem] items-center gap-3 border-b border-rule bg-paper-3 px-5 py-2.5 text-[var(--text-xs)] font-medium text-muted md:grid">
          <span>Entry number</span>
          <span>Date</span>
          <span>Source</span>
          <span>Memo</span>
          <span className="text-right">Amount</span>
          <span aria-label="Open" />
        </div>

        {rows.length === 0 ? (
          <div className="p-10 text-center text-[var(--text-sm)] text-muted">
            No ledger entries match the current filters.
          </div>
        ) : (
          <div className="h-[38rem]">
            <Virtuoso
              data={rows}
              itemContent={(_index, row) => {
                const isPinned = pinnedEntries.includes(row.entryNumber);
                const padY = density === "compact" ? "py-2" : "py-3.5";
                return (
                  <div
                    onClick={() => updateParam("entry", row.entryNumber)}
                    className={`cursor-pointer border-b border-rule px-5 ${padY} transition-colors duration-[var(--dur-micro)] hover:bg-paper-3`}
                  >
                    <div className="grid grid-cols-1 gap-1.5 md:grid-cols-[10rem_6.5rem_8.5rem_minmax(0,1fr)_7.5rem_2rem] md:items-center md:gap-3">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            updateParam("entry", row.entryNumber);
                          }}
                          className="measured min-h-[2rem] truncate text-left text-[var(--text-xs)] font-medium text-cool hover:text-accent"
                        >
                          {row.entryNumber}
                        </button>
                        {isPinned && (
                          <Pin className="h-3 w-3 shrink-0 text-accent" aria-hidden="true" />
                        )}
                      </div>

                      <span className="measured text-[var(--text-xs)] text-ink-2">
                        {row.date}
                      </span>

                      <span className="truncate text-[var(--text-xs)] font-medium text-ink">
                        {row.source}
                      </span>

                      <span className="truncate text-[var(--text-xs)] text-muted">
                        {row.memo || row.account}
                      </span>

                      <span className="num text-[var(--text-xs)] font-medium text-ink md:text-right">
                        {formatAmount(row.amount)}
                      </span>

                      <ChevronRight
                        className="hidden h-4 w-4 text-muted md:block"
                        aria-hidden="true"
                      />
                    </div>
                  </div>
                );
              }}
            />
          </div>
        )}
      </section>

      {/* Progressive-disclosure Entry & Source Document Drawer */}
      <EntryInspectorDrawer
        entry={activeEntry}
        initialDocId={openDocParam || undefined}
        onClose={() => {
          const next = new URLSearchParams(searchParams);
          next.delete("entry");
          next.delete("doc");
          setSearchParams(next, { replace: true });
        }}
      />
    </div>
  );
}
