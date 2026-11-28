import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Send, X } from "lucide-react";
import { engineApi } from "@/api/engine";
import { useUiStore } from "@/store/uiStore";

export function RequestTray({ totalEntries }: { totalEntries: number }) {
  const queryClient = useQueryClient();
  const { trayEntries, toggleTrayEntry, clearTray } = useUiStore();

  const [pending, setPending] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  if (trayEntries.length === 0) return null;

  const ratioPct = Math.max(0.5, (trayEntries.length / Math.max(1, totalEntries)) * 100);

  async function handleRequest() {
    setPending(true);
    setFeedback(null);
    try {
      const res = await engineApi.requestPbc(trayEntries);
      queryClient.invalidateQueries({ queryKey: ["engine-summary"] });
      queryClient.invalidateQueries({ queryKey: ["engine-plan"] });
      queryClient.invalidateQueries({ queryKey: ["engine-hypotheses"] });
      queryClient.invalidateQueries({ queryKey: ["hypothesis-detail"] });
      queryClient.invalidateQueries({ queryKey: ["entry-detail"] });
      setFeedback(
        `Done: ${res.requested.length} requested (${res.units_spent} units), ${res.skipped_cached.length} cached free.`,
      );
      setTimeout(() => {
        clearTray();
        setFeedback(null);
      }, 2000);
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Request failed.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div
      role="region"
      aria-label="Document request tray"
      className="ac-tray-enter fixed bottom-4 left-1/2 z-[var(--z-sticky)] w-[calc(100%-2rem)] max-w-4xl -translate-x-1/2"
    >
      <div className="overlay-surface px-5 py-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <span className="text-[var(--text-xs)] font-medium text-ink">
              {trayEntries.length} selected:
            </span>
            {trayEntries.map((entryId) => (
              <label
                key={entryId}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2 py-1 text-[var(--text-xs)]"
              >
                <input
                  type="checkbox"
                  checked
                  onChange={() => toggleTrayEntry(entryId)}
                  className="h-3.5 w-3.5"
                />
                <span className="measured text-ink">{entryId}</span>
              </label>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="text-right text-[var(--text-xs)]">
              <p className="font-medium text-ink">
                Up to {trayEntries.length} {trayEntries.length === 1 ? "unit" : "units"} (cached free)
              </p>
              <p className="text-muted">
                vs all {totalEntries.toLocaleString()} entries
              </p>
            </div>

            <button
              type="button"
              disabled={pending}
              onClick={handleRequest}
              className="btn btn-primary text-xs whitespace-nowrap"
            >
              <Send className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{pending ? "Requesting…" : `Request documents (${trayEntries.length})`}</span>
            </button>

            <button
              type="button"
              onClick={clearTray}
              className="btn min-h-[2rem] px-2"
              aria-label="Clear request tray"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="h-1 flex-1 overflow-hidden rounded-full bg-paper-3">
            <div
              className="h-full bg-ink transition-transform duration-300"
              style={{ width: `${ratioPct}%` }}
            />
          </div>
          <span className="measured text-[var(--text-xs)] text-muted whitespace-nowrap">
            {trayEntries.length} of {totalEntries.toLocaleString()}
          </span>
        </div>

        {feedback && (
          <p className="text-[var(--text-xs)] font-medium text-ink-2">{feedback}</p>
        )}
      </div>
    </div>
  );
}
