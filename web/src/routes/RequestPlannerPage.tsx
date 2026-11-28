import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  CheckCircle2,
  Clock,
  Database,
  FlaskConical,
  Loader2,
  Send,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { RequestQueueItem } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { useWorkspaceStore } from "@/store/workspaceStore";

const MAX_BATCH = 3;

function StatusPill({ status }: { status: RequestQueueItem["status"] }) {
  if (status === "cached") {
    return (
      <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-ok bg-ok-soft px-2 py-1 text-[var(--text-xs)] font-medium text-ok whitespace-nowrap">
        <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>Cached, free</span>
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

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  const { data: usage } = useQuery({
    queryKey: ["usage", mode, dataset],
    queryFn: () => adapter.getUsage(dataset),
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
    const merged = new Map<string, RequestQueueItem>();
    for (const item of [...requestQueue, ...fixtureItems]) {
      if (!merged.has(item.entryNumber)) {
        merged.set(item.entryNumber, item);
      }
    }
    return Array.from(merged.values()).sort(
      (a, b) => b.expectedGain - a.expectedGain,
    );
  }, [adapter, includeSampleFixture, requestQueue, cachedEntryIds]);

  function toggleSelect(entryNumber: string, isCached: boolean) {
    if (isCached) return;
    setSelectedIds((prev) => {
      if (prev.includes(entryNumber)) {
        return prev.filter((id) => id !== entryNumber);
      }
      if (prev.length >= MAX_BATCH) return prev;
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

    // Ensure items exist in store queue before updating status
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
          ? `Fixture dry-run completed for ${batch.join(", ")} (Idempotency-Key: ${idempotencyKey}, 0 units spent, nothing sent to Cortea).`
          : `Received documents for ${result.requested.join(", ")} (${result.unitsSpent} metered units spent).`,
      );
    } catch (err) {
      updateRequestStatus(batch, "queued");
      setFeedback(
        err instanceof Error ? err.message : "Failed to execute PBC batch.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-4">
        <div className="min-w-0">
          <h1>Request Planner</h1>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            Queue candidate Entry numbers ranked by expected information gain. Cached IDs are blocked automatically and batches are capped at 3 IDs.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="console-well px-3 py-1.5 text-[var(--text-xs)]">
            <span className="text-muted">Metered units: </span>
            <strong className="num text-ink">
              {mode === "fixture" ? 0 : (usage?.meteredUnits ?? 0)}
            </strong>
          </div>
          {includeSampleFixture && (
            <button
              type="button"
              onClick={() => setIncludeSampleFixture(false)}
              className="btn min-h-[2rem] text-[var(--text-xs)]"
            >
              Clear sample fixture
            </button>
          )}
        </div>
      </div>

      {/* Main layout: Ranked Queue (8 cols) + Batch Composer (4 cols) */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* Queue table */}
        <section
          className="console-panel p-5 xl:col-span-8"
          aria-label="Ranked PBC request queue"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2>Candidate queue</h2>
              <p className="mt-0.5 text-[var(--text-xs)] text-muted">
                Select up to 3 uncached Entry numbers to compose a metered batch.
              </p>
            </div>
            {includeSampleFixture && <FixtureTag />}
          </div>

          {allItems.length === 0 ? (
            <div className="console-well mt-4 p-6">
              <div className="flex items-start gap-3">
                <Database className="mt-0.5 h-5 w-5 shrink-0 text-cool" aria-hidden="true" />
                <div className="min-w-0">
                  <h3>No engine request candidates queued yet</h3>
                  <p className="mt-1.5 max-w-[58ch] text-[var(--text-sm)] text-ink-2">
                    Queue entries directly from the Ledger Explorer or load the sample fixture queue to test the max-3 cost-checked batch composer.
                  </p>
                  <div className="mt-4 flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => setIncludeSampleFixture(true)}
                      className="btn btn-primary"
                    >
                      <FlaskConical className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span>Load sample fixture</span>
                    </button>
                    <Link to="/evidence" className="btn no-underline whitespace-nowrap">
                      Open Ledger
                    </Link>
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="mt-4 space-y-2.5">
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
                    className={`console-well flex flex-wrap items-start justify-between gap-3 p-3.5 ${
                      isSelected ? "border-accent bg-accent-soft" : ""
                    }`}
                  >
                    <div className="flex items-start gap-3 min-w-0 flex-1">
                      <input
                        type="checkbox"
                        checked={isSelected}
                        disabled={isCached || atCap}
                        onChange={() => toggleSelect(item.entryNumber, isCached)}
                        aria-label={`Select ${item.entryNumber} for batch`}
                        className="mt-1 h-4 w-4 shrink-0"
                      />
                      <div className="min-w-0 flex-1">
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
                        <p className="mt-1 text-[var(--text-xs)] text-muted">
                          {item.personName ? `Target: ${item.personName}` : "Manual ledger selection"}
                          , expected info gain:{" "}
                          <span className="num text-ink-2">
                            {Math.round(item.expectedGain * 100)}%
                          </span>
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <span className="text-[var(--text-xs)] font-medium text-ink-2">
                        {isCached ? "0 units" : "1 unit"}
                      </span>
                      {!item.isFixture && (
                        <button
                          type="button"
                          onClick={() => removeFromRequestQueue(item.entryNumber)}
                          className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-chip)] border border-rule bg-paper-2 text-muted hover:text-bad"
                          aria-label={`Remove ${item.entryNumber} from queue`}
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

        {/* Batch Composer */}
        <section
          className="console-panel p-5 space-y-4 xl:col-span-4"
          aria-label="Batch composer"
        >
          <div>
            <h2>Batch composer</h2>
            <p className="mt-0.5 text-[var(--text-xs)] text-muted">
              Team rule: max 3 IDs per request. Every POST carries an Idempotency-Key.
            </p>
          </div>

          <div className="console-well p-3.5 space-y-2">
            <div className="flex items-center justify-between text-[var(--text-xs)]">
              <span className="text-muted">Selected for batch</span>
              <span className="num font-medium text-ink">
                {selectedIds.length} / {MAX_BATCH}
              </span>
            </div>
            {selectedIds.length === 0 ? (
              <p className="text-[var(--text-xs)] text-muted">
                Tick up to 3 uncached entries in the queue to preview batch cost.
              </p>
            ) : (
              <ul className="space-y-1">
                {selectedIds.map((id) => (
                  <li
                    key={id}
                    className="flex items-center justify-between rounded-[var(--radius-chip)] border border-rule bg-paper-2 px-2.5 py-1.5 text-[var(--text-xs)]"
                  >
                    <span className="measured text-ink">{id}</span>
                    <span className="text-accent font-medium">1 unit</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Cost preview strip */}
          <div className="rounded-[var(--radius-pill)] border border-accent bg-accent-soft px-3.5 py-2.5 text-[var(--text-xs)] font-medium text-accent">
            Spends {selectedIds.length} units. {cachedInView} already cached, free.
          </div>

          <button
            type="button"
            onClick={handleSubmitBatch}
            disabled={selectedIds.length === 0 || submitting}
            className="btn btn-primary w-full"
          >
            <Send className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              {mode === "fixture"
                ? `Simulate batch (${selectedIds.length} IDs, 0 units)`
                : `Send PBC batch (${selectedIds.length} units)`}
            </span>
          </button>

          {feedback && (
            <div
              role="status"
              className="console-well p-3 text-[var(--text-xs)] text-ink-2"
            >
              {feedback}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
