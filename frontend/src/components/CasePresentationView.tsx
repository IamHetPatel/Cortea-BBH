import React, { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ExternalLink,
  FileText,
  Flame,
  Gavel,
  Presentation,
  Send,
  Sparkles,
  Trash2,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import type { Accusation, DatasetName, StaffMember } from '../types';

interface DraftSeed {
  personId?: string;
  transactionIds: string[];
  documentIds: string[];
}

interface Props {
  dataset: DatasetName;
  presentationMode: boolean;
  onTogglePresentation: (v: boolean) => void;
  draftSeed: DraftSeed | null;
  onInspectEntry: (entryId: string) => void;
  onAccusationsChanged: () => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

export const CasePresentationView: React.FC<Props> = ({
  dataset,
  presentationMode,
  onTogglePresentation,
  draftSeed,
  onInspectEntry,
  onAccusationsChanged,
}) => {
  const [accusations, setAccusations] = useState<Accusation[]>([]);
  const [staff, setStaff] = useState<StaffMember[]>([]);
  const [staffQuery, setStaffQuery] = useState('');
  const [selectedPerson, setSelectedPerson] = useState<StaffMember | null>(null);
  const [txInput, setTxInput] = useState('');
  const [docInput, setDocInput] = useState('');
  const [reasoning, setReasoning] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; msg: string } | null>(null);
  const [previewDoc, setPreviewDoc] = useState<{ document_id: string; filename: string } | null>(null);

  const loadData = () => {
    api.getAccusations(dataset).then((res) => setAccusations(res.accusations || [])).catch(() => setAccusations([]));
    api.getStaff(dataset).then((res) => setStaff(res.staff || [])).catch(() => setStaff([]));
  };

  useEffect(() => {
    loadData();
  }, [dataset]);

  useEffect(() => {
    if (!draftSeed) return;
    if (draftSeed.transactionIds.length) {
      setTxInput((prev) => {
        const merged = Array.from(new Set([...prev.split(/[\s,]+/).filter(Boolean), ...draftSeed.transactionIds]));
        return merged.join(', ');
      });
    }
    if (draftSeed.documentIds.length) {
      setDocInput((prev) => {
        const merged = Array.from(new Set([...prev.split(/[\s,]+/).filter(Boolean), ...draftSeed.documentIds]));
        return merged.join(', ');
      });
    }
    if (draftSeed.personId && staff.length) {
      const found = staff.find((s) => s.person_id === draftSeed.personId);
      if (found) setSelectedPerson(found);
    }
  }, [draftSeed, staff]);

  const filteredStaff = useMemo(() => {
    const q = staffQuery.trim().toLowerCase();
    if (!q) return staff.slice(0, 25);
    return staff
      .filter(
        (s) =>
          s.name.toLowerCase().includes(q) ||
          s.person_id.toLowerCase().includes(q) ||
          s.title.toLowerCase().includes(q) ||
          s.department.toLowerCase().includes(q),
      )
      .slice(0, 25);
  }, [staff, staffQuery]);

  const txList = txInput.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
  const docList = docInput.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);

  const handleAutoDraft = async () => {
    if (!selectedPerson) return;
    setDrafting(true);
    setFeedback(null);
    try {
      const res = await api.draftReasoning(dataset, {
        person_id: selectedPerson.person_id,
        transaction_ids: txList,
        document_ids: docList,
      });
      setReasoning(res.reasoning);
      setFeedback({
        ok: true,
        msg: `Drafted evidence-backed narrative (${res.smoking_gun_count} smoking guns, ${fmtMoney(res.total_amount)} cited).`,
      });
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    } finally {
      setDrafting(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPerson || txList.length === 0 || docList.length === 0 || reasoning.trim().length < 10) {
      setFeedback({ ok: false, msg: 'Select a suspect, at least 1 transaction_id, 1 document_id, and reasoning.' });
      return;
    }
    setSubmitting(true);
    setFeedback(null);
    try {
      const res = await api.submitAccusation(dataset, {
        name: selectedPerson.name,
        employee_id: selectedPerson.person_id,
        transaction_ids: txList,
        document_ids: docList,
        reasoning: reasoning.trim(),
      });
      setFeedback({
        ok: res.correct !== false,
        msg: res.message || `Accusation filed (${res.accusation_id}).`,
      });
      loadData();
      onAccusationsChanged();
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    } finally {
      setSubmitting(false);
    }
  };

  const handleWithdraw = async (accId: string) => {
    try {
      await api.withdrawAccusation(dataset, accId);
      setFeedback({ ok: true, msg: `Withdrew accusation ${accId}.` });
      loadData();
      onAccusationsChanged();
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    }
  };

  const confirmedCases = accusations.filter((a) => a.correct === true || (dataset === 'final' && !a.withdrawn));

  return (
    <div className="space-y-4">
      {/* Mode Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/90 px-4 py-3">
        <div className="flex items-center gap-2">
          <button
            onClick={() => onTogglePresentation(true)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
              presentationMode
                ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-500/40'
                : 'bg-slate-800/80 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Presentation className="h-3.5 w-3.5" /> Judge Presentation Mode (Conclusion → Source)
          </button>
          <button
            onClick={() => onTogglePresentation(false)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
              !presentationMode
                ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
                : 'bg-slate-800/80 text-slate-400 hover:text-slate-200'
            }`}
          >
            <Gavel className="h-3.5 w-3.5" /> Case Builder & Accusation Log ({accusations.length})
          </button>
        </div>
        <div className="text-xs text-slate-400">
          {dataset === 'final'
            ? 'Final dataset supports withdrawing accusations before deadline.'
            : 'Practice dataset gives immediate verification feedback.'}
        </div>
      </div>

      {/* PRESENTATION MODE: Conclusion -> Automated Proof -> Ledger -> Original Source */}
      {presentationMode ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-emerald-500/30 bg-gradient-to-r from-emerald-950/30 via-slate-900 to-cyan-950/30 p-5">
            <h2 className="text-lg font-bold text-white">
              Executive Forensic Walkthrough — {confirmedCases.length} Verified Case{confirmedCases.length === 1 ? '' : 's'}
            </h2>
            <p className="mt-1 text-xs text-slate-300">
              Every conclusion below links directly back to its automated cross-document smoking gun, underlying general ledger entries, and original PBC source files.
            </p>
          </div>

          {confirmedCases.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-400">
              No standing/confirmed cases yet on <strong>{dataset}</strong>. Switch to Case Builder to file a verified case.
            </div>
          ) : (
            <div className="space-y-4">
              {confirmedCases.map((acc, idx) => (
                <div
                  key={acc.accusation_id}
                  className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 shadow-lg"
                >
                  {/* Step 1: Conclusion */}
                  <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-4">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="rounded-md bg-emerald-500/20 px-2 py-0.5 font-mono text-xs font-bold text-emerald-300 ring-1 ring-emerald-500/40">
                          CASE #{idx + 1} · {acc.correct === true ? 'CONFIRMED CULPRIT' : 'STANDING CASE'}
                        </span>
                        <span className="font-mono text-xs text-slate-400">{acc.employee_id || ''}</span>
                      </div>
                      <h3 className="mt-1.5 text-xl font-bold text-white">{acc.name}</h3>
                    </div>
                    <div className="text-right">
                      <div className="text-[11px] text-slate-400 uppercase">Cited Materiality</div>
                      <div className="font-mono text-xl font-bold text-emerald-300">
                        {fmtMoney(acc.total_amount || 0)}
                      </div>
                      <div className="text-[11px] text-slate-400">
                        {acc.transaction_ids?.length || 0} ledger entries · {acc.cited_documents?.length || 0} source docs
                      </div>
                    </div>
                  </div>

                  {/* Step 2: Narrative + Automated Smoking Guns */}
                  <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
                    <div className="space-y-2">
                      <div className="text-[11px] font-semibold tracking-wider text-cyan-300 uppercase">
                        1. Forensic Conclusion & Modus Operandi
                      </div>
                      <div className="rounded-lg bg-slate-950/80 p-3.5 text-xs leading-relaxed whitespace-pre-wrap text-slate-200">
                        {acc.reasoning || acc.message || 'Verified accusation on record.'}
                      </div>
                    </div>

                    <div className="space-y-2">
                      <div className="text-[11px] font-semibold tracking-wider text-rose-300 uppercase">
                        2. Automated Cross-Document Smoking Guns
                      </div>
                      {acc.smoking_guns && acc.smoking_guns.length > 0 ? (
                        <div className="space-y-2">
                          {acc.smoking_guns.map((sg, i) => (
                            <div
                              key={i}
                              className="rounded-lg border border-rose-500/30 bg-rose-950/25 p-3 text-xs"
                            >
                              <div className="flex items-center gap-1.5 font-semibold text-rose-200">
                                <Flame className="h-3.5 w-3.5 text-rose-400" /> {sg.label}
                              </div>
                              <div className="mt-1 text-slate-300">{sg.detail}</div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
                          Supported by cited PBC change history, bank notices, and correspondence below.
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Step 3 & 4: Source Ledger Entries & Original PBC Source Documents */}
                  <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
                    <div>
                      <div className="mb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                        3. Source General Ledger Entries (Click to Inspect)
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {(acc.entry_summaries || []).slice(0, 12).map((e) => (
                          <button
                            key={e.entry_id}
                            onClick={() => onInspectEntry(e.entry_id)}
                            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-left font-mono text-[11px] transition hover:border-cyan-400"
                          >
                            <span className="font-semibold text-cyan-300">{e.entry_id}</span>
                            <span className="ml-1.5 text-slate-400">{e.posting_date}</span>
                            <span className="ml-1.5 text-emerald-300">{fmtMoney(e.total_debit)}</span>
                          </button>
                        ))}
                      </div>
                    </div>

                    <div>
                      <div className="mb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
                        4. Original PBC Source Records (One-Click Preview)
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {(acc.cited_documents || []).map((d) => (
                          <button
                            key={d.document_id}
                            onClick={() => setPreviewDoc(d)}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-[11px] text-slate-200 transition hover:border-emerald-400 hover:text-emerald-200"
                          >
                            <FileText className="h-3 w-3 text-emerald-400" />
                            {d.filename}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        /* CASE BUILDER MODE */
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          <form
            onSubmit={handleSubmit}
            className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/90 p-5 xl:col-span-7"
          >
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-bold text-white">Build & Submit Forensic Accusation</h2>
              <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[11px] text-amber-300">
                Verify personal financial gain before filing!
              </span>
            </div>

            {feedback && (
              <div
                className={`rounded-lg border px-3 py-2 text-xs ${
                  feedback.ok
                    ? 'border-emerald-500/40 bg-emerald-950/40 text-emerald-200'
                    : 'border-rose-500/40 bg-rose-950/40 text-rose-200'
                }`}
              >
                {feedback.msg}
              </div>
            )}

            {/* Suspect Picker */}
            <div className="space-y-2">
              <label className="text-xs font-semibold text-slate-300">1. Select Suspect from Staff Directory</label>
              <input
                value={staffQuery}
                onChange={(e) => setStaffQuery(e.target.value)}
                placeholder="Search staff by name, person_id (p-00105), title, department..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white focus:border-cyan-500 focus:outline-none"
              />
              {selectedPerson && (
                <div className="flex items-center justify-between rounded-lg border border-cyan-500/40 bg-cyan-950/25 px-3 py-2 text-xs">
                  <div>
                    <span className="font-bold text-white">{selectedPerson.name}</span>{' '}
                    <span className="font-mono text-cyan-300">
                      ({selectedPerson.person_id} · #{selectedPerson.employee_no})
                    </span>
                    <div className="text-[11px] text-slate-300">
                      {selectedPerson.title} · {selectedPerson.department} · Limit: {selectedPerson.approval_limit}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedPerson(null)}
                    className="text-xs text-slate-400 hover:text-white"
                  >
                    Clear
                  </button>
                </div>
              )}
              {staffQuery.trim() && (
                <div className="max-h-40 space-y-1 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 p-1.5">
                  {filteredStaff.map((s) => (
                    <button
                      key={s.person_id}
                      type="button"
                      onClick={() => {
                        setSelectedPerson(s);
                        setStaffQuery('');
                      }}
                      className="flex w-full items-center justify-between rounded px-2.5 py-1.5 text-left text-xs hover:bg-slate-800"
                    >
                      <span>
                        <strong className="text-slate-100">{s.name}</strong>{' '}
                        <span className="font-mono text-[11px] text-slate-400">{s.person_id}</span>
                      </span>
                      <span className="text-[11px] text-slate-400">{s.title}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="space-y-1">
                <label className="text-xs font-semibold text-slate-300">
                  2. Cited Transaction IDs ({txList.length})
                </label>
                <textarea
                  rows={3}
                  value={txInput}
                  onChange={(e) => setTxInput(e.target.value)}
                  placeholder="GJ-2025-0010262, GJ-2025-0012132..."
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 font-mono text-xs text-white focus:border-cyan-500 focus:outline-none"
                />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-semibold text-slate-300">
                  3. Cited PBC Document IDs ({docList.length})
                </label>
                <textarea
                  rows={3}
                  value={docInput}
                  onChange={(e) => setDocInput(e.target.value)}
                  placeholder="doc-15b10ff06aa39e1ec7f1, ..."
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 font-mono text-xs text-white focus:border-cyan-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-slate-300">4. Forensic Evidence Reasoning</label>
                <button
                  type="button"
                  disabled={!selectedPerson || drafting}
                  onClick={handleAutoDraft}
                  className="inline-flex items-center gap-1 rounded-md bg-cyan-500/20 px-2.5 py-1 text-[11px] font-semibold text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/30 disabled:opacity-40"
                >
                  <Sparkles className="h-3 w-3" /> {drafting ? 'Drafting...' : 'Auto-Draft from Smoking Guns'}
                </button>
              </div>
              <textarea
                rows={6}
                value={reasoning}
                onChange={(e) => setReasoning(e.target.value)}
                placeholder="Explain the scheme, how the suspect bypassed controls, and the personal financial gain proof..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 p-3 text-xs leading-relaxed text-white focus:border-cyan-500 focus:outline-none"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-rose-600 px-4 py-2.5 text-xs font-bold text-white transition hover:bg-rose-500 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {submitting ? 'Submitting Accusation...' : `Submit Formal Accusation to ${dataset.toUpperCase()} API`}
            </button>
          </form>

          {/* Existing Accusations Log */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 xl:col-span-5">
            <h2 className="mb-3 text-sm font-bold text-white">Submitted Accusations ({accusations.length})</h2>
            <div className="max-h-[540px] space-y-2.5 overflow-y-auto pr-1">
              {accusations.map((a) => (
                <div key={a.accusation_id} className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-1.5 font-semibold text-white">
                        {a.correct === true ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        ) : a.correct === false ? (
                          <XCircle className="h-4 w-4 text-rose-400" />
                        ) : (
                          <Gavel className="h-4 w-4 text-amber-400" />
                        )}
                        {a.name}
                        <span className="font-mono text-[11px] text-slate-400">{a.employee_id}</span>
                      </div>
                      <div className="mt-1 text-[11px] text-slate-400">
                        {a.transaction_ids?.length || 0} tx · {fmtMoney(a.total_amount || 0)}
                        {a.withdrawn && ' · WITHDRAWN'}
                      </div>
                    </div>
                    {dataset === 'final' && !a.withdrawn && (
                      <button
                        onClick={() => handleWithdraw(a.accusation_id)}
                        className="rounded border border-rose-500/40 bg-rose-500/15 px-2 py-1 text-[11px] text-rose-200 hover:bg-rose-500/30"
                      >
                        <Trash2 className="mr-1 inline h-3 w-3" /> Withdraw
                      </button>
                    )}
                  </div>
                  {a.reasoning && (
                    <p className="mt-2 line-clamp-3 text-[11px] text-slate-300">{a.reasoning}</p>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Inline Source Document Modal for Presentation Mode */}
      {previewDoc && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
          onClick={() => setPreviewDoc(null)}
        >
          <div
            className="flex h-[85vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
              <div>
                <div className="font-mono text-sm font-bold text-white">{previewDoc.filename}</div>
                <div className="font-mono text-xs text-slate-400">{previewDoc.document_id}</div>
              </div>
              <div className="flex items-center gap-2">
                <a
                  href={api.documentRawUrl(dataset, previewDoc.document_id)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
                >
                  Open Raw <ExternalLink className="h-3.5 w-3.5" />
                </a>
                <button
                  onClick={() => setPreviewDoc(null)}
                  className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700"
                >
                  Close
                </button>
              </div>
            </div>
            <iframe
              title={previewDoc.filename}
              src={api.documentRawUrl(dataset, previewDoc.document_id)}
              className="flex-1 bg-white"
            />
          </div>
        </div>
      )}
    </div>
  );
};
