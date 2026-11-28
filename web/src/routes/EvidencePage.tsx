import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { engineApi } from "@/api/engine";
import { useUiStore } from "@/store/uiStore";

const FILTERS = [
  { id: "all", label: "All" },
  { id: "post-2025", label: "Post-2025" },
  { id: "self-approved", label: "Self-approved" },
  { id: "no-approver", label: "No approver" },
  { id: "general-journal", label: "General" },
];

function formatMoney(v: number): string {
  return `$${v.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function EvidencePage() {
  const { openEntry, trayEntries, toggleTrayEntry } = useUiStore();
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState("all");
  const [source, setSource] = useState("all");
  const [query, setQuery] = useState("");

  const { data, isLoading } = useQuery({
    queryKey: ["engine-entries", page, filter, source, query],
    queryFn: () =>
      engineApi.getEntries({ page, limit: 100, filter, source, q: query }),
  });

  const rows = data?.rows ?? [];
  const totalPages = data ? Math.max(1, Math.ceil(data.filtered / data.limit)) : 1;

  return (
    <div className="mx-auto max-w-6xl px-5 py-8 sm:px-10 space-y-6 pb-24">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="editorial-headline text-ink">General Ledger</h1>
          <p className="text-[var(--text-sm)] text-muted">
            {data ? (
              <>
                <span className="num text-ink-2">{data.filtered.toLocaleString()}</span> of{" "}
                <span className="num">{data.total.toLocaleString()}</span> entries (server-paged). Click any entry to inspect lines and documents.
              </>
            ) : (
              "Loading ledger…"
            )}
          </p>
        </div>
      </div>

      <section className="console-panel overflow-hidden" aria-label="Ledger entries">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule px-5 py-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {FILTERS.map((f) => {
              const active = filter === f.id;
              return (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => {
                    setFilter(f.id);
                    setPage(1);
                  }}
                  aria-pressed={active}
                  className={`min-h-[2rem] rounded-[var(--radius-chip)] px-2.5 py-1 text-[var(--text-xs)] font-medium whitespace-nowrap ${
                    active
                      ? "bg-ink text-paper-2"
                      : "text-muted hover:bg-paper-3 hover:text-ink"
                  }`}
                >
                  {f.label}
                </button>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-56">
              <label htmlFor="ledger-search" className="visually-hidden">
                Search ledger
              </label>
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                aria-hidden="true"
              />
              <input
                id="ledger-search"
                type="search"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setPage(1);
                }}
                placeholder="Search ID, party, memo…"
                className="console-input min-h-[2rem] py-1 pl-8 text-[var(--text-xs)]"
              />
            </div>

            <label htmlFor="ledger-source" className="visually-hidden">
              Source
            </label>
            <select
              id="ledger-source"
              value={source}
              onChange={(e) => {
                setSource(e.target.value);
                setPage(1);
              }}
              className="console-input min-h-[2rem] w-40 py-1 text-[var(--text-xs)]"
            >
              <option value="all">All sources</option>
              {(data?.sources ?? []).map((src) => (
                <option key={src} value={src}>
                  {src}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="hidden grid-cols-[2rem_10rem_6.5rem_8.5rem_minmax(0,1fr)_7.5rem] items-center gap-3 border-b border-rule bg-paper-3 px-5 py-2.5 text-[var(--text-xs)] font-medium text-muted md:grid">
          <span className="visually-hidden">Select</span>
          <span>Entry</span>
          <span>Date</span>
          <span>Source</span>
          <span>Memo / Party</span>
          <span className="text-right">Amount</span>
        </div>

        {isLoading ? (
          <div className="p-6 space-y-2.5">
            <div className="skeleton-block h-10 w-full" />
            <div className="skeleton-block h-10 w-full" />
            <div className="skeleton-block h-10 w-full" />
          </div>
        ) : rows.length === 0 ? (
          <div className="p-10 text-center text-[var(--text-sm)] text-muted">
            No entries match the current filters.
          </div>
        ) : (
          <div className="divide-y divide-rule">
            {rows.map((row) => {
              const checked = trayEntries.includes(row.entry_number);
              return (
                <div
                  key={row.entry_number}
                  onClick={() => openEntry(row.entry_number)}
                  className="cursor-pointer px-5 py-3 transition-colors hover:bg-paper-3"
                >
                  <div className="grid grid-cols-1 gap-1.5 md:grid-cols-[2rem_10rem_6.5rem_8.5rem_minmax(0,1fr)_7.5rem] md:items-center md:gap-3">
                    <div onClick={(e) => e.stopPropagation()}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleTrayEntry(row.entry_number)}
                        aria-label={`Select ${row.entry_number}`}
                        className="h-4 w-4 cursor-pointer"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        openEntry(row.entry_number);
                      }}
                      className="measured min-h-[2rem] truncate text-left text-[var(--text-xs)] font-medium text-cool hover:text-accent"
                    >
                      {row.entry_number}
                    </button>
                    <span className="measured text-[var(--text-xs)] text-ink-2">
                      {row.posting_date}
                    </span>
                    <span className="truncate text-[var(--text-xs)] font-medium text-ink">
                      {row.source}
                    </span>
                    <span className="truncate text-[var(--text-xs)] text-muted">
                      {row.memo || row.party_name || row.account}
                    </span>
                    <span className="num text-[var(--text-xs)] font-medium text-ink md:text-right">
                      {formatMoney(row.amount)}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Pagination footer */}
        <div className="flex items-center justify-between gap-3 border-t border-rule bg-paper-2 px-5 py-3 text-[var(--text-xs)]">
          <span className="text-muted">
            Page <strong className="num text-ink">{page}</strong> of{" "}
            <strong className="num text-ink">{totalPages.toLocaleString()}</strong>
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="btn min-h-[2rem] px-2.5 text-xs whitespace-nowrap"
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Prev</span>
            </button>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="btn min-h-[2rem] px-2.5 text-xs whitespace-nowrap"
            >
              <span>Next</span>
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
