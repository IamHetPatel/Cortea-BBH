import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  FlaskConical,
  PlusCircle,
  X,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, LedgerRowSummary } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { useWorkspaceStore } from "@/store/workspaceStore";

function formatAmount(v: number): string {
  return v.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function EvidenceModal({
  entry,
  defaultShowFixture = false,
  onClose,
}: {
  entry: LedgerRowSummary | null;
  defaultShowFixture?: boolean;
  onClose: () => void;
}) {
  const { mode, requestQueue, addToRequestQueue, cachedEntryIds } =
    useWorkspaceStore();
  const adapter = getAdapter(mode);

  const [showFixture, setShowFixture] = useState(defaultShowFixture);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setShowFixture(defaultShowFixture);
  }, [entry?.entryNumber, defaultShowFixture]);

  useEffect(() => {
    if (!entry) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [entry, onClose]);

  const fixtureDoc: Doc | null = useMemo(() => {
    if (!showFixture) return null;
    return adapter.getSampleFixtureDocuments()[0] ?? null;
  }, [adapter, showFixture]);

  if (!entry) return null;

  const isQueued = requestQueue.some((q) => q.entryNumber === entry.entryNumber);
  const isCached = cachedEntryIds.includes(entry.entryNumber);

  function copyId() {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(entry!.entryNumber).catch(() => {});
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1400);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="evidence-modal-title"
      className="fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
      style={{ background: "var(--color-scrim)" }}
      onClick={onClose}
    >
      <div
        className="overlay-surface flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-3 border-b border-rule px-6 py-4">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <h2 id="evidence-modal-title" className="text-[var(--text-lg)] text-ink">
              Evidence / <span className="measured">{fixtureDoc ? fixtureDoc.id : entry.entryNumber}</span>
            </h2>
            {fixtureDoc?.isFixture && <FixtureTag />}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="btn min-h-[2rem] px-2"
            aria-label="Close evidence overlay"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Split body: Ledger Entry on Left | Source Document on Neutral Mat on Right */}
        <div className="grid flex-1 grid-cols-1 divide-y divide-rule overflow-y-auto md:grid-cols-2 md:divide-x md:divide-y-0">
          {/* Left: Ledger Entry */}
          <div className="p-6 space-y-4">
            <div className="flex items-center justify-between">
              <p className="text-[var(--text-sm)] font-medium text-ink">
                Ledger entry
              </p>
              <button
                type="button"
                onClick={copyId}
                className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-ok" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copied ? "Copied" : "Copy ID"}</span>
              </button>
            </div>

            <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
              <dl className="divide-y divide-rule text-[var(--text-sm)]">
                <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <dt className="text-muted">Ledger</dt>
                  <dd className="measured font-medium text-ink">{entry.entryNumber}</dd>
                </div>
                <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <dt className="text-muted">Amount</dt>
                  <dd className="num font-medium text-ink">{formatAmount(entry.amount)}</dd>
                </div>
                <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <dt className="text-muted">Date</dt>
                  <dd className="measured text-ink">{entry.date}</dd>
                </div>
                <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <dt className="text-muted">Source</dt>
                  <dd className="text-ink">{entry.source}</dd>
                </div>
                <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <dt className="text-muted">Preparer / Approver</dt>
                  <dd className="measured text-right text-[var(--text-xs)] text-ink">
                    {entry.preparerId || "None"} / {entry.approverId || "None"}
                  </dd>
                </div>
                <div className="px-4 py-2.5">
                  <dt className="text-[var(--text-xs)] text-muted">Memo</dt>
                  <dd className="mt-1 text-[var(--text-xs)] text-ink-2">
                    {entry.memo || entry.account}
                  </dd>
                </div>
              </dl>
            </div>
          </div>

          {/* Right: Document on neutral mat + verification checklist */}
          <div className="p-6 space-y-4">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              Source document
            </p>

            {!fixtureDoc ? (
              <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-5 space-y-3">
                <p className="text-[var(--text-sm)] font-medium text-ink">
                  No PBC document received yet
                </p>
                <p className="text-[var(--text-xs)] text-ink-2">
                  Requesting supporting paperwork for {entry.entryNumber} costs 1 metered unit.
                </p>
                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    type="button"
                    disabled={isQueued}
                    onClick={() =>
                      addToRequestQueue({
                        id: `rq-${entry.entryNumber}`,
                        entryNumber: entry.entryNumber,
                        personId: entry.preparerId || undefined,
                        rationale: `Requested from Evidence overlay (${entry.source}, ${entry.date}).`,
                        expectedGain: 0.3,
                        status: isCached ? "cached" : "queued",
                      })
                    }
                    className="btn btn-primary whitespace-nowrap"
                  >
                    <PlusCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>
                      {isQueued
                        ? "Queued in Verify"
                        : isCached
                          ? "Already cached (0 units)"
                          : "Queue PBC Request (1 unit)"}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowFixture(true)}
                    className="btn whitespace-nowrap"
                  >
                    <FlaskConical className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>Preview fixture doc</span>
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-4">
                {/* Document mounted on neutral mat */}
                <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-4">
                  {fixtureDoc.htmlPreview && (
                    <iframe
                      title={fixtureDoc.title ?? fixtureDoc.id}
                      sandbox=""
                      srcDoc={fixtureDoc.htmlPreview}
                      className="h-40 w-full rounded-[var(--radius-chip)] border border-rule bg-paper-2"
                    />
                  )}
                </div>

                {/* Match / Discrepancy checklist */}
                <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
                  <ul className="divide-y divide-rule text-[var(--text-xs)]">
                    {fixtureDoc.facts.map((fact) => {
                      const bad = fact.relation === "contradiction";
                      return (
                        <li
                          key={fact.id}
                          className="flex items-center justify-between gap-3 px-4 py-2.5"
                        >
                          <span className="text-ink">{fact.label}</span>
                          <span
                            className={`inline-flex items-center gap-1 font-medium ${
                              bad ? "text-bad" : "text-ok"
                            }`}
                          >
                            {bad ? (
                              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <Check className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                            <span>{bad ? "Discrepancy" : "Match verified"}</span>
                          </span>
                        </li>
                      );
                    })}
                    <li className="px-4 py-2 text-muted">
                      <span className="measured block truncate">
                        SHA-256: {fixtureDoc.sha256}
                      </span>
                    </li>
                  </ul>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
