import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  FileCode2,
  FileText,
  Flame,
  Layers,
  Lock,
  PlusCircle,
  Search,
  ShieldAlert,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { api } from '../api';
import type { DatasetName, EntryDetail, PBCDocument } from '../types';

interface Props {
  dataset: DatasetName;
  entryId: string;
  onSelectEntry: (entryId: string) => void;
  onPBCFetched: () => void;
  onAddToCase: (txId: string, docIds: string[], personHint?: string) => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

export const WorkbenchView: React.FC<Props> = ({
  dataset,
  entryId,
  onSelectEntry,
  onPBCFetched,
  onAddToCase,
}) => {
  const [inputId, setInputId] = useState(entryId);
  const [detail, setDetail] = useState<EntryDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [fetchingPBC, setFetchingPBC] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedDoc, setSelectedDoc] = useState<PBCDocument | null>(null);
  const [viewMode, setViewMode] = useState<'rendered' | 'parsed'>('rendered');
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  useEffect(() => {
    setInputId(entryId);
    if (!entryId) return;
    let active = true;
    setLoading(true);
    setError(null);
    setStatusMsg(null);
    api
      .getEntryDetail(dataset, entryId)
      .then((res) => {
        if (!active) return;
        setDetail(res);
        // Auto-select the highest-signal document (smoking gun or red flag first)
        const sorted = [...res.documents].sort((a, b) => (b.red_flags?.length || 0) - (a.red_flags?.length || 0));
        setSelectedDoc(sorted[0] || null);
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [dataset, entryId]);

  const handleFetchPBC = async () => {
    if (!detail) return;
    setFetchingPBC(true);
    setError(null);
    try {
      const res = await api.fetchPBC(dataset, [detail.entry.entry_id]);
      setStatusMsg(
        res.metered_units_spent_now === 0
          ? `Served ${detail.entry.entry_id} from local SQLite cache (0 metered units spent).`
          : `Fetched ${res.documents.length} PBC documents (${res.metered_units_spent_now} metered unit billed; cached forever).`,
      );
      const updated = await api.getEntryDetail(dataset, detail.entry.entry_id);
      setDetail(updated);
      const sorted = [...updated.documents].sort((a, b) => (b.red_flags?.length || 0) - (a.red_flags?.length || 0));
      setSelectedDoc(sorted[0] || null);
      onPBCFetched();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setFetchingPBC(false);
    }
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (inputId.trim()) onSelectEntry(inputId.trim());
  };

  const renderDocPreview = (doc: PBCDocument) => {
    const rawUrl = api.documentRawUrl(dataset, doc.document_id);
    const ct = (doc.content_type || '').toLowerCase();
    const isImage = ct.startsWith('image/') || /\.(png|jpg|jpeg|webp)$/i.test(doc.filename);
    const isPdf = ct.includes('pdf') || /\.pdf$/i.test(doc.filename);
    const isHtml = ct.includes('html') || /\.html?$/i.test(doc.filename);

    if (viewMode === 'rendered' && (isHtml || isPdf || isImage)) {
      if (isImage) {
        return (
          <div className="flex flex-col items-center justify-center rounded-lg border border-slate-800 bg-slate-950 p-3">
            <img src={rawUrl} alt={doc.filename} className="max-h-[460px] rounded object-contain" />
          </div>
        );
      }
      return (
        <iframe
          title={doc.filename}
          src={rawUrl}
          className="h-[480px] w-full rounded-lg border border-slate-700 bg-white"
        />
      );
    }

    return (
      <pre className="max-h-[480px] overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3.5 font-mono text-xs leading-relaxed whitespace-pre-wrap text-slate-200">
        {doc.parsed?.text || '(No extracted text available)'}
      </pre>
    );
  };

  return (
    <div className="space-y-4">
      {/* Entry Jumper Bar */}
      <form
        onSubmit={handleSearchSubmit}
        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/90 px-4 py-3"
      >
        <div className="flex items-center gap-2">
          <Search className="h-4 w-4 text-cyan-400" />
          <input
            value={inputId}
            onChange={(e) => setInputId(e.target.value)}
            placeholder="Jump to Entry ID (e.g. GJ-2025-0010262)"
            className="w-64 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-white focus:border-cyan-500 focus:outline-none"
          />
          <button
            type="submit"
            className="rounded-lg bg-cyan-500/20 px-3 py-1.5 text-xs font-semibold text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/30"
          >
            Load Entry
          </button>
        </div>

        {detail && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                const flaggedDocs = detail.documents
                  .filter((d) => d.red_flags.length > 0 || /payee_setup|account_holder|change_history|correspondence|claim_form|expense_receipt|goods_receipt/.test(d.filename))
                  .map((d) => d.document_id);
                const suspectHint =
                  detail.smoking_guns.find((s) => s.linked_person)?.linked_person?.person_id ||
                  detail.entry.preparer_id ||
                  undefined;
                onAddToCase(detail.entry.entry_id, flaggedDocs.slice(0, 6), suspectHint);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-500/20 px-3 py-1.5 text-xs font-semibold text-rose-200 ring-1 ring-rose-500/40 hover:bg-rose-500/30"
            >
              <PlusCircle className="h-3.5 w-3.5" /> Add Entry & Key Docs to Case Builder
            </button>
          </div>
        )}
      </form>

      {error && (
        <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200">
          {error}
        </div>
      )}
      {statusMsg && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-950/30 px-4 py-2.5 text-xs text-emerald-200">
          {statusMsg}
        </div>
      )}

      {loading && <div className="py-12 text-center text-sm text-slate-400">Loading forensic entry dossier...</div>}

      {!loading && !detail && (
        <div className="rounded-xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-400">
          Select a lead from the Triage Queue or enter a journal entry ID above to inspect its ledger lines, DOA controls, and PBC source documents.
        </div>
      )}

      {!loading && detail && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          {/* LEFT PANE: Ledger Entry + DOA + Trap Checks + Related */}
          <div className="space-y-4 xl:col-span-5">
            {/* Entry Metadata */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-mono text-base font-bold text-cyan-300">{detail.entry.entry_id}</div>
                  <div className="text-xs text-slate-400">
                    {detail.entry.posting_date} · {detail.entry.source} · Doc <span className="font-mono text-slate-200">{detail.entry.doc_num || '-'}</span>
                  </div>
                </div>
                <div className="text-right">
                  <div className="font-mono text-lg font-bold text-emerald-300">
                    {fmtMoney(detail.entry.total_debit)}
                  </div>
                  <div className="text-[11px] text-slate-400">{detail.entry.line_count} journal lines</div>
                </div>
              </div>
              <div className="mt-3 rounded-lg bg-slate-950/80 px-3 py-2 text-xs text-slate-200">
                {detail.entry.memo}
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                  <div className="text-[10px] font-semibold text-slate-500 uppercase">Preparer</div>
                  <div className="mt-0.5 font-medium text-slate-200">{detail.entry.preparer || 'SYSTEM'}</div>
                  <div className="font-mono text-[11px] text-slate-400">{detail.entry.preparer_id || 'automated'}</div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                  <div className="text-[10px] font-semibold text-slate-500 uppercase">Approver</div>
                  <div className="mt-0.5 font-medium text-slate-200">{detail.entry.approver || '(Auto / None)'}</div>
                  <div className="font-mono text-[11px] text-slate-400">
                    {detail.entry.approver_id || '-'}
                    {detail.doa_check.approver_limit !== null &&
                      ` · Limit ${detail.doa_check.approver_limit >= 1e12 ? 'Unlimited' : fmtMoney(detail.doa_check.approver_limit)}`}
                  </div>
                </div>
              </div>

              {/* Control & DOA Flags */}
              <div className="mt-3 flex flex-wrap gap-2">
                {detail.doa_check.self_approved && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-semibold ${
                      detail.doa_check.active_delegations.length > 0
                        ? 'bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/40'
                        : 'bg-rose-500/20 text-rose-200 ring-1 ring-rose-500/40'
                    }`}
                  >
                    <ShieldAlert className="h-3.5 w-3.5" />
                    {detail.doa_check.active_delegations.length > 0
                      ? 'Self-Approved (Delegation Active)'
                      : 'UNAUTHORIZED Self-Approval (No Delegation!)'}
                  </span>
                )}
                {detail.doa_check.over_limit && detail.doa_check.active_delegations.length === 0 && (
                  <span className="inline-flex items-center gap-1 rounded-md bg-rose-500/20 px-2 py-1 text-[11px] font-semibold text-rose-200 ring-1 ring-rose-500/40">
                    <AlertTriangle className="h-3.5 w-3.5" /> Exceeds Authority Limit
                  </span>
                )}
                {detail.pbc_cached ? (
                  <span className="inline-flex items-center gap-1 rounded-md bg-emerald-500/15 px-2 py-1 text-[11px] font-medium text-emerald-300 ring-1 ring-emerald-500/30">
                    <ShieldCheck className="h-3.5 w-3.5" /> PBC Cached ({detail.documents.length} docs · 0u)
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-md bg-amber-500/15 px-2 py-1 text-[11px] font-medium text-amber-300 ring-1 ring-amber-500/30">
                    <Lock className="h-3.5 w-3.5" /> PBC Not Fetched (1u cost)
                  </span>
                )}
              </div>
            </div>

            {/* Automated Smoking Guns on this Entry */}
            {detail.smoking_guns.length > 0 && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 p-3.5 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-bold text-rose-200">
                  <Flame className="h-4 w-4 text-rose-400" /> SMOKING GUNS DETECTED ({detail.smoking_guns.length})
                </div>
                {detail.smoking_guns.map((sg, i) => (
                  <div key={i} className="rounded-lg bg-slate-950/70 p-2.5 text-xs">
                    <div className="font-semibold text-rose-200">{sg.label}</div>
                    <div className="mt-0.5 text-slate-300">{sg.detail}</div>
                  </div>
                ))}
              </div>
            )}

            {/* Guilty-vs-Innocent Look-Alike Trap Warnings */}
            {detail.trap_warnings.length > 0 && (
              <div className="rounded-xl border border-amber-500/35 bg-amber-950/20 p-3.5 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-bold text-amber-200">
                  <AlertTriangle className="h-4 w-4 text-amber-400" /> GUILTY-VS-INNOCENT TRAP CHECK
                </div>
                {detail.trap_warnings.map((t, i) => (
                  <div key={i} className="rounded-lg bg-slate-950/60 p-2.5 text-xs">
                    <div className="font-semibold text-amber-200">{t.label}</div>
                    <div className="mt-0.5 text-slate-300">{t.detail}</div>
                  </div>
                ))}
              </div>
            )}

            {/* Journal Lines Table */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-200">
                <Layers className="h-3.5 w-3.5 text-cyan-400" /> General Ledger Lines
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-[10px] text-slate-500 uppercase">
                    <tr>
                      <th className="py-1.5 pr-2">#</th>
                      <th className="py-1.5 pr-2">Account</th>
                      <th className="py-1.5 pr-2 text-right">Debit</th>
                      <th className="py-1.5 text-right">Credit</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono text-[11px]">
                    {detail.lines.map((l) => (
                      <tr key={l.line_no}>
                        <td className="py-1.5 pr-2 text-slate-500">{l.line_no}</td>
                        <td className="py-1.5 pr-2 font-sans text-slate-200">{l.account_clean}</td>
                        <td className="py-1.5 pr-2 text-right text-emerald-300">
                          {l.debit > 0 ? fmtMoney(l.debit) : '-'}
                        </td>
                        <td className="py-1.5 text-right text-cyan-300">
                          {l.credit > 0 ? fmtMoney(l.credit) : '-'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Related Entries */}
            {detail.related_entries.length > 0 && (
              <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4">
                <div className="mb-2 text-xs font-semibold text-slate-200">
                  Related Ledger Entries ({detail.related_entries.length})
                </div>
                <div className="space-y-1.5">
                  {detail.related_entries.map((rel) => (
                    <button
                      key={rel.entry_id}
                      onClick={() => onSelectEntry(rel.entry_id)}
                      className="flex w-full items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-2 text-left text-xs transition hover:border-cyan-500/40"
                    >
                      <div className="min-w-0 pr-2">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold text-cyan-300">{rel.entry_id}</span>
                          <span className="text-[11px] text-slate-400">{rel.posting_date}</span>
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">{rel.source}</span>
                          {rel.pbc_cached && (
                            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">cached</span>
                          )}
                        </div>
                        <div className="truncate text-[11px] text-slate-400">{rel.memo}</div>
                      </div>
                      <span className="shrink-0 font-mono text-xs font-semibold text-slate-200">
                        {fmtMoney(rel.total_debit)}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* RIGHT PANE: Evidence Locker & Inline Source Document Viewer */}
          <div className="space-y-4 xl:col-span-7">
            <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
                <div>
                  <h2 className="text-sm font-semibold text-white">
                    PBC Evidence Locker ({detail.documents.length} source documents)
                  </h2>
                  <p className="text-xs text-slate-400">
                    Cache-first protection: once fetched, documents are stored locally and never billed again.
                  </p>
                </div>
                <button
                  onClick={handleFetchPBC}
                  disabled={fetchingPBC}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition disabled:opacity-50 ${
                    detail.pbc_cached
                      ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-500/40 hover:bg-emerald-500/30'
                      : 'bg-amber-500/20 text-amber-200 ring-1 ring-amber-500/40 hover:bg-amber-500/30'
                  }`}
                >
                  <Zap className="h-3.5 w-3.5" />
                  {fetchingPBC
                    ? 'Fetching PBC Bundle...'
                    : detail.pbc_cached
                      ? 'Reload from Local Cache (0 units)'
                      : 'Fetch Surgical PBC Bundle (Costs 1 Metered Unit)'}
                </button>
              </div>

              {detail.documents.length === 0 ? (
                <div className="py-14 text-center">
                  <Lock className="mx-auto h-8 w-8 text-slate-600" />
                  <p className="mt-3 text-sm font-medium text-slate-300">
                    No PBC documents cached for {detail.entry.entry_id} yet
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    Click the button above to request the supporting PBC bundle (invoices, correspondence, change history, payee setup, registry extract). Costs exactly 1 metered unit.
                  </p>
                </div>
              ) : (
                <div className="mt-3 space-y-3">
                  {/* Document Selector Pills */}
                  <div className="flex flex-wrap gap-1.5">
                    {detail.documents.map((doc) => {
                      const active = selectedDoc?.document_id === doc.document_id;
                      const hasSG = doc.red_flags.some((f) => f.severity === 'smoking_gun');
                      const hasFlag = doc.red_flags.length > 0;
                      return (
                        <button
                          key={doc.document_id}
                          onClick={() => setSelectedDoc(doc)}
                          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 font-mono text-[11px] transition ${
                            active
                              ? 'border-cyan-400 bg-cyan-500/20 text-cyan-100'
                              : hasSG
                                ? 'border-rose-500/50 bg-rose-950/30 text-rose-200 hover:border-rose-400'
                                : hasFlag
                                  ? 'border-amber-500/40 bg-amber-950/20 text-amber-200 hover:border-amber-400'
                                  : 'border-slate-800 bg-slate-950/70 text-slate-300 hover:border-slate-700'
                          }`}
                        >
                          {hasSG ? (
                            <Flame className="h-3 w-3 text-rose-400" />
                          ) : hasFlag ? (
                            <AlertTriangle className="h-3 w-3 text-amber-400" />
                          ) : (
                            <FileText className="h-3 w-3 text-slate-500" />
                          )}
                          {doc.filename}
                        </button>
                      );
                    })}
                  </div>

                  {/* Active Document Inspector */}
                  {selectedDoc && (
                    <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className="font-mono text-xs font-semibold text-white">{selectedDoc.filename}</div>
                          <div className="font-mono text-[11px] text-slate-400">
                            {selectedDoc.document_id} · {selectedDoc.content_type}
                            {selectedDoc.parsed?.ocr_used && ' · OCR Extracted'}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            onClick={() => setViewMode('rendered')}
                            className={`rounded-md px-2.5 py-1 text-[11px] font-medium ${
                              viewMode === 'rendered'
                                ? 'bg-cyan-500/20 text-cyan-200'
                                : 'bg-slate-800 text-slate-400 hover:text-slate-200'
                            }`}
                          >
                            <FileText className="mr-1 inline h-3 w-3" /> Original Source
                          </button>
                          <button
                            onClick={() => setViewMode('parsed')}
                            className={`rounded-md px-2.5 py-1 text-[11px] font-medium ${
                              viewMode === 'parsed'
                                ? 'bg-cyan-500/20 text-cyan-200'
                                : 'bg-slate-800 text-slate-400 hover:text-slate-200'
                            }`}
                          >
                            <FileCode2 className="mr-1 inline h-3 w-3" /> Parsed / OCR Text
                          </button>
                          <a
                            href={api.documentRawUrl(dataset, selectedDoc.document_id)}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-md bg-slate-800 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
                          >
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                      </div>

                      {selectedDoc.red_flags.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {selectedDoc.red_flags.map((f, idx) => (
                            <span
                              key={idx}
                              className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-semibold ${
                                f.severity === 'smoking_gun'
                                  ? 'bg-rose-500/25 text-rose-200 ring-1 ring-rose-500/50'
                                  : 'bg-amber-500/20 text-amber-200 ring-1 ring-amber-500/40'
                              }`}
                            >
                              {f.severity === 'smoking_gun' ? (
                                <Flame className="h-3 w-3" />
                              ) : (
                                <CheckCircle2 className="h-3 w-3" />
                              )}
                              {f.label}
                            </span>
                          ))}
                        </div>
                      )}

                      {renderDocPreview(selectedDoc)}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
