import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Check, Send, X } from "lucide-react";
import { getAdapter } from "@/api/client";
import { RecommendedRequest } from "@/components/RecommendedRequest";
import { useWorkspaceStore } from "@/store/workspaceStore";

export function RequestTray({
  selectedEntries,
  totalLedgerEntries,
  onToggleEntry,
  onClear,
}: {
  selectedEntries: string[];
  totalLedgerEntries: number;
  /** Adds an entry when it is not selected, removes it when it is (the caller caps the batch at 3). */
  onToggleEntry: (entryId: string) => void;
  onClear: () => void;
}) {
  const { mode, cachedEntryIds, updateRequestStatus, addToRequestQueue } =
    useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const queryClient = useQueryClient();
  const [pending, setPending] = useState(false);
  const [doneMsg, setDoneMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  if (selectedEntries.length === 0) return null;

  const capped = selectedEntries.slice(0, 3);
  const cachedCount = capped.filter((id) => cachedEntryIds.includes(id)).length;
  const spendUnits = capped.length - cachedCount;
  const ratioPct = Math.max(0.4, (capped.length / Math.max(1, totalLedgerEntries)) * 100);

  async function handleRequest() {
    setPending(true);
    setDoneMsg(null);
    setErrorMsg(null);
    const key = `tray-${dataset}-${capped.join("-")}-${Date.now()}`;
    for (const id of capped) {
      addToRequestQueue({
        id: `rq-${id}`,
        entryNumber: id,
        rationale: "Selected in bottom Request tray.",
        expectedGain: 0.35,
        status: cachedEntryIds.includes(id) ? "cached" : "queued",
      });
    }
    try {
      const res = await adapter.requestPbcBatch(dataset, capped, key);
      updateRequestStatus(capped, "received", key);
      setDoneMsg(
        res.dryRun
          ? `Fixture dry-run complete (0 units spent, nothing sent).`
          : `Requested ${res.requested.length} entries (${res.unitsSpent} units), ${res.skippedCached.length} already held.`,
      );
      if (!res.dryRun) await queryClient.invalidateQueries();
      setTimeout(() => {
        onClear();
        setDoneMsg(null);
      }, 1500);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Request failed.");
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
              {capped.length} selected:
            </span>
            {capped.map((entryId) => (
              <label
                key={entryId}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2 py-1 text-[var(--text-xs)]"
              >
                <input
                  type="checkbox"
                  checked
                  onChange={() => onToggleEntry(entryId)}
                  className="h-3.5 w-3.5"
                />
                <span className="measured text-ink">{entryId}</span>
              </label>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="text-right text-[var(--text-xs)]">
              <p className="font-medium text-ink">
                Spends <span className="num">{spendUnits}</span>{" "}
                {spendUnits === 1 ? "unit" : "units"}, {cachedCount} cached, free
              </p>
              <p className="text-muted">
                vs requesting all <span className="num">{totalLedgerEntries.toLocaleString()}</span> entries
              </p>
            </div>

            <button
              type="button"
              disabled={pending}
              onClick={handleRequest}
              className="btn btn-primary whitespace-nowrap"
            >
              {doneMsg ? (
                <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
              ) : (
                <Send className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              )}
              <span>
                {doneMsg
                  ? "Done"
                  : mode === "fixture"
                    ? `Request documents (${spendUnits} units, dry-run)`
                    : `Request documents (${spendUnits} units)`}
              </span>
            </button>

            <button
              type="button"
              onClick={onClear}
              className="btn min-h-[2rem] px-2"
              aria-label="Clear request tray"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {mode !== "fixture" && !doneMsg && (
          <RecommendedRequest
            variant="inline"
            selected={capped}
            onSelect={(id) => {
              if (!capped.includes(id)) onToggleEntry(id);
            }}
          />
        )}

        {errorMsg && (
          <p role="alert" className="text-[var(--text-xs)] text-bad">
            {errorMsg}
          </p>
        )}
        {doneMsg && !errorMsg && <p className="text-[var(--text-xs)] text-ok">{doneMsg}</p>}

        {/* Hairline "N of total" ratio bar */}
        <div className="flex items-center gap-2.5 text-[var(--text-xs)] text-muted">
          <div className="h-1 flex-1 overflow-hidden rounded-full bg-paper-3">
            <div
              className="h-full bg-ink"
              style={{ width: `${Math.min(100, ratioPct)}%` }}
            />
          </div>
          <span className="measured shrink-0">
            {capped.length} of {totalLedgerEntries.toLocaleString()}
          </span>
        </div>
      </div>
    </div>
  );
}
