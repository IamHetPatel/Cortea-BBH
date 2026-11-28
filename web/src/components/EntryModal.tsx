import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, Copy, FileText, PlusCircle, X } from "lucide-react";
import { engineApi } from "@/api/engine";
import { useUiStore } from "@/store/uiStore";

function formatMoney(v: number | null | undefined): string {
  if (v === null || v === undefined) return "0.00";
  return `$${v.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function EntryModal() {
  const {
    activeEntryNumber,
    activeDocumentId,
    closeEntry,
    trayEntries,
    toggleTrayEntry,
  } = useUiStore();

  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setSelectedDocId(activeDocumentId);
  }, [activeEntryNumber, activeDocumentId]);

  useEffect(() => {
    if (!activeEntryNumber) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") closeEntry();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [activeEntryNumber, closeEntry]);

  const { data: entryData, isLoading: entryLoading } = useQuery({
    queryKey: ["entry-detail", activeEntryNumber],
    queryFn: () => engineApi.getEntry(activeEntryNumber!),
    enabled: Boolean(activeEntryNumber),
  });

  const effectiveDocId =
    selectedDocId ?? entryData?.documents[0]?.document_id ?? null;

  const { data: docData } = useQuery({
    queryKey: ["doc-detail", effectiveDocId],
    queryFn: () => engineApi.getDocument(effectiveDocId!),
    enabled: Boolean(effectiveDocId),
  });

  if (!activeEntryNumber) return null;

  const inTray = trayEntries.includes(activeEntryNumber);

  function copyId() {
    if (navigator.clipboard && activeEntryNumber) {
      navigator.clipboard.writeText(activeEntryNumber).catch(() => {});
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1200);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="entry-modal-title"
      className="ac-scrim fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
      style={{ background: "var(--color-scrim)" }}
      onClick={closeEntry}
    >
      <div
        className="ac-modal overlay-surface flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-3 border-b border-rule px-6 py-4">
          <h2 id="entry-modal-title" className="editorial-dialog-title text-ink">
            Evidence /{" "}
            <span className="measured text-[1.05rem]">
              {docData ? docData.document.document_id : activeEntryNumber}
            </span>
          </h2>
          <button
            type="button"
            onClick={closeEntry}
            className="btn min-h-[2rem] px-2"
            aria-label="Close evidence overlay"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        {entryLoading || !entryData ? (
          <div className="p-8 space-y-4">
            <div className="skeleton-block h-8 w-64" />
            <div className="skeleton-block h-64 w-full" />
          </div>
        ) : (
          <div className="grid flex-1 grid-cols-1 divide-y divide-rule overflow-y-auto md:grid-cols-2 md:divide-x md:divide-y-0">
            {/* Left: Ledger Entry + Lines */}
            <div className="p-6 space-y-4">
              <div className="flex items-center justify-between">
                <p className="text-[var(--text-xs)] font-medium text-muted">
                  Ledger entry
                </p>
                <button
                  type="button"
                  onClick={copyId}
                  className="btn min-h-[2rem] px-2.5 text-xs whitespace-nowrap"
                >
                  {copied ? (
                    <Check className="h-3.5 w-3.5 text-ok" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  <span>{copied ? "Copied" : "Copy ID"}</span>
                </button>
              </div>

              <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
                <dl className="divide-y divide-rule text-[var(--text-sm)]">
                  <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <dt className="text-muted">Entry</dt>
                    <dd className="measured font-medium text-ink">
                      {entryData.entry.entry_number}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <dt className="text-muted">Amount</dt>
                    <dd className="num font-medium text-ink">
                      {formatMoney(entryData.entry.amount)}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <dt className="text-muted">Posting date</dt>
                    <dd className="measured text-ink">{entryData.entry.posting_date}</dd>
                  </div>
                  <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <dt className="text-muted">Source</dt>
                    <dd className="text-ink">{entryData.entry.source}</dd>
                  </div>
                  {entryData.entry.party_name && (
                    <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                      <dt className="text-muted">Counterparty</dt>
                      <dd className="text-right text-ink">{entryData.entry.party_name}</dd>
                    </div>
                  )}
                  <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <dt className="text-muted">Preparer</dt>
                    <dd className="text-right text-[var(--text-xs)] text-ink">
                      {entryData.preparer?.name || entryData.entry.preparer_id || "SYSTEM"}
                    </dd>
                  </div>
                  <div className="flex items-center justify-between gap-3 px-4 py-2.5">
                    <dt className="text-muted">Approver</dt>
                    <dd className="text-right text-[var(--text-xs)] text-ink">
                      {entryData.approver?.name || entryData.entry.approver_id || "None"}
                    </dd>
                  </div>
                  {entryData.entry.memo && (
                    <div className="px-4 py-2.5">
                      <dt className="text-[var(--text-xs)] text-muted">Memo</dt>
                      <dd className="mt-1 text-[var(--text-xs)] text-ink-2 leading-relaxed">
                        {entryData.entry.memo}
                      </dd>
                    </div>
                  )}
                </dl>
              </div>

              {/* Journal lines */}
              {entryData.lines.length > 0 && (
                <div className="space-y-2">
                  <p className="text-[var(--text-xs)] font-medium text-muted">
                    Journal lines ({entryData.lines.length})
                  </p>
                  <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper text-[var(--text-xs)]">
                    <div className="divide-y divide-rule">
                      {entryData.lines.map((line) => (
                        <div
                          key={line.line_id}
                          className="flex items-center justify-between gap-2 px-3.5 py-2"
                        >
                          <span className="truncate text-ink">{line.account}</span>
                          <span className="num shrink-0 text-ink-2">
                            {line.debit !== null
                              ? `Dr ${formatMoney(line.debit)}`
                              : `Cr ${formatMoney(line.credit)}`}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Right: Held Source Documents */}
            <div className="p-6 space-y-4">
              <p className="text-[var(--text-xs)] font-medium text-muted">
                Source documents ({entryData.documents.length} held)
              </p>

              {entryData.documents.length === 0 ? (
                <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-5 space-y-3">
                  <p className="text-[var(--text-sm)] font-medium text-ink">
                    No PBC documents held yet
                  </p>
                  <p className="text-[var(--text-xs)] text-ink-2 leading-relaxed">
                    Requesting supporting paperwork for{" "}
                    <span className="measured text-ink">{activeEntryNumber}</span> costs 1 metered unit.
                  </p>
                  <button
                    type="button"
                    onClick={() => toggleTrayEntry(activeEntryNumber)}
                    className="btn btn-primary text-xs whitespace-nowrap"
                  >
                    <PlusCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>
                      {inTray ? "In Request tray (click to remove)" : "Add to Request tray (1 unit)"}
                    </span>
                  </button>
                </div>
              ) : (
                <div className="space-y-4">
                  {/* Document picker chips */}
                  <div className="flex flex-wrap gap-1.5">
                    {entryData.documents.map((d) => {
                      const active = d.document_id === effectiveDocId;
                      return (
                        <button
                          key={d.document_id}
                          type="button"
                          onClick={() => setSelectedDocId(d.document_id)}
                          className={`inline-flex min-h-[2rem] items-center gap-1.5 rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] ${
                            active
                              ? "border-ink bg-ink text-paper-2"
                              : "border-rule bg-paper text-ink hover:bg-paper-3"
                          }`}
                        >
                          <FileText className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                          <span>{d.kind}</span>
                        </button>
                      );
                    })}
                  </div>

                  {docData && (
                    <>
                      {/* Sandboxed document viewer */}
                      <div className="rounded-[var(--radius-pill)] bg-paper-3 p-4">
                        <iframe
                          title={docData.document.filename}
                          sandbox=""
                          src={docData.document.raw_url}
                          className="ac-paper-sheet h-52 w-full rounded-[var(--radius-chip)] border border-rule bg-paper-2"
                        />
                      </div>

                      {/* Parsed fields */}
                      <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
                        <ul className="divide-y divide-rule text-[var(--text-xs)]">
                          {docData.fields.slice(0, 10).map((f) => (
                            <li
                              key={f.id}
                              className="flex items-center justify-between gap-3 px-4 py-2"
                            >
                              <span className="text-muted">{f.label}</span>
                              <span className="text-right font-medium text-ink">
                                {f.value || "Blank"}
                              </span>
                            </li>
                          ))}
                          {docData.document.content_sha && (
                            <li className="flex items-center justify-between gap-3 px-4 py-2 text-muted">
                              <span>SHA-256</span>
                              <span className="measured truncate max-w-[14rem]">
                                {docData.document.content_sha.slice(0, 16)}…
                              </span>
                            </li>
                          )}
                        </ul>
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
