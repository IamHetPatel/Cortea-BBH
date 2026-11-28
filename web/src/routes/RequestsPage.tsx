import { useQuery } from "@tanstack/react-query";
import { engineApi } from "@/api/engine";
import { useUiStore } from "@/store/uiStore";

export function RequestsPage() {
  const { trayEntries, toggleTrayEntry, openEntry } = useUiStore();

  const { data: summary } = useQuery({
    queryKey: ["engine-summary"],
    queryFn: engineApi.getSummary,
  });

  const { data: planData, isLoading } = useQuery({
    queryKey: ["engine-plan"],
    queryFn: () => engineApi.getPlan(25),
  });

  const items = planData?.plan ?? [];

  return (
    <div className="mx-auto max-w-5xl px-5 py-8 sm:px-10 space-y-6 pb-28">
      <div className="space-y-1">
        <h1 className="editorial-headline text-ink">Document Requests</h1>
        <p className="text-[var(--text-sm)] text-muted">
          Ranked next-best PBC requests from <span className="measured text-ink-2">engine.planner</span>. Select up to 3 Entry numbers to batch in the Request tray. Units spent:{" "}
          <strong className="num text-ink">{(summary?.units_spent ?? 0).toLocaleString()}</strong>.
        </p>
      </div>

      <section className="console-panel overflow-hidden" aria-label="Planned PBC requests">
        {isLoading ? (
          <div className="p-6 space-y-3">
            <div className="skeleton-block h-16 w-full" />
            <div className="skeleton-block h-16 w-full" />
            <div className="skeleton-block h-16 w-full" />
          </div>
        ) : items.length === 0 ? (
          <div className="p-10 text-center text-[var(--text-sm)] text-muted">
            No planned requests available. Run <span className="measured">engine.detect_free</span> first.
          </div>
        ) : (
          <div className="divide-y divide-rule">
            {items.map((item) => {
              const selected = trayEntries.includes(item.entry_number);
              const atCap = !selected && trayEntries.length >= 3;
              return (
                <div
                  key={item.entry_number}
                  className={`flex flex-wrap items-start justify-between gap-4 px-5 py-4 transition-colors ${
                    selected ? "bg-accent-soft" : "hover:bg-paper-3"
                  }`}
                >
                  <div className="flex items-start gap-3.5 min-w-0 flex-1">
                    <input
                      type="checkbox"
                      checked={selected}
                      disabled={atCap}
                      onChange={() => toggleTrayEntry(item.entry_number)}
                      aria-label={`Select ${item.entry_number}`}
                      className="mt-1 h-4 w-4 shrink-0 cursor-pointer"
                    />
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => openEntry(item.entry_number)}
                          className="measured min-h-[2rem] whitespace-nowrap text-left text-[var(--text-sm)] font-medium text-cool hover:text-accent"
                        >
                          {item.entry_number}
                        </button>
                        {item.slot && (
                          <span className="rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2 py-0.5 text-[var(--text-xs)] font-medium text-ink-2">
                            {item.slot}
                          </span>
                        )}
                        {item.entry_type && (
                          <span className="text-[var(--text-xs)] text-muted">
                            {item.entry_type}
                          </span>
                        )}
                      </div>
                      <p className="text-[var(--text-xs)] text-ink-2 leading-relaxed">
                        {item.reason || "Recommended by request planner."}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-4 text-[var(--text-xs)] shrink-0">
                    {item.score !== undefined && item.score !== null && (
                      <span className="text-muted">
                        Priority{" "}
                        <strong className="num text-ink">
                          {Math.round(Math.min(1, item.score) * 100)}%
                        </strong>
                      </span>
                    )}
                    <span className="font-medium text-ink-2">1 unit</span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
