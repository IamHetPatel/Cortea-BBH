import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  FileText,
  FlaskConical,
  Pin,
  PlusCircle,
  X,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, LedgerRowSummary } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { LiveDocumentView } from "@/components/LiveDocumentView";
import { useWorkspaceStore } from "@/store/workspaceStore";

function formatAmount(value: number): string {
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function EntryInspectorDrawer({
  entry,
  initialDocId,
  onClose,
}: {
  entry: LedgerRowSummary | null;
  initialDocId?: string;
  onClose: () => void;
}) {
  const {
    mode,
    pinnedEntries,
    togglePinEntry,
    requestQueue,
    addToRequestQueue,
    cachedEntryIds,
  } = useWorkspaceStore();

  const adapter = getAdapter(mode);
  const dataset = mode === "final-live" ? "final" : "practice";
  const isLive = mode !== "fixture";
  const [copied, setCopied] = useState(false);
  const [showFixtureDoc, setShowFixtureDoc] = useState(false);
  const [fixtureDocIdx, setFixtureDocIdx] = useState(0);
  const [activeField, setActiveField] = useState<string | null>(null);
  const [showRaw, setShowRaw] = useState(false);

  useEffect(() => {
    setShowFixtureDoc(false);
    setActiveField(null);
    setShowRaw(false);
  }, [entry?.entryNumber]);

  useEffect(() => {
    if (!entry) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [entry, onClose]);

  const fixtureDocs: Doc[] = useMemo(
    () => adapter.getSampleFixtureDocuments(),
    [adapter],
  );
  const activeDoc = showFixtureDoc
    ? (fixtureDocs[fixtureDocIdx] ?? fixtureDocs[0] ?? null)
    : null;

  // Live engine: every held document for this entry, with the fields the evidence cites.
  const { data: liveEvidence, isLoading: liveLoading, error: liveError } = useQuery({
    queryKey: ["entry-evidence", mode, dataset, entry?.entryNumber],
    queryFn: () => adapter.getEntryEvidence(dataset, entry!.entryNumber),
    enabled: isLive && Boolean(entry),
  });
  const liveDocs = liveEvidence?.documents ?? [];

  if (!entry) return null;

  const isPinned = pinnedEntries.includes(entry.entryNumber);
  const isQueued = requestQueue.some((q) => q.entryNumber === entry.entryNumber);
  const isCached = cachedEntryIds.includes(entry.entryNumber) || Boolean(liveEvidence?.cached);

  function copyId() {
    if (navigator.clipboard) {
      navigator.clipboard.writeText(entry!.entryNumber).catch(() => {});
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1400);
  }

  return (
    <div
      className="fixed inset-0 z-[var(--z-modal)] flex justify-end"
      style={{ background: "var(--color-scrim)" }}
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Ledger entry and source document inspector"
    >
      <div
        className="overlay-surface flex h-full w-full max-w-[38rem] flex-col rounded-none sm:rounded-l-[var(--radius-card)]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-3 border-b border-rule px-6 py-4">
          <div className="flex items-center gap-2 min-w-0">
            <h2 className="measured truncate text-[var(--text-lg)] text-ink">
              {entry.entryNumber}
            </h2>
            <button
              type="button"
              onClick={copyId}
              className="btn min-h-[2rem] px-2 text-[var(--text-xs)]"
              aria-label="Copy Entry number"
            >
              {copied ? (
                <Check className="h-3.5 w-3.5 text-ok" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
            </button>
            <button
              type="button"
              onClick={() => togglePinEntry(entry.entryNumber)}
              aria-pressed={isPinned}
              className={`btn min-h-[2rem] px-2 text-[var(--text-xs)] ${
                isPinned ? "border-accent bg-accent-soft text-accent" : ""
              }`}
              aria-label={isPinned ? "Unpin entry" : "Pin entry"}
            >
              <Pin className="h-3.5 w-3.5" />
            </button>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="btn min-h-[2rem] px-2"
            aria-label="Close entry inspector"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-6 py-5 space-y-6">
          {/* Ledger fields */}
          <dl className="grid grid-cols-2 gap-3 text-[var(--text-xs)]">
            <div
              className={`console-well p-3 ${
                activeField === "amount" ? "border-accent bg-accent-soft" : ""
              }`}
            >
              <dt className="text-muted">Amount</dt>
              <dd className="num mt-0.5 text-[var(--text-md)] font-medium text-ink">
                {formatAmount(entry.amount)}
              </dd>
            </div>
            <div className="console-well p-3">
              <dt className="text-muted">Posting date</dt>
              <dd className="measured mt-0.5 text-[var(--text-sm)] font-medium text-ink">
                {entry.date}
              </dd>
            </div>
            <div className="console-well p-3">
              <dt className="text-muted">Preparer</dt>
              <dd className="mt-0.5">
                {entry.preparerId ? (
                  <Link
                    to={`/people/${encodeURIComponent(entry.preparerId)}`}
                    onClick={onClose}
                    className="measured font-medium text-cool hover:text-accent"
                  >
                    {entry.preparerId}
                  </Link>
                ) : (
                  <span className="text-muted">None</span>
                )}
              </dd>
            </div>
            <div className="console-well p-3">
              <dt className="text-muted">Approver</dt>
              <dd className="mt-0.5">
                {entry.approverId ? (
                  <Link
                    to={`/people/${encodeURIComponent(entry.approverId)}`}
                    onClick={onClose}
                    className="measured font-medium text-cool hover:text-accent"
                  >
                    {entry.approverId}
                  </Link>
                ) : (
                  <span className="text-muted">None</span>
                )}
              </dd>
            </div>
            <div
              className={`console-well col-span-2 p-3 ${
                activeField === "account" ? "border-accent bg-accent-soft" : ""
              }`}
            >
              <dt className="text-muted">Account ({entry.source})</dt>
              <dd className="mt-0.5 text-ink">{entry.account}</dd>
            </div>
            <div
              className={`console-well col-span-2 p-3 ${
                activeField === "memo" ? "border-accent bg-accent-soft" : ""
              }`}
            >
              <dt className="text-muted">Memo</dt>
              <dd className="mt-0.5 text-ink">{entry.memo || "None"}</dd>
            </div>
          </dl>

          {/* Source document */}
          <div className="border-t border-rule pt-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[var(--text-sm)] font-medium text-ink">
                Source document
              </h3>
              {activeDoc?.isFixture && <FixtureTag />}
            </div>

            {!activeDoc && isLive && liveLoading ? (
              <div className="skeleton-block h-48 w-full" aria-busy="true" />
            ) : !activeDoc && isLive && liveDocs.length > 0 ? (
              <LiveDocumentView docs={liveDocs} initialDocId={initialDocId} citations={liveEvidence?.evidence} />
            ) : !activeDoc ? (
              <div className="console-well p-4 space-y-3">
                <p className="text-[var(--text-sm)] text-ink-2">
                  {isLive && liveEvidence?.requested
                    ? `Requested earlier (${liveEvidence.requested.reason ?? "no reason logged"}): no document returned.`
                    : isLive && isCached
                      ? "Already asked for: no document held for this entry (0 units to look again)."
                      : "No PBC document has been requested for this entry yet (1 metered unit)."}
                </p>
                {liveError instanceof Error && (
                  <p className="text-[var(--text-xs)] text-bad">{liveError.message}</p>
                )}
                {isLive && liveEvidence?.plannedRequest && (
                  <p className="text-[var(--text-xs)] text-muted">
                    Planner: {liveEvidence.plannedRequest.rationale}
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={isQueued}
                    onClick={() =>
                      addToRequestQueue({
                        id: `rq-${entry.entryNumber}`,
                        entryNumber: entry.entryNumber,
                        personId: entry.preparerId || undefined,
                        rationale: `Queued from Ledger (${entry.source}, ${entry.date}).`,
                        expectedGain: 0.25,
                        status: isCached ? "cached" : "queued",
                      })
                    }
                    className="btn btn-primary whitespace-nowrap"
                  >
                    <PlusCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>
                      {isQueued
                        ? "Queued in Requests"
                        : isCached
                          ? "Cached (0 units)"
                          : "Queue PBC request (1 unit)"}
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowFixtureDoc(true)}
                    className="btn whitespace-nowrap"
                  >
                    <FlaskConical className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>Preview fixture doc</span>
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    {fixtureDocs.map((d, idx) => (
                      <button
                        key={d.id}
                        type="button"
                        onClick={() => setFixtureDocIdx(idx)}
                        className={`min-h-[2rem] rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] font-medium ${
                          fixtureDocIdx === idx
                            ? "border-accent bg-accent-soft text-accent"
                            : "border-rule bg-paper-3 text-muted hover:text-ink"
                        }`}
                      >
                        {d.id}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setShowFixtureDoc(false);
                      setActiveField(null);
                    }}
                    className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
                  >
                    Close fixture
                  </button>
                </div>

                <p className="measured truncate text-[var(--text-xs)] text-muted">
                  X-Content-SHA256: {activeDoc.sha256}
                </p>

                {activeDoc.kind === "html" && activeDoc.htmlPreview && (
                  <iframe
                    title={activeDoc.title ?? activeDoc.id}
                    sandbox=""
                    srcDoc={activeDoc.htmlPreview}
                    className="h-36 w-full rounded-[var(--radius-pill)] border border-rule bg-paper"
                  />
                )}

                {activeDoc.kind === "csv" && activeDoc.csvRows && (
                  <div className="overflow-x-auto rounded-[var(--radius-pill)] border border-rule bg-paper-3">
                    <table className="w-full border-collapse text-left text-[var(--text-xs)]">
                      <thead>
                        <tr className="border-b border-rule">
                          {activeDoc.csvRows[0]?.map((h) => (
                            <th key={h} className="px-2.5 py-2 font-medium text-muted">
                              {h}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {activeDoc.csvRows.slice(1).map((r, ri) => (
                          <tr key={ri}>
                            {r.map((cell, ci) => (
                              <td key={ci} className="px-2.5 py-2 text-ink">
                                {cell}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                <div className="space-y-2">
                  {activeDoc.facts.map((fact) => {
                    const isContradiction = fact.relation === "contradiction";
                    const isLinked =
                      activeField !== null && fact.ledgerField === activeField;
                    return (
                      <div
                        key={fact.id}
                        className={`rounded-[var(--radius-pill)] border p-3 ${
                          isLinked
                            ? "border-accent bg-accent-soft"
                            : isContradiction
                              ? "border-bad bg-bad-soft"
                              : "border-cool bg-cool-soft"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span
                            className={`text-[var(--text-xs)] font-medium ${
                              isContradiction ? "text-bad" : "text-cool"
                            }`}
                          >
                            {isContradiction ? "Contradiction" : "Match"}: {fact.label}
                          </span>
                          {fact.ledgerField && (
                            <button
                              type="button"
                              onClick={() =>
                                setActiveField(
                                  isLinked ? null : (fact.ledgerField ?? null),
                                )
                              }
                              className="btn min-h-[2rem] px-2 text-[var(--text-xs)] whitespace-nowrap"
                            >
                              {isLinked ? "Linked" : "Link field"}
                            </button>
                          )}
                        </div>
                        <p className="measured mt-1 text-[var(--text-xs)] text-ink">
                          {fact.value}
                        </p>
                      </div>
                    );
                  })}
                </div>

                <button
                  type="button"
                  onClick={() => setShowRaw(!showRaw)}
                  className="inline-flex min-h-[2rem] items-center gap-1.5 text-[var(--text-xs)] font-medium text-muted hover:text-ink"
                >
                  {showRaw ? (
                    <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Raw extraction</span>
                </button>
                {showRaw && (
                  <pre className="measured overflow-x-auto rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-3 text-[var(--text-xs)] text-muted">
                    {JSON.stringify(activeDoc.facts, null, 2)}
                  </pre>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
