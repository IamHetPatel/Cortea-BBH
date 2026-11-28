import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Clock,
  FlaskConical,
  Loader2,
  Send,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { RequestQueueItem } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { RecommendedRequest } from "@/components/RecommendedRequest";
import { useWorkspaceStore } from "@/store/workspaceStore";

const MAX_BATCH = 3;

function StatusPill({ status }: { status: RequestQueueItem["status"] }) {
  if (status === "cached") {
    return (
      <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-ok bg-ok-soft px-2 py-1 text-[var(--text-xs)] font-medium text-ok whitespace-nowrap">
        <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>Cached</span>
      </span>
    );
  }
  if (status === "received") {
    return (
      <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-cool bg-cool-soft px-2 py-1 text-[var(--text-xs)] font-medium text-cool whitespace-nowrap">
        <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>Received</span>
      </span>
    );
  }
  if (status === "in_flight") {
    return (
      <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-accent bg-accent-soft px-2 py-1 text-[var(--text-xs)] font-medium text-accent whitespace-nowrap">
        <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" aria-hidden="true" />
        <span>In flight</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-2 py-1 text-[var(--text-xs)] font-medium text-ink-2 whitespace-nowrap">
      <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>Queued</span>
    </span>
  );
}

export function RequestPlannerPage() {
  const {
    mode,
    includeSampleFixture,
    setIncludeSampleFixture,
    requestQueue,
    addToRequestQueue,
    removeFromRequestQueue,
    updateRequestStatus,
    cachedEntryIds,
  } = useWorkspaceStore();

  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);
  const isLive = mode !== "fixture";
  const queryClient = useQueryClient();

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const { data: usage } = useQuery({
    queryKey: ["usage", mode, dataset],
    queryFn: () => adapter.getUsage(dataset),
  });

  // Live engine: the planner's ranked requests (held or already-requested entries are never planned).
  const { data: plan, error: planError } = useQuery({
    queryKey: ["request-plan", mode, dataset],
    queryFn: () => adapter.getRequestPlan(dataset),
    enabled: isLive,
  });

  const allItems: RequestQueueItem[] = useMemo(() => {
    const fixtureItems = includeSampleFixture
      ? adapter.getSampleFixtureQueue().map((item) => ({
          ...item,
          status: cachedEntryIds.includes(item.entryNumber)
            ? ("cached" as const)
            : item.status,
        }))
      : [];
    const planItems = isLive ? (plan?.items ?? []) : [];
    const merged = new Map<string, RequestQueueItem>();
    for (const item of [...requestQueue, ...planItems, ...fixtureItems]) {
      if (!merged.has(item.entryNumber)) merged.set(item.entryNumber, item);
    }
    return Array.from(merged.values()).sort(
      (a, b) => b.expectedGain - a.expectedGain,
    );
  }, [adapter, includeSampleFixture, requestQueue, cachedEntryIds, isLive, plan]);

  function toggleSelect(entryNumber: string, isCached: boolean) {
    if (isCached) return;
    setSelectedIds((prev) => {
      if (prev.includes(entryNumber)) return prev.filter((id) => id !== entryNumber);
      if (prev.length >= MAX_BATCH) return prev;
      return [...prev, entryNumber];
    });
  }

  // The planner's recommendation only selects; the auditor still presses Request batch.
  function selectRecommended(entryNumber: string) {
    if (cachedEntryIds.includes(entryNumber)) return;
    setSelectedIds((prev) => {
      if (prev.includes(entryNumber) || prev.length >= MAX_BATCH) return prev;
      return [...prev, entryNumber];
    });
  }

  const cachedInView = allItems.filter(
    (i) => i.status === "cached" || cachedEntryIds.includes(i.entryNumber),
  ).length;

  async function handleSubmitBatch() {
    if (selectedIds.length === 0) return;
    const batch = selectedIds.slice(0, MAX_BATCH);
    const idempotencyKey = `pbc-${dataset}-${batch.join("-")}-${Date.now()}`;
    setSubmitting(true);
    setFeedback(null);

    for (const id of batch) {
      const existing = allItems.find((i) => i.entryNumber === id);
      if (existing) addToRequestQueue(existing);
    }
    updateRequestStatus(batch, "in_flight", idempotencyKey);

    try {
      const result = await adapter.requestPbcBatch(dataset, batch, idempotencyKey);
      updateRequestStatus(batch, "received", idempotencyKey);
      setSelectedIds([]);
      setFeedback(
        result.dryRun
          ? `Fixture dry-run completed for ${batch.join(", ")} (0 units spent, nothing sent).`
          : `Requested ${result.requested.length ? result.requested.join(", ") : "nothing new"} (${result.unitsSpent} units spent)` +
              (result.skippedCached.length ? `; skipped ${result.skippedCached.join(", ")} (already held or asked for, 0 units).` : "."),
      );
      if (!result.dryRun) {
        // New documents change evidence, slots, the plan and usage: reload everything from the engine.
        await queryClient.invalidateQueries();
      }
    } catch (err) {
      updateRequestStatus(batch, "queued");
      setFeedback(err instanceof Error ? err.message : "Batch failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-[56rem] space-y-6 pb-24">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1>Document Requests</h1>
          <p className="mt-1 text-[var(--text-sm)] text-muted">
            Select up to 3 uncached Entry numbers per batch. Metered units spent:{" "}
            <strong className="num text-ink">
              {mode === "fixture" ? 0 : (usage?.meteredUnits ?? 0)}
            </strong>
            .
          </p>
        </div>

        <div className="flex items-center gap-2">
          {includeSampleFixture && <FixtureTag />}
          <button
            type="button"
            onClick={() => setIncludeSampleFixture(!includeSampleFixture)}
            className="btn min-h-[2.125rem] text-[var(--text-xs)] whitespace-nowrap"
          >
            <FlaskConical className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{includeSampleFixture ? "Clear fixture" : "Load sample fixture"}</span>
          </button>
        </div>
      </div>

      {feedback && (
        <div
          role="status"
          className="console-panel flex items-center justify-between gap-3 px-4 py-3 text-[var(--text-xs)] text-ink-2"
        >
          <span>{feedback}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
          >
            Dismiss
          </button>
        </div>
      )}

      {isLive && (planError instanceof Error || plan?.planNote || usage?.liveApi === false) && (
        <div role="status" className="console-well px-4 py-3 text-[var(--text-xs)] text-ink-2 space-y-1">
          {usage?.liveApi === false && (
            <p>
              The engine was started without --live: the plan below is real, but requesting documents is refused (0 units).
            </p>
          )}
          {planError instanceof Error && <p className="text-bad">{planError.message}</p>}
          {plan?.planNote && <p>{plan.planNote}</p>}
        </div>
      )}

      {isLive && <RecommendedRequest selected={selectedIds} onSelect={selectRecommended} />}

      <section className="console-panel overflow-hidden" aria-label="Request candidates">
        {allItems.length === 0 ? (
          <div className="p-10 text-center space-y-3">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              No document requests queued yet
            </p>
            <p className="mx-auto max-w-[46ch] text-[var(--text-xs)] text-muted">
              Queue entries from the General Ledger or load the sample fixture queue to preview max-3 cost-checked batching.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => setIncludeSampleFixture(true)}
                className="btn btn-primary whitespace-nowrap"
              >
                Load sample fixture
              </button>
              <Link to="/evidence" className="btn no-underline whitespace-nowrap">
                Open Ledger
              </Link>
            </div>
          </div>
        ) : (
          <div className="divide-y divide-rule">
            {allItems.map((item) => {
              const isCached =
                item.status === "cached" ||
                item.status === "received" ||
                cachedEntryIds.includes(item.entryNumber);
              const isSelected = selectedIds.includes(item.entryNumber);
              const atCap = !isSelected && selectedIds.length >= MAX_BATCH;

              return (
                <div
                  key={item.entryNumber}
                  className={`flex flex-wrap items-center justify-between gap-4 px-5 py-4 transition-colors duration-[var(--dur-micro)] ${
                    isSelected ? "bg-accent-soft" : "hover:bg-paper-3"
                  }`}
                >
                  <div className="flex items-start gap-3.5 min-w-0 flex-1">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      disabled={isCached || atCap}
                      onChange={() => toggleSelect(item.entryNumber, isCached)}
                      aria-label={`Select ${item.entryNumber}`}
                      className="mt-1 h-4 w-4 shrink-0"
                    />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="measured text-[var(--text-sm)] font-medium text-ink">
                          {item.entryNumber}
                        </span>
                        <StatusPill status={item.status} />
                        {item.isFixture && <FixtureTag />}
                      </div>
                      <p className="mt-1 text-[var(--text-xs)] text-ink-2">
                        {item.rationale}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-4 text-[var(--text-xs)]">
                    <span className="text-muted">
                      Gain <strong className="num text-ink">{Math.round(item.expectedGain * 100)}%</strong>
                    </span>
                    <span className="font-medium text-ink-2">
                      {isCached ? "0 units" : "1 unit"}
                    </span>
                    {!item.isFixture && (
                      <button
                        type="button"
                        onClick={() => removeFromRequestQueue(item.entryNumber)}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-chip)] text-muted hover:bg-paper-3 hover:text-bad"
                        aria-label={`Remove ${item.entryNumber}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Progressive-disclosure Floating Batch Action Bar */}
      {selectedIds.length > 0 && (
        <div
          role="region"
          aria-label="Batch submission bar"
          className="fixed bottom-5 left-1/2 z-[var(--z-sticky)] w-[calc(100%-2rem)] max-w-2xl -translate-x-1/2"
        >
          <div className="overlay-surface flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
            <div className="text-[var(--text-xs)]">
              <p className="font-medium text-ink">
                Spends {selectedIds.length} {selectedIds.length === 1 ? "unit" : "units"}.{" "}
                {cachedInView} already cached, free.
              </p>
              <p className="mt-0.5 text-muted">
                {selectedIds.length} of {MAX_BATCH} max per batch (Idempotency-Key attached)
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setSelectedIds([])}
                className="btn min-h-[2.125rem] px-3 text-[var(--text-xs)]"
              >
                Clear
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={handleSubmitBatch}
                className="btn btn-primary min-h-[2.125rem] px-4 text-xs whitespace-nowrap"
              >
                <Send className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>
                  {mode === "fixture"
                    ? `Simulate batch (0 units)`
                    : `Request batch (${selectedIds.length} units)`}
                </span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
