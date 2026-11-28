import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  FileText,
  Lock,
  ShieldCheck,
} from 'lucide-react';
import { api } from '../api';
import { expandShorthand, extractEntityName } from '../leadFormatter';
import type { DatasetName, EntryDetail, Lead } from '../types';

interface Props {
  dataset: DatasetName;
  lead: Lead | null;
  directEntryId: string | null;
  onBack: () => void;
  onClearLead: (leadId: string, note: string) => void;
  onProceedToInspect: (entryId: string, allSelectedIds: string[]) => void;
  onPBCFetched: () => void;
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
  directEntryId,
  onBack,
  onClearLead,
  onProceedToInspect,
  onPBCFetched,
  onOpenRecords,
}) => {
  const [rows, setRows] = useState<CandidateRow[]>([]);
  const [primaryDetail, setPrimaryDetail] = useState<EntryDetail | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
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
    if (candidateIds.length === 0) {
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);

    // Default to ONLY the single highest-signal entry ("Ask for less")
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

  const toggleId = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const cachedSelected = selectedIds.filter((id) => rows.find((r) => r.entry_id === id)?.pbc_cached);
  const newBillable = selectedIds.filter((id) => !rows.find((r) => r.entry_id === id)?.pbc_cached);

  const handleRequestOrOpen = async () => {
    if (selectedIds.length === 0) return;
    setError(null);
    if (newBillable.length === 0) {
      onProceedToInspect(selectedIds[0], selectedIds);
      return;
    }
    setRequesting(true);
    try {
      await api.fetchPBC(dataset, selectedIds);
      onPBCFetched();
      onProceedToInspect(selectedIds[0], selectedIds);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setRequesting(false);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Back + Step Header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-stone-200 pb-5">
        <div>
          <button
            onClick={onBack}
            className="mb-2 inline-flex items-center gap-1 text-sm font-medium text-stone-500 transition hover:text-stone-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Leads
          </button>
          <p className="text-sm font-medium tracking-wide text-stone-500 uppercase">
            Stage 2 of 4 · Decide Which Documents to Request (Ask for Less)
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-stone-900">
            {lead ? extractEntityName(lead) : `Entry ${directEntryId}`}
          </h1>
          {lead && (
            <p className="mt-1.5 max-w-3xl text-base leading-relaxed text-stone-600">
              {expandShorthand(lead.description)}
            </p>
          )}
        </div>
      </div>

      {/* Zero-Cost Context Banner (Disclosures, Delegations, Free Records) */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-stone-200 bg-white p-4">
          <div className="text-sm font-semibold text-stone-900">Free Company Record Checks (0 units)</div>
          <div className="mt-2.5 space-y-2 text-sm text-stone-600">
            {lead?.declared_disclosure && lead.declared_disclosure.length > 0 ? (
              <div className="flex items-start gap-2 rounded-lg bg-amber-50 p-2.5 text-amber-900">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                <div>
                  <strong>Disclosed interest on file:</strong> {lead.declared_disclosure[0].employee_raw} declared{' '}
                  {lead.declared_disclosure[0].supplier_name} on {lead.declared_disclosure[0].filed_on} (
                  {lead.declared_disclosure[0].nature}). Check carefully before spending PBC units!
                </div>
              </div>
            ) : (
              <div className="flex items-center gap-2 text-stone-600">
                <CheckCircle2 className="h-3.5 w-3.5 text-stone-400" />
                No related-party disclosure on file in <code className="text-stone-800">disclosures/all.csv</code>.
              </div>
            )}

            {primaryDetail?.doa_check.self_approved && (
              <div
                className={`rounded-lg p-2.5 ${
                  primaryDetail.doa_check.active_delegations.length > 0
                    ? 'bg-amber-50 text-amber-900'
                    : 'bg-rose-50 text-rose-900'
                }`}
              >
                {primaryDetail.doa_check.active_delegations.length > 0
                  ? `Self-approved while holding active delegation (${primaryDetail.doa_check.active_delegations[0].valid_from} to ${primaryDetail.doa_check.active_delegations[0].valid_to}).`
                  : 'Self-approved with NO active delegation in delegations/all.csv on this posting date.'}
              </div>
            )}

            {lead?.free_records_refs && lead.free_records_refs.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                <span className="text-stone-500">Relevant free records:</span>
                {lead.free_records_refs.map((ref) => (
                  <button
                    key={ref}
                    onClick={onOpenRecords}
                    className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 font-mono text-sm text-stone-700 hover:border-stone-400"
                  >
                    {ref}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Cost Gate Preview Card */}
        <div className="flex flex-col justify-between rounded-xl border border-stone-200 bg-white p-4">
          <div>
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-stone-900">PBC Request Gate</span>
              <span className="font-mono text-sm text-stone-500">1 entry ≈ 8–16 linked documents</span>
            </div>
            <p className="mt-1.5 text-sm leading-relaxed text-stone-600">
              Start with <strong>1 representative entry</strong>. One PBC call already returns the vendor master, change history, correspondence, payee setup, and registry extract.
            </p>
          </div>

          <div className="mt-4 flex items-center justify-between border-t border-stone-100 pt-3">
            <div className="text-base">
              <span className="font-medium text-stone-900">{selectedIds.length} selected</span>
              {newBillable.length > 0 ? (
                <>
                  <span className="mx-2 text-stone-300">·</span>
                  <span className="font-mono font-semibold text-amber-800">
                    {newBillable.length} {newBillable.length === 1 ? 'unit' : 'units'} to request
                  </span>
                </>
              ) : (
                <>
                  <span className="mx-2 text-stone-300">·</span>
                  <span className="font-medium text-emerald-700">Documents ready to inspect</span>
                </>
              )}
            </div>

            <button
              disabled={selectedIds.length === 0 || requesting}
              onClick={handleRequestOrOpen}
              className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2.5 text-base font-medium text-white transition hover:bg-stone-800 disabled:opacity-40"
            >
              {requesting ? (
                'Requesting documents...'
              ) : newBillable.length === 0 ? (
                <>
                  <ShieldCheck className="h-4 w-4" /> Open Documents <ArrowRight className="h-4 w-4" />
                </>
              ) : (
                <>
                  <Lock className="h-4 w-4" /> Request Documents ({newBillable.length} {newBillable.length === 1 ? 'unit' : 'units'})
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</div>
      )}

      {/* Candidate Ledger Entries Picker */}
      <div className="overflow-hidden rounded-xl border border-stone-200 bg-white">
        <div className="flex items-center justify-between border-b border-stone-200 bg-stone-50/70 px-5 py-3">
          <span className="text-sm font-semibold text-stone-700">
            Select Ledger Entries to Request ({rows.length} shown)
          </span>
          <span className="text-sm text-stone-500">Recommended entry pre-selected</span>
        </div>

        {loading ? (
          <div className="px-5 py-10 text-center text-sm text-stone-500">Loading ledger entries...</div>
        ) : (
          <div className="divide-y divide-stone-100">
            {rows.map((r) => {
              const checked = selectedIds.includes(r.entry_id);
              return (
                <label
                  key={r.entry_id}
                  className={`flex cursor-pointer items-center justify-between gap-4 px-5 py-3.5 transition ${
                    checked ? 'bg-stone-50' : 'hover:bg-stone-50/50'
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-3.5">
                    <span
                      className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border transition ${
                        checked ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300 bg-white'
                      }`}
                    >
                      {checked && <Check className="h-3 w-3" />}
                    </span>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleId(r.entry_id)}
                      className="sr-only"
                    />
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-sm font-semibold text-stone-900">{r.entry_id}</span>
                        <span className="font-mono text-sm text-stone-500 tabular-nums">{r.posting_date}</span>
                        <span className="rounded bg-stone-100 px-1.5 py-0.5 text-xs text-stone-600">{r.source}</span>
                        {r.recommended && (
                          <span className="rounded-full bg-stone-900 px-2 py-0.5 text-xs font-medium text-white">
                            Recommended 1st pull
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 truncate text-sm text-stone-700">{r.memo}</div>
                      <div className="text-sm text-stone-500">
                        Preparer: {r.preparer || 'SYSTEM'} {r.approver ? `· Approver: ${r.approver}` : '· Auto-matched'}
                      </div>
                    </div>
                  </div>

                  <div className="shrink-0 text-right">
                    <div className="font-mono text-sm font-semibold text-stone-900 tabular-nums">
                      {fmtMoney(r.total_debit)}
                    </div>
                    <div className="mt-1 font-mono text-sm">
                      {r.pbc_cached ? (
                        <span className="font-sans font-medium text-emerald-700">Available to inspect</span>
                      ) : (
                        <span className="text-amber-700">1 metered unit</span>
                      )}
                    </div>
                  </div>
                </label>
              );
            })}
          </div>
        )}
      </div>

      {/* Optional Clear Lead without spending PBC */}
      {lead && (
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          {!showClearBox ? (
            <button
              onClick={() => setShowClearBox(true)}
              className="text-sm font-medium text-stone-500 underline-offset-4 hover:text-stone-900 hover:underline"
            >
              Looks legitimate from free records — mark lead as Cleared without requesting PBC
            </button>
          ) : (
            <div className="flex w-full items-center gap-2 rounded-xl border border-stone-200 bg-white p-3">
              <FileText className="h-4 w-4 text-stone-400" />
              <input
                value={clearNote}
                onChange={(e) => setClearNote(e.target.value)}
                placeholder="Brief audit note why this lead is innocent (e.g. disclosed on register, valid delegation)..."
                className="flex-1 text-sm text-stone-900 placeholder-stone-400 focus:outline-none"
              />
              <button
                onClick={() => onClearLead(lead.lead_id, clearNote.trim() || 'Cleared after free-record review')}
                className="rounded-lg bg-stone-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-stone-800"
              >
                Confirm Clear
              </button>
              <button
                onClick={() => setShowClearBox(false)}
                className="rounded-lg px-2.5 py-1.5 text-sm text-stone-500 hover:text-stone-900"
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
