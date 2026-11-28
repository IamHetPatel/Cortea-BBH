import { useMemo, useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw, Search } from "lucide-react";
import { engineApi } from "@/api/engine";
import { HypothesisSidebar } from "@/components/HypothesisSidebar";
import { MonthlyVolumeLine } from "@/components/MonthlyVolumeLine";
import { ProofSlots } from "@/components/ProofSlots";

const STATUS_TABS = [
  { id: "all", label: "All" },
  { id: "open", label: "Open" },
  { id: "accusable", label: "Accusable" },
  { id: "vetoed", label: "Vetoed" },
  { id: "accused", label: "Accused" },
];

export function CasePage() {
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const {
    data: summary,
    isLoading: sumLoading,
    isError: sumError,
    error: sumErrObj,
    refetch,
  } = useQuery({
    queryKey: ["engine-summary"],
    queryFn: engineApi.getSummary,
  });

  const { data: volume } = useQuery({
    queryKey: ["engine-volume"],
    queryFn: engineApi.getMonthlyVolume,
  });

  const { data: hypsData, isLoading: hypsLoading } = useQuery({
    queryKey: ["engine-hypotheses", statusFilter],
    queryFn: () => engineApi.getHypotheses({ status: statusFilter, limit: 150 }),
  });

  const filtered = useMemo(() => {
    const items = hypsData?.hypotheses ?? [];
    const q = search.trim().toLowerCase();
    if (!q) return items;
    return items.filter((h) =>
      `${h.person?.name ?? ""} ${h.person?.id ?? ""} ${h.act} ${h.party} ${h.status}`
        .toLowerCase()
        .includes(q),
    );
  }, [hypsData, search]);

  if (sumLoading) {
    return (
      <div className="px-5 py-8 sm:px-10 space-y-6" aria-busy="true">
        <div className="skeleton-block h-14 w-80" />
        <div className="skeleton-block h-64 w-full" />
      </div>
    );
  }

  if (sumError || !summary) {
    return (
      <div className="px-5 py-8 sm:px-10">
        <div className="console-panel border-bad p-6" role="alert">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" aria-hidden="true" />
            <div>
              <h2>Engine API unavailable</h2>
              <p className="mt-1 text-[var(--text-sm)] text-ink-2">
                {sumErrObj instanceof Error
                  ? sumErrObj.message
                  : "Start `python3 -m engine.api practice --port 8800` and retry."}
              </p>
              <button type="button" onClick={() => refetch()} className="btn btn-primary mt-4 text-xs">
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Retry</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`grid grid-cols-1 ${
        selectedId !== null ? "lg:grid-cols-[minmax(0,1fr)_25rem]" : ""
      }`}
    >
      <div className="min-w-0 px-5 py-8 sm:px-10 space-y-8 pb-24">
        {/* Hero: Editorial serif headline + real 13-month posting volume */}
        <section className="grid grid-cols-1 gap-8 md:grid-cols-12 md:items-center">
          <div className="space-y-2.5 md:col-span-5">
            <h1 className="editorial-headline text-ink">
              <span className="ac-reveal-line">Where the</span>
              <span className="ac-reveal-line ac-reveal-line--2">investigation stands</span>
            </h1>
            <p className="text-[var(--text-xs)] text-muted">
              <span className="num text-ink-2">{summary.entries.toLocaleString()}</span> entries,{" "}
              <span className="num text-ink-2">{summary.persons.toLocaleString()}</span> staff,{" "}
              <span className="num text-ink-2">{summary.documents_held.toLocaleString()}</span> documents held.
            </p>
          </div>
          <div className="md:col-span-7">
            <MonthlyVolumeLine data={volume?.monthly ?? []} />
          </div>
        </section>

        {/* Ranked Hypotheses */}
        <section className="space-y-3" aria-labelledby="leads-heading">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-baseline gap-2">
              <h2 id="leads-heading" className="text-[var(--text-md)] font-medium text-ink">
                Ranked hypotheses
              </h2>
              <span className="text-[var(--text-xs)] text-muted">
                ({filtered.length} of {summary.hypotheses.total})
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="flex flex-wrap items-center gap-1">
                {STATUS_TABS.map((t) => {
                  const active = statusFilter === t.id;
                  return (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setStatusFilter(t.id)}
                      aria-pressed={active}
                      className={`min-h-[2rem] rounded-[var(--radius-chip)] px-2.5 py-1 text-[var(--text-xs)] font-medium whitespace-nowrap ${
                        active
                          ? "bg-ink text-paper-2"
                          : "text-muted hover:bg-paper-3 hover:text-ink"
                      }`}
                    >
                      {t.label}
                    </button>
                  );
                })}
              </div>

              <div className="relative w-48">
                <label htmlFor="hyp-search" className="visually-hidden">
                  Filter hypotheses
                </label>
                <Search
                  className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted"
                  aria-hidden="true"
                />
                <input
                  id="hyp-search"
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter person or party…"
                  className="console-input min-h-[2rem] py-1 pl-8 text-[var(--text-xs)]"
                />
              </div>
            </div>
          </div>

          {/* Column labels */}
          <div className="hidden grid-cols-[2.25rem_minmax(0,1.2fr)_minmax(0,1.1fr)_7.5rem_6.5rem] items-center gap-3 px-4 text-[var(--text-xs)] font-medium text-muted md:grid">
            <span>#</span>
            <span>Person / Party</span>
            <span>Scheme</span>
            <span>Proof slots</span>
            <span className="text-right">Score</span>
          </div>

          {hypsLoading ? (
            <div className="space-y-2.5">
              <div className="skeleton-block h-16 w-full" />
              <div className="skeleton-block h-16 w-full" />
              <div className="skeleton-block h-16 w-full" />
            </div>
          ) : filtered.length === 0 ? (
            <div className="console-panel p-8 text-center text-[var(--text-sm)] text-muted">
              No hypotheses match this filter.
            </div>
          ) : (
            <div className="space-y-2">
              {filtered.slice(0, 40).map((hyp, idx) => {
                const active = selectedId === hyp.id;
                const displayName = hyp.person?.name || hyp.party || `Hypothesis #${hyp.id}`;
                const subId = hyp.person?.id || `H-${hyp.id}`;
                return (
                  <div
                    key={hyp.id}
                    style={{ "--row-idx": Math.min(idx, 8) } as CSSProperties}
                    onClick={() => setSelectedId(hyp.id)}
                    className={`lead-row ac-row-enter cursor-pointer px-4 py-3 ${
                      active ? "lead-row--active" : ""
                    }`}
                  >
                    <div className="grid grid-cols-1 gap-2 md:grid-cols-[2.25rem_minmax(0,1.2fr)_minmax(0,1.1fr)_7.5rem_6.5rem] md:items-center md:gap-3">
                      <span className="hidden text-[var(--text-xs)] font-medium text-muted md:inline">
                        {hyp.rank ?? idx + 1}.
                      </span>

                      <div className="min-w-0">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedId(hyp.id);
                          }}
                          className="min-h-[2rem] truncate text-left text-[var(--text-sm)] font-medium text-ink hover:text-accent"
                        >
                          {displayName}
                        </button>
                        <p className="measured text-[var(--text-xs)] text-muted truncate">
                          {subId}
                          {hyp.person?.title ? ` / ${hyp.person.title}` : ""}
                        </p>
                      </div>

                      <div className="min-w-0 text-[var(--text-xs)]">
                        <p className="truncate font-medium text-ink">
                          {hyp.act}{hyp.party ? ` / ${hyp.party}` : ""}
                        </p>
                        <p className="text-muted">
                          {hyp.status}
                          {hyp.next_empty_slot ? ` (next: ${hyp.next_empty_slot})` : ""}
                        </p>
                      </div>

                      <div>
                        <ProofSlots slots={hyp.slots} vetoes={hyp.vetoes} />
                      </div>

                      <div className="text-left md:text-right">
                        <p className="measured text-[var(--text-xs)] font-medium text-ink">
                          {hyp.score_db.toFixed(1)} dB
                        </p>
                        <p className="measured text-[var(--text-xs)] text-muted">
                          {Math.round(hyp.probability * 100)}%
                        </p>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {selectedId !== null && (
        <HypothesisSidebar
          hypothesisId={selectedId}
          onClose={() => setSelectedId(null)}
        />
      )}
    </div>
  );
}
