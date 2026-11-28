import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  BookmarkCheck,
  Check,
  Copy,
  FlaskConical,
  PlusCircle,
  X,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, LedgerRowSummary } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { LiveDocumentView } from "@/components/LiveDocumentView";
import { useWorkspaceStore } from "@/store/workspaceStore";

function formatAmount(v: number): string {
  return `$${v.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

type HighlightField = "amount" | "vendor" | "approver" | null;

function mapFactToField(label: string, relation: string): HighlightField {
  const lower = label.toLowerCase();
  if (lower.includes("amount") || lower.includes("total")) return "amount";
  if (lower.includes("approv") || lower.includes("sign") || relation === "contradiction") {
    return "approver";
  }
  return "vendor";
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
  const dataset = mode === "final-live" ? "final" : "practice";
  const isLive = mode !== "fixture";

  const [showFixture, setShowFixture] = useState(defaultShowFixture);
  const [copied, setCopied] = useState(false);
  const [cited, setCited] = useState(false);
  const [hoveredField, setHoveredField] = useState<HighlightField>(null);

  useEffect(() => {
    setShowFixture(defaultShowFixture);
    setCited(false);
    setHoveredField(null);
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

  // Live engine: every held document for this entry, with the fields the evidence cites.
  const { data: liveEvidence, isLoading: liveLoading, error: liveError } = useQuery({
    queryKey: ["entry-evidence", mode, dataset, entry?.entryNumber],
    queryFn: () => adapter.getEntryEvidence(dataset, entry!.entryNumber),
    enabled: isLive && Boolean(entry) && !entry?.entryNumber.startsWith("FIXTURE-"),
  });
  const liveDocs = liveEvidence?.documents ?? [];

  if (!entry) return null;

  const isQueued = requestQueue.some((q) => q.entryNumber === entry.entryNumber);
  const isCached = cachedEntryIds.includes(entry.entryNumber) || Boolean(liveEvidence?.cached);
  const hasDiscrepancy = Boolean(
    fixtureDoc?.facts.some((f) => f.relation === "contradiction"),
  );

  function copyId() {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(entry!.entryNumber).catch(() => {});
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1400);
  }

  function handleCite() {
    setCited(true);
    setTimeout(() => onClose(), 650);
  }

  const rowHighlight = (field: HighlightField) =>
    hoveredField === field
      ? "bg-accent-soft transition-colors"
      : "transition-colors";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="evidence-modal-title"
      className="ac-scrim fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
      style={{ background: "var(--color-scrim)" }}
      onClick={onClose}
    >
      <div
        className="ac-modal overlay-surface flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header with Editorial Serif Title */}
        <div className="flex items-center justify-between gap-3 border-b border-rule px-6 py-4">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <h2
              id="evidence-modal-title"
              className="editorial-dialog-title text-ink"
            >
              Evidence /{" "}
              <span className="measured text-[1.1rem]">
                {fixtureDoc ? fixtureDoc.id : entry.entryNumber}
              </span>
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
          {/* Left: Ledger Entry Card */}
          <div className="p-6 space-y-4">
            <div className="flex items-center justify-between">
              <p className="text-[var(--text-xs)] font-medium text-muted">
                Ledger entry
              </p>
              <button
                type="button"
                onClick={copyId}
                className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-ok" /> : <Copy className="h-3.5 w-3.5" />}
                <span>{copied ? "Copied" : "Copy ID"}</span>
              </button>
            </div>

            <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
              <dl className="divide-y divide-rule text-[var(--text-sm)]">
                <div className="flex items-center justify-between gap-3 px-4 py-3">
                  <dt className="text-muted">Ledger</dt>
                  <dd className="measured font-medium text-ink">{entry.entryNumber}</dd>
                </div>
                <div
                  className={`flex items-center justify-between gap-3 px-4 py-3 ${rowHighlight("amount")}`}
                >
                  <dt className="text-muted">Amount</dt>
                  <dd className="num font-medium text-ink">{formatAmount(entry.amount)}</dd>
                </div>
                <div className="flex items-center justify-between gap-3 px-4 py-3">
                  <dt className="text-muted">Date</dt>
                  <dd className="measured text-ink">{entry.date}</dd>
                </div>
                <div
                  className={`flex items-center justify-between gap-3 px-4 py-3 ${rowHighlight("vendor")}`}
                >
                  <dt className="text-muted">Source / Vendor</dt>
                  <dd className="text-right text-ink">{entry.source}</dd>
                </div>
                <div
                  className={`relative flex items-center justify-between gap-3 px-4 py-3 ${
                    hoveredField === "approver"
                      ? "bg-bad-soft"
                      : hasDiscrepancy
                        ? "bg-bad-soft/40"
                        : ""
                  } transition-colors`}
                >
                  <dt className="text-muted">Approver</dt>
                  <dd className="measured text-right text-[var(--text-xs)] font-medium text-ink">
                    {entry.approverId || "None"}
                    {hasDiscrepancy && (
                      <span className="ml-1.5 text-bad" aria-label="Discrepancy noted">
                        (mismatch)
                      </span>
                    )}
                  </dd>
                </div>
                <div className="px-4 py-3">
                  <dt className="text-[var(--text-xs)] text-muted">Memo</dt>
                  <dd className="mt-1 text-[var(--text-xs)] text-ink-2 leading-relaxed">
                    {entry.memo || entry.account}
                  </dd>
                </div>
              </dl>
            </div>
          </div>

          {/* Right: Source Document on Neutral Grey Surface + Verification Table */}
          <div className="p-6 space-y-4">
            <p className="text-[var(--text-xs)] font-medium text-muted">
              Source document
            </p>

            {!fixtureDoc && isLive && liveLoading ? (
              <div className="skeleton-block h-48 w-full" aria-busy="true" />
            ) : !fixtureDoc && isLive && liveDocs.length > 0 ? (
              <LiveDocumentView docs={liveDocs} citations={liveEvidence?.evidence} compact />
            ) : !fixtureDoc ? (
              <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-5 space-y-3">
                <p className="text-[var(--text-sm)] font-medium text-ink">
                  {isLive && liveEvidence?.requested
                    ? "Requested earlier: no document returned"
                    : isLive && isCached
                      ? "Already asked for: no document held"
                      : "No PBC document received yet"}
                </p>
                {liveError instanceof Error && (
                  <p className="text-[var(--text-xs)] text-bad">{liveError.message}</p>
                )}
                <p className="text-[var(--text-xs)] text-ink-2 leading-relaxed">
                  Requesting supporting paperwork for{" "}
                  <span className="measured text-ink">{entry.entryNumber}</span> costs 1 metered unit.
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
                          : "Queue PBC request (1 unit)"}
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
                {/* Paper document mounted on neutral grey mat with animated pen-stroke circles */}
                <div className="rounded-[var(--radius-pill)] bg-paper-3 p-5">
                  <div className="ac-paper-sheet relative rounded-[var(--radius-chip)] bg-paper-2 p-4 shadow-md text-[var(--text-xs)] text-ink">
                    <div className="flex items-start justify-between border-b border-rule pb-2.5">
                      <div>
                        <p className="font-medium text-ink">
                          {fixtureDoc.title ?? "Supporting Invoice"}
                        </p>
                        <p className="text-muted">Sample fixture voucher</p>
                      </div>
                      <span className="measured text-muted">{fixtureDoc.id}</span>
                    </div>

                    <div className="mt-3 space-y-2.5">
                      {/* Amount row with animated pen-stroke ellipse */}
                      <div
                        className={`relative flex items-center justify-between rounded px-2 py-1.5 ${
                          hoveredField === "amount" ? "bg-accent-soft" : ""
                        }`}
                      >
                        <span className="text-muted">Invoice Total</span>
                        <span className="num relative z-10 font-medium text-ink">
                          {formatAmount(entry.amount)}
                        </span>
                        <svg
                          viewBox="0 0 140 34"
                          className="pointer-events-none absolute right-0 top-1/2 h-8 w-28 -translate-y-1/2 overflow-visible"
                          aria-hidden="true"
                        >
                          <ellipse
                            cx="70"
                            cy="17"
                            rx="58"
                            ry="13"
                            fill="none"
                            stroke={hoveredField === "amount" ? "var(--color-accent)" : "var(--color-bad)"}
                            strokeWidth={hoveredField === "amount" ? "2" : "1.4"}
                            className="ac-pen-circle"
                          />
                        </svg>
                      </div>

                      {/* Signature / Approver row with animated pen-stroke ellipse */}
                      <div
                        className={`relative flex items-center justify-between rounded px-2 py-1.5 ${
                          hoveredField === "approver" ? "bg-bad-soft" : ""
                        }`}
                      >
                        <span className="text-muted">Signed Approver</span>
                        <span className="measured relative z-10 font-medium text-ink">
                          {entry.preparerId || "p-00159"}
                        </span>
                        <svg
                          viewBox="0 0 150 34"
                          className="pointer-events-none absolute right-0 top-1/2 h-8 w-32 -translate-y-1/2 overflow-visible"
                          aria-hidden="true"
                        >
                          <ellipse
                            cx="75"
                            cy="17"
                            rx="62"
                            ry="13"
                            fill="none"
                            stroke="var(--color-bad)"
                            strokeWidth={hoveredField === "approver" ? "2.2" : "1.5"}
                            className="ac-pen-circle"
                            style={{ animationDelay: "420ms" }}
                          />
                        </svg>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Verification table with tick-draw + discrepancy pulse + hover cross-highlight */}
                <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
                  <ul className="divide-y divide-rule text-[var(--text-xs)]">
                    {fixtureDoc.facts.map((fact, idx) => {
                      const bad = fact.relation === "contradiction";
                      const field = mapFactToField(fact.label, fact.relation);
                      return (
                        <li
                          key={fact.id}
                          onMouseEnter={() => setHoveredField(field)}
                          onMouseLeave={() => setHoveredField(null)}
                          className={`flex cursor-default items-center justify-between gap-3 px-4 py-2.5 transition-colors hover:bg-paper-3 ${
                            bad ? "ac-discrepancy-row" : ""
                          }`}
                        >
                          <span className="text-ink">{fact.label}</span>
                          <span
                            className={`inline-flex items-center gap-1.5 font-medium whitespace-nowrap ${
                              bad ? "text-bad" : "text-ok"
                            }`}
                          >
                            {bad ? (
                              <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                            ) : (
                              <svg
                                viewBox="0 0 16 16"
                                className="h-3.5 w-3.5 shrink-0"
                                fill="none"
                                aria-hidden="true"
                              >
                                <path
                                  d="M3 8.5L6.5 12L13 4.5"
                                  stroke="currentColor"
                                  strokeWidth="1.8"
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                  className="ac-tick-path"
                                  style={{ "--tick-idx": idx } as CSSProperties}
                                />
                              </svg>
                            )}
                            <span>{bad ? "Discrepancy" : "Match"}</span>
                          </span>
                        </li>
                      );
                    })}
                    <li className="flex items-center justify-between gap-3 px-4 py-2 text-muted">
                      <span>No duplicates in cache</span>
                      <span className="measured truncate max-w-[12rem]" title={fixtureDoc.sha256}>
                        {fixtureDoc.sha256.slice(0, 12)}…
                      </span>
                    </li>
                  </ul>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Pinned Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-rule bg-paper-2 px-6 py-3.5">
          <span className="text-[var(--text-xs)] text-muted">
            Hover any verification row to cross-highlight ledger and document fields
          </span>
          <button
            type="button"
            onClick={handleCite}
            className="btn btn-primary min-h-[2.25rem] px-4 whitespace-nowrap"
          >
            <BookmarkCheck className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{cited ? "Cited in dossier" : "Cite in dossier"}</span>
          </button>
        </div>
      </div>
    </div>
  );
}
