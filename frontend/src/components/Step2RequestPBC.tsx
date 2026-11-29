import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Lock,
  ShieldCheck,
} from 'lucide-react';
import { api, MAX_PBC_IDS_PER_REQUEST } from '../api';
import { CATEGORY_LABELS, expandShorthand, extractEntityName } from '../leadFormatter';
import type { DatasetName, EntryDetail, Lead } from '../types';

interface Props {
  dataset: DatasetName;
  lead: Lead | null;
  loadingLead?: boolean;
  directEntryId: string | null;
  onBack: () => void;
  onClearLead: (leadId: string, note: string) => void;
  onProceedToInspect: (
    entryId: string,
    allSelectedIds: string[],
    fetchedInfo?: { fetchedEntryIds: string[]; newDocIds: string[] },
  ) => void;
  onPBCFetched: () => void;
  onRecordSessionRequest?: (txIds: string[]) => void;
  onOpenRecords: () => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

interface CandidateRow {
  entry_id: string;
  posting_date: string;
  source: string;
  memo: string;
  preparer: string;
  approver: string;
  total_debit: number;
  pbc_cached: boolean;
  recommended: boolean;
}

export const Step2RequestPBC: React.FC<Props> = ({
  dataset,
  lead,
  loadingLead,
  directEntryId,
  onBack,
  onClearLead,
  onProceedToInspect,
  onPBCFetched,
  onRecordSessionRequest,
  onOpenRecords,
}) => {
  const [rows, setRows] = useState<CandidateRow[]>([]);
  const [primaryDetail, setPrimaryDetail] = useState<EntryDetail | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [showOtherEntries, setShowOtherEntries] = useState(false);
  const [loading, setLoading] = useState(true);
  const [requesting, setRequesting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [clearNote, setClearNote] = useState('');
  const [showClearBox, setShowClearBox] = useState(false);

  const candidateIds = lead
    ? Array.from(new Set([...(lead.recommended_pbc_ids || []), ...(lead.all_transaction_ids || [])])).slice(0, 12)
    : directEntryId
      ? [directEntryId]
      : [];

  useEffect(() => {
    setShowOtherEntries(false);
    setShowClearBox(false);
    setClearNote('');
    setRows([]);
    setPrimaryDetail(null);
    if (candidateIds.length === 0) {
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);

    const defaultPick = lead?.recommended_pbc_ids?.[0] || candidateIds[0];
    setSelectedIds(defaultPick ? [defaultPick] : []);

    Promise.all(
      candidateIds.slice(0, 8).map((id) =>
        api
          .getEntryDetail(dataset, id)
          .then((d) => ({ id, detail: d }))
          .catch(() => null),
      ),
    )
      .then((results) => {
        if (!active) return;
        const valid = results.filter(Boolean) as { id: string; detail: EntryDetail }[];
        if (valid[0]) setPrimaryDetail(valid[0].detail);
        const recSet = new Set(lead?.recommended_pbc_ids || [candidateIds[0]]);
        setRows(
          valid.map(({ detail }) => ({
            entry_id: detail.entry.entry_id,
            posting_date: detail.entry.posting_date,
            source: detail.entry.source,
            memo: detail.entry.memo,
            preparer: detail.entry.preparer,
            approver: detail.entry.approver,
            total_debit: detail.entry.total_debit,
            pbc_cached: detail.pbc_cached,
            recommended: recSet.has(detail.entry.entry_id),
          })),
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [dataset, lead?.lead_id, directEntryId]);

  // Team rule: one request carries at most MAX_PBC_IDS_PER_REQUEST entries (1 unit each).
  const atCap = selectedIds.length >= MAX_PBC_IDS_PER_REQUEST;
  const toggleId = (id: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= MAX_PBC_IDS_PER_REQUEST) return prev;
      return [...prev, id];
    });
  };

  const newBillable = selectedIds.filter((id) => !rows.find((r) => r.entry_id === id)?.pbc_cached);
  const primaryRow = rows[0] ?? null;
  const otherRows = rows.slice(1);

  const handleRequestOrOpen = async () => {
    if (selectedIds.length === 0) return;
    if (selectedIds.length > MAX_PBC_IDS_PER_REQUEST) {
      setError(`Up to ${MAX_PBC_IDS_PER_REQUEST} entries per request. Unselect some entries first.`);
      return;
    }
    setError(null);
    if (newBillable.length === 0) {
      const primaryTarget = selectedIds.length > 1 ? selectedIds[selectedIds.length - 1] : selectedIds[0];
      onRecordSessionRequest?.(selectedIds);
      onProceedToInspect(primaryTarget, selectedIds, {
        fetchedEntryIds: [primaryTarget],
        newDocIds: [],
      });
      return;
    }
    setRequesting(true);
    try {
      const res = await api.fetchPBC(dataset, selectedIds);
      const fetchedEntries = res.fetched_from_api?.length ? res.fetched_from_api : newBillable;
      const fetchedSet = new Set(fetchedEntries);
      const newDocIds = (res.documents || [])
        .filter((d) => !d.transaction_ids?.length || d.transaction_ids.some((tx) => fetchedSet.has(tx)))
        .map((d) => d.document_id);
      const primaryTarget = fetchedEntries[0] || newBillable[0] || selectedIds[0];
      onRecordSessionRequest?.(selectedIds);
      onPBCFetched();
      onProceedToInspect(primaryTarget, selectedIds, {
        fetchedEntryIds: fetchedEntries,
        newDocIds,
      });
    } catch (e: any) {
      setError(e.message);
    } finally {
      setRequesting(false);
    }
  };

  if (!lead && !directEntryId && loadingLead) {
    return <div className="py-20 text-center text-sm text-stone-500">Loading lead...</div>;
  }

  if (!lead && !directEntryId) {
    return (
      <div className="mx-auto mt-10 max-w-lg rounded-xl border border-stone-200 bg-white p-8 text-center">
        <p className="text-sm text-stone-600">Select a lead from the queue to review its 1-unit document request.</p>
        <button
          onClick={onBack}
          className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white"
        >
          <ArrowLeft className="h-4 w-4" /> Back to Leads
        </button>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      {/* Calm Centered Header */}
      <div>
        <button
          onClick={onBack}
          className="mb-3 inline-flex items-center gap-1 text-xs font-medium text-stone-500 transition hover:text-stone-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Back to Leads
        </button>
        <div className="flex flex-wrap items-baseline gap-2.5">
          <h1 className="text-2xl font-semibold tracking-tight text-stone-900">
            {lead ? extractEntityName(lead) : `Entry ${directEntryId}`}
          </h1>
          {lead && (
            <span className="text-xs font-medium text-stone-500">
              {CATEGORY_LABELS[lead.category] || lead.category}
            </span>
          )}
        </div>
        {lead && (
          <p className="mt-1.5 text-sm leading-relaxed text-stone-600">
            {expandShorthand(lead.description)}
          </p>
        )}
      </div>

      {/* Slim Free-Records Strip (0 units) */}
      <div className="rounded-xl border border-stone-200 bg-stone-50/70 px-4 py-3 text-xs text-stone-600 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {lead?.declared_disclosure && lead.declared_disclosure.length > 0 ? (
              <>
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-700" />
                <span className="text-amber-900">
                  <strong>Disclosed interest:</strong> {lead.declared_disclosure[0].employee_raw} declared{' '}
                  {lead.declared_disclosure[0].supplier_name} ({lead.declared_disclosure[0].nature})
                </span>
              </>
            ) : (
              <>
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-stone-400" />
                <span>No related-party disclosure on file</span>
              </>
            )}
          </div>
          {lead?.free_records_refs && lead.free_records_refs.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              {lead.free_records_refs.slice(0, 3).map((ref) => (
                <button
                  key={ref}
                  type="button"
                  onClick={onOpenRecords}
                  className="rounded border border-stone-200 bg-white px-2 py-0.5 font-mono text-[11px] text-stone-600 hover:border-stone-400 hover:text-stone-900"
                >
                  {ref}
                </button>
              ))}
            </div>
          )}
        </div>

        {primaryDetail?.doa_check.self_approved && (
          <div
            className={`rounded-md px-2.5 py-1.5 ${
              primaryDetail.doa_check.active_delegations.length > 0
                ? 'bg-amber-100/70 text-amber-900'
                : 'bg-rose-50 text-rose-800'
            }`}
          >
            {primaryDetail.doa_check.active_delegations.length > 0
              ? `Self-approved under active delegation (${primaryDetail.doa_check.active_delegations[0].valid_from} to ${primaryDetail.doa_check.active_delegations[0].valid_to}).`
              : 'Self-approved with no active delegation on this date.'}
          </div>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>
      )}

      {/* Primary Focused Request Card ("Ask for Less: 1 Entry First") */}
      <div className="overflow-hidden rounded-xl border border-stone-200 bg-white">
        <div className="flex items-center justify-between border-b border-stone-100 px-5 py-3">
          <span className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
            Recommended 1-Unit Request
          </span>
          <span className="text-xs text-stone-400">Returns all linked vendor, payment &amp; approval files</span>
        </div>

        {loading ? (
          <div className="px-5 py-10 text-center text-sm text-stone-500">Loading recommended entry...</div>
        ) : primaryRow ? (
          <div className="p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-sm font-semibold text-stone-900">{primaryRow.entry_id}</span>
                  <span className="font-mono text-xs text-stone-500 tabular-nums">{primaryRow.posting_date}</span>
                  <span className="rounded bg-stone-100 px-1.5 py-0.5 text-xs text-stone-600">{primaryRow.source}</span>
                </div>
                <div className="text-sm text-stone-700">{primaryRow.memo}</div>
                <div className="text-xs text-stone-500">
                  Preparer: {primaryRow.preparer || 'SYSTEM'}
                  {primaryRow.approver ? ` · Approver: ${primaryRow.approver}` : ' · Auto-matched'}
                </div>
              </div>

              <div className="text-right">
                <div className="font-mono text-base font-semibold text-stone-900 tabular-nums">
                  {fmtMoney(primaryRow.total_debit)}
                </div>
                <div className="mt-0.5 text-xs font-medium">
                  {primaryRow.pbc_cached ? (
                    <span className="text-emerald-700">Already retrieved · 0 units</span>
                  ) : (
                    <span className="text-amber-700">1 metered unit</span>
                  )}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-stone-100 pt-4">
              <div className="text-xs text-stone-500">
                <strong className="font-medium text-stone-800">
                  {selectedIds.length} {selectedIds.length === 1 ? 'entry' : 'entries'} selected
                </strong>
                {' · '}
                {newBillable.length === 0 ? (
                  <span className="text-emerald-700">0 new units</span>
                ) : (
                  <span className="font-mono text-amber-800">
                    {newBillable.length} {newBillable.length === 1 ? 'unit' : 'units'} to be billed
                  </span>
                )}
              </div>

              <button
                disabled={selectedIds.length === 0 || requesting}
                onClick={handleRequestOrOpen}
                className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-stone-800 disabled:opacity-40"
              >
                {requesting ? (
                  'Requesting documents...'
                ) : newBillable.length === 0 ? (
                  <>
                    <ShieldCheck className="h-4 w-4" /> Open Documents <ArrowRight className="h-4 w-4" />
                  </>
                ) : (
                  <>
                    <Lock className="h-4 w-4" /> Request {newBillable.length}{' '}
                    {newBillable.length === 1 ? 'Unit' : 'Units'} &amp; Inspect <ArrowRight className="h-4 w-4" />
                  </>
                )}
              </button>
            </div>
          </div>
        ) : (
          <div className="px-5 py-8 text-center text-sm text-stone-500">No entries found for this lead.</div>
        )}

        {/* Collapsible Secondary Picker for Other Cluster Entries */}
        {otherRows.length > 0 && (
          <div className="border-t border-stone-100">
            <button
              type="button"
              onClick={() => setShowOtherEntries((v) => !v)}
              className="flex w-full items-center justify-between bg-stone-50/50 px-5 py-2.5 text-xs font-medium text-stone-500 transition hover:text-stone-900"
            >
              <span className="inline-flex items-center gap-1.5">
                {showOtherEntries ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                Choose a different or additional entry ({otherRows.length} more in cluster)
              </span>
              <span className="text-[11px] text-stone-400">
                Up to {MAX_PBC_IDS_PER_REQUEST} entries per request, 1 unit each
              </span>
            </button>

            {showOtherEntries && (
              <div className="divide-y divide-stone-100 border-t border-stone-100">
                {atCap && (
                  <div className="bg-stone-50/60 px-5 py-2 text-[11px] text-stone-500">
                    {MAX_PBC_IDS_PER_REQUEST} of {MAX_PBC_IDS_PER_REQUEST} selected. Unselect one to pick another.
                  </div>
                )}
                {rows.map((r) => {
                  const checked = selectedIds.includes(r.entry_id);
                  const locked = !checked && atCap;
                  return (
                    <label
                      key={r.entry_id}
                      aria-disabled={locked || undefined}
                      className={`flex items-center justify-between gap-3 px-5 py-2.5 text-xs transition ${
                        locked
                          ? 'cursor-not-allowed opacity-50'
                          : checked
                            ? 'cursor-pointer bg-stone-50'
                            : 'cursor-pointer hover:bg-stone-50/40'
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <span
                          className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                            checked ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300 bg-white'
                          }`}
                        >
                          {checked && <Check className="h-3 w-3" />}
                        </span>
                        <input
                          type="checkbox"
                          checked={checked}
                          disabled={locked}
                          onChange={() => toggleId(r.entry_id)}
                          className="sr-only"
                        />
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold text-stone-900">{r.entry_id}</span>
                            <span className="font-mono text-stone-400">{r.posting_date}</span>
                            {r.recommended && (
                              <span className="rounded bg-stone-200 px-1.5 py-0.5 text-[10px] font-medium text-stone-700">
                                Recommended
                              </span>
                            )}
                          </div>
                          <div className="truncate text-stone-500">{r.memo}</div>
                        </div>
                      </div>
                      <div className="shrink-0 text-right">
                        <div className="font-mono font-medium text-stone-900 tabular-nums">
                          {fmtMoney(r.total_debit)}
                        </div>
                        <div className={r.pbc_cached ? 'text-emerald-700' : 'text-amber-700'}>
                          {r.pbc_cached ? 'Ready' : '1 unit'}
                        </div>
                      </div>
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Quiet Zero-Unit Clear Option */}
      {lead && (
        <div className="pt-1">
          {!showClearBox ? (
            <button
              type="button"
              onClick={() => setShowClearBox(true)}
              className="text-xs font-medium text-stone-500 underline-offset-4 hover:text-stone-900 hover:underline"
            >
              Looks legitimate from free records — mark as cleared without spending a unit
            </button>
          ) : (
            <div className="flex items-center gap-2 rounded-xl border border-stone-200 bg-white p-2.5">
              <input
                value={clearNote}
                onChange={(e) => setClearNote(e.target.value)}
                placeholder="Brief note why this lead is innocent..."
                className="flex-1 px-2 text-xs text-stone-900 placeholder-stone-400 focus:outline-none"
              />
              <button
                type="button"
                onClick={() => onClearLead(lead.lead_id, clearNote.trim() || 'Cleared after free-record review')}
                className="rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-stone-800"
              >
                Confirm Clear
              </button>
              <button
                type="button"
                onClick={() => setShowClearBox(false)}
                className="px-2 text-xs text-stone-500 hover:text-stone-900"
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
