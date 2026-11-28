import React, { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ExternalLink,
  FileText,
  Send,
  Sparkles,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import type { Accusation, DatasetName, StaffMember } from '../types';
import type { PersonAssessment } from './Step3InspectEvidence';

interface Props {
  dataset: DatasetName;
  staffList: StaffMember[];
  initialTxIds: string[];
  initialDocIds: string[];
  assessments: Record<string, PersonAssessment>;
  initialMode: 'dossier' | 'draft';
  onModeChange?: (mode: 'dossier' | 'draft') => void;
  onInspectEntry: (entryId: string) => void;
  onAccusationsChanged: () => void;
  onResetCaseDraft: () => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

export const Step4Dossier: React.FC<Props> = ({
  dataset,
  staffList,
  initialTxIds,
  initialDocIds,
  assessments,
  initialMode,
  onModeChange,
  onInspectEntry,
  onAccusationsChanged,
  onResetCaseDraft,
}) => {
  const [mode, setMode] = useState<'dossier' | 'draft'>(initialMode);
  const [accusations, setAccusations] = useState<Accusation[]>([]);
  const [loadingAcc, setLoadingAcc] = useState(true);

  // Draft form state
  const [staffQuery, setStaffQuery] = useState('');
  const [selectedPerson, setSelectedPerson] = useState<StaffMember | null>(null);
  const [txInput, setTxInput] = useState('');
  const [docInput, setDocInput] = useState('');
  const [reasoning, setReasoning] = useState('');
  const [drafting, setDrafting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; msg: string } | null>(null);
  const [previewDoc, setPreviewDoc] = useState<{ document_id: string; filename: string; content_type?: string } | null>(null);
  const [previewHtml, setPreviewHtml] = useState<string | null>(null);

  useEffect(() => {
    setPreviewHtml(null);
    if (!previewDoc) return;
    const isHtml =
      (previewDoc.content_type || '').toLowerCase().includes('html') || /\.html?$/i.test(previewDoc.filename);
    if (!isHtml) return;
    let active = true;
    fetch(api.documentRawUrl(dataset, previewDoc.document_id))
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((raw) => {
        if (!active) return;
        const boostStyle =
          '<style>html{font-size:12pt !important;}body{padding:24px 28px !important;background:#ffffff !important;}</style>';
        setPreviewHtml(raw.includes('</head>') ? raw.replace('</head>', `${boostStyle}</head>`) : `${boostStyle}${raw}`);
      })
      .catch(() => {
        if (active) setPreviewHtml(null);
      });
    return () => {
      active = false;
    };
  }, [dataset, previewDoc?.document_id]);

  const loadAccusations = () => {
    setLoadingAcc(true);
    api
      .getAccusations(dataset)
      .then((res) => setAccusations(res.accusations || []))
      .catch(() => setAccusations([]))
      .finally(() => setLoadingAcc(false));
  };

  useEffect(() => {
    loadAccusations();
  }, [dataset]);

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  useEffect(() => {
    if (initialTxIds.length > 0) setTxInput(Array.from(new Set(initialTxIds)).join(', '));
    if (initialDocIds.length > 0) setDocInput(Array.from(new Set(initialDocIds)).join(', '));
    const markedSuspect = Object.values(assessments).find((a) => a.status === 'suspect');
    if (markedSuspect && staffList.length) {
      const found = staffList.find((s) => s.person_id === markedSuspect.person_id);
      if (found) setSelectedPerson(found);
    }
  }, [initialTxIds, initialDocIds, assessments, staffList]);

  const txList = txInput.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
  const docList = docInput.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);

  const innocentNotes = Object.values(assessments).filter((a) => a.status === 'innocent');

  const filteredStaff = useMemo(() => {
    const q = staffQuery.trim().toLowerCase();
    if (!q) return [];
    return staffList
      .filter(
        (s) =>
          s.name.toLowerCase().includes(q) ||
          s.person_id.toLowerCase().includes(q) ||
          s.employee_no.toLowerCase().includes(q) ||
          s.title.toLowerCase().includes(q),
      )
      .slice(0, 12);
  }, [staffList, staffQuery]);

  const handleSuggestDraft = async () => {
    if (!selectedPerson) return;
    setDrafting(true);
    setFeedback(null);
    try {
      const res = await api.draftReasoning(dataset, {
        person_id: selectedPerson.person_id,
        transaction_ids: txList,
        document_ids: docList,
      });
      let text = res.reasoning;
      if (innocentNotes.length > 0) {
        text +=
          '\n\nOthers reviewed and ruled out as innocent:\n' +
          innocentNotes
            .map((a) => `- ${a.name} (${a.person_id}): ${a.note || 'Performing normal job duties with no personal gain.'}`)
            .join('\n');
      }
      setReasoning(text);
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    } finally {
      setDrafting(false);
    }
  };

  const validChecklist = {
    person: Boolean(selectedPerson),
    txs: txList.length >= 1 && txList.length <= 100,
    docs: docList.length >= 1 && docList.length <= 20,
    reason: reasoning.trim().length >= 50 && reasoning.trim().length <= 4000,
  };
  const allValid = validChecklist.person && validChecklist.txs && validChecklist.docs && validChecklist.reason;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPerson || !allValid) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      const res = await api.submitAccusation(dataset, {
        name: selectedPerson.name,
        employee_id: selectedPerson.employee_no || selectedPerson.person_id,
        transaction_ids: txList,
        document_ids: docList,
        reasoning: reasoning.trim(),
      });
      setFeedback({
        ok: res.correct !== false,
        msg: res.message || `Accusation submitted (${res.accusation_id}).`,
      });
      loadAccusations();
      onAccusationsChanged();
      if (res.correct !== false) {
        onResetCaseDraft();
      }
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    } finally {
      setSubmitting(false);
    }
  };

  const handleWithdraw = async (id: string) => {
    try {
      await api.withdrawAccusation(dataset, id);
      loadAccusations();
      onAccusationsChanged();
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    }
  };

  const standingCases = accusations.filter((a) => a.correct === true || (dataset === 'final' && !a.withdrawn));
  const wrongCases = accusations.filter((a) => a.correct === false);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Header + Segmented Mode Toggle */}
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-stone-200 pb-5">
        <div>
          <p className="text-sm font-medium tracking-wide text-stone-500 uppercase">
            Stage 4 of 4 · Conclusion to Source
          </p>
          <h1 className="mt-1 text-3xl font-semibold tracking-tight text-stone-900">
            {mode === 'dossier' ? 'Filed Audit Dossiers' : 'Draft Formal Accusation'}
          </h1>
          <p className="mt-1 text-base text-stone-600">
            {mode === 'dossier'
              ? 'Walk from each conclusion directly back to the cited ledger entries and original PBC records.'
              : 'Review your pinned evidence, edit the written reasoning, and submit only when the records prove knowing involvement.'}
          </p>
        </div>

        <div className="flex rounded-lg border border-stone-200 bg-white p-1 text-sm">
          <button
            onClick={() => {
              setMode('dossier');
              onModeChange?.('dossier');
            }}
            className={`rounded-md px-3.5 py-1.5 font-medium transition ${
              mode === 'dossier' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
            }`}
          >
            Filed Dossiers ({standingCases.length})
          </button>
          <button
            onClick={() => {
              setMode('draft');
              onModeChange?.('draft');
            }}
            className={`rounded-md px-3.5 py-1.5 font-medium transition ${
              mode === 'draft' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
            }`}
          >
            Draft New Verdict
          </button>
        </div>
      </div>

      {/* MODE 1: FILED DOSSIERS (CONCLUSION -> SOURCE WALKTHROUGH) */}
      {mode === 'dossier' ? (
        <div className="space-y-4">
          {loadingAcc ? (
            <div className="py-12 text-center text-base text-stone-500">Loading filed dossiers...</div>
          ) : standingCases.length === 0 ? (
            <div className="rounded-xl border border-dashed border-stone-300 bg-white p-12 text-center">
              <p className="text-base font-medium text-stone-700">No filed dossiers on {dataset} yet.</p>
              <p className="mt-1 text-sm text-stone-500">
                Inspect a lead, pin its proving documents in Step 3, then draft your verdict here.
              </p>
              <button
                onClick={() => setMode('draft')}
                className="mt-4 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white"
              >
                Draft First Verdict
              </button>
            </div>
          ) : (
            standingCases.map((acc, idx) => (
              <article
                key={acc.accusation_id}
                className="rounded-xl border border-stone-200 bg-white p-6 space-y-5"
              >
                {/* Conclusion Header */}
                <div className="flex flex-wrap items-start justify-between gap-4 border-b border-stone-100 pb-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm text-stone-400">CASE {String(idx + 1).padStart(2, '0')}</span>
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-sm font-medium text-emerald-800">
                        <CheckCircle2 className="h-3 w-3" />
                        {acc.correct === true ? 'Confirmed' : 'Standing'}
                      </span>
                      <span className="font-mono text-sm text-stone-500">{acc.employee_id}</span>
                    </div>
                    <h2 className="mt-1 text-2xl font-semibold text-stone-900">{acc.name}</h2>
                  </div>

                  <div className="flex items-center gap-4">
                    <div className="text-right">
                      <div className="font-mono text-lg font-semibold text-stone-900 tabular-nums">
                        {fmtMoney(acc.total_amount || 0)}
                      </div>
                      <div className="text-sm text-stone-500">
                        {acc.transaction_ids?.length || 0} entries · {acc.cited_documents?.length || 0} documents
                      </div>
                    </div>
                    {dataset === 'final' && !acc.withdrawn && (
                      <button
                        onClick={() => handleWithdraw(acc.accusation_id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-stone-200 px-2.5 py-1.5 text-sm font-medium text-stone-600 hover:border-rose-300 hover:text-rose-700"
                      >
                        <Trash2 className="h-3.5 w-3.5" /> Withdraw
                      </button>
                    )}
                  </div>
                </div>

                {/* Written Reasoning */}
                <div>
                  <div className="text-sm font-semibold tracking-wide text-stone-500 uppercase">
                    Auditor’s Conclusion &amp; Reasoning
                  </div>
                  <p className="mt-1.5 text-base leading-relaxed whitespace-pre-wrap text-stone-800">
                    {acc.reasoning || acc.message || 'Accusation filed.'}
                  </p>
                </div>

                {/* Source Trail: Ledger Entries -> Original PBC Documents */}
                <div className="grid grid-cols-1 gap-4 border-t border-stone-100 pt-4 md:grid-cols-2">
                  <div>
                    <div className="mb-2 text-sm font-semibold tracking-wide text-stone-500 uppercase">
                      Cited Ledger Entries (Click to Open in Step 3)
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {(acc.entry_summaries || []).slice(0, 10).map((e) => (
                        <button
                          key={e.entry_id}
                          onClick={() => onInspectEntry(e.entry_id)}
                          className="rounded-md border border-stone-200 bg-stone-50 px-2.5 py-1 font-mono text-sm text-stone-800 transition hover:border-stone-900 hover:bg-white"
                        >
                          {e.entry_id} <span className="text-stone-400">· {fmtMoney(e.total_debit)}</span>
                        </button>
                      ))}
                      {(acc.entry_summaries?.length || 0) > 10 && (
                        <span className="self-center font-mono text-sm text-stone-400">
                          +{(acc.entry_summaries?.length || 0) - 10} more
                        </span>
                      )}
                    </div>
                  </div>

                  <div>
                    <div className="mb-2 text-sm font-semibold tracking-wide text-stone-500 uppercase">
                      Original PBC Records (Click to View Source)
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {(acc.cited_documents || []).map((d) => (
                        <button
                          key={d.document_id}
                          onClick={() => setPreviewDoc(d)}
                          className="inline-flex items-center gap-1.5 rounded-md border border-stone-200 bg-stone-50 px-2.5 py-1 font-mono text-sm text-stone-800 transition hover:border-stone-900 hover:bg-white"
                        >
                          <FileText className="h-3 w-3 text-stone-500" />
                          {d.filename}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </article>
            ))
          )}

          {wrongCases.length > 0 && (
            <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-4">
              <div className="text-sm font-semibold text-stone-500 uppercase">
                Earlier Practice False Accusations ({wrongCases.length})
              </div>
              <div className="mt-2 flex flex-wrap gap-2">
                {wrongCases.map((w) => (
                  <span
                    key={w.accusation_id}
                    className="inline-flex items-center gap-1 rounded-full border border-stone-200 bg-white px-2.5 py-1 text-sm text-stone-600"
                  >
                    <XCircle className="h-3.5 w-3.5 text-rose-500" /> {w.name} ({w.employee_id})
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        /* MODE 2: INTERACTIVE VERDICT BUILDER */
        <form onSubmit={handleSubmit} className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="space-y-5 rounded-xl border border-stone-200 bg-white p-6 lg:col-span-8">
            {feedback && (
              <div
                className={`rounded-lg border px-4 py-3 text-sm ${
                  feedback.ok
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                    : 'border-rose-200 bg-rose-50 text-rose-900'
                }`}
              >
                {feedback.msg}
              </div>
            )}

            {/* 1. Suspect */}
            <div className="space-y-2">
              <label className="text-sm font-semibold text-stone-900">1. Responsible Person</label>
              {selectedPerson ? (
                <div className="flex items-center justify-between rounded-lg border border-stone-300 bg-stone-50 px-3.5 py-2.5 text-sm">
                  <div>
                    <span className="font-semibold text-stone-900">{selectedPerson.name}</span>
                    <span className="ml-2 font-mono text-stone-500">
                      {selectedPerson.person_id} · #{selectedPerson.employee_no}
                    </span>
                    <div className="text-sm text-stone-500">
                      {selectedPerson.title} · {selectedPerson.department}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedPerson(null)}
                    className="text-sm text-stone-500 hover:text-stone-900"
                  >
                    Change
                  </button>
                </div>
              ) : (
                <div className="space-y-1.5">
                  <input
                    value={staffQuery}
                    onChange={(e) => setStaffQuery(e.target.value)}
                    placeholder="Search staff directory by name, person ID, or title..."
                    className="w-full rounded-lg border border-stone-300 px-3 py-2 text-sm focus:border-stone-900 focus:outline-none"
                  />
                  {filteredStaff.length > 0 && (
                    <div className="max-h-44 divide-y divide-stone-100 overflow-y-auto rounded-lg border border-stone-200">
                      {filteredStaff.map((s) => (
                        <button
                          key={s.person_id}
                          type="button"
                          onClick={() => {
                            setSelectedPerson(s);
                            setStaffQuery('');
                          }}
                          className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-stone-50"
                        >
                          <span>
                            <strong className="text-stone-900">{s.name}</strong>{' '}
                            <span className="font-mono text-stone-400">{s.person_id}</span>
                          </span>
                          <span className="text-stone-500">{s.title}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* 2. Transaction & Document IDs */}
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="space-y-1.5">
                <label className="text-sm font-semibold text-stone-900">
                  2. Cited Ledger Entries ({txList.length})
                </label>
                <textarea
                  rows={3}
                  value={txInput}
                  onChange={(e) => setTxInput(e.target.value)}
                  placeholder="GJ-2025-0010262, ..."
                  className="w-full rounded-lg border border-stone-300 p-2.5 font-mono text-sm focus:border-stone-900 focus:outline-none"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-sm font-semibold text-stone-900">
                  3. Pinned PBC Document IDs ({docList.length})
                </label>
                <textarea
                  rows={3}
                  value={docInput}
                  onChange={(e) => setDocInput(e.target.value)}
                  placeholder="doc-..., ..."
                  className="w-full rounded-lg border border-stone-300 p-2.5 font-mono text-sm focus:border-stone-900 focus:outline-none"
                />
              </div>
            </div>

            {/* 3. Reasoning */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label className="text-sm font-semibold text-stone-900">
                  4. Written Reasoning (50 to 4,000 characters · Read by Judges)
                </label>
                <button
                  type="button"
                  disabled={!selectedPerson || drafting}
                  onClick={handleSuggestDraft}
                  className="inline-flex items-center gap-1 rounded-md border border-stone-300 bg-stone-50 px-2.5 py-1 text-sm font-medium text-stone-800 hover:border-stone-900 disabled:opacity-40"
                >
                  <Sparkles className="h-3 w-3" /> {drafting ? 'Drafting...' : 'Suggest Draft from Pinned Evidence'}
                </button>
              </div>
              <textarea
                rows={7}
                value={reasoning}
                onChange={(e) => setReasoning(e.target.value)}
                placeholder="Explain how the cited ledger entries, PBC documents, and company records tie this person to the fraud — and why innocent staff around them are not to blame..."
                className="w-full rounded-lg border border-stone-300 p-3 text-base leading-relaxed focus:border-stone-900 focus:outline-none"
              />
              <div className="text-right font-mono text-sm text-stone-400">
                {reasoning.trim().length} of 4,000 characters
              </div>
            </div>
          </div>

          {/* Right: Pre-Submission Audit Sign-Off Checklist */}
          <div className="space-y-4 lg:col-span-4">
            <div className="rounded-xl border border-stone-200 bg-white p-5 space-y-4">
              <div className="text-sm font-semibold text-stone-900">Audit Sign-Off Checklist</div>
              <ul className="space-y-2.5 text-sm">
                {[
                  [validChecklist.person, 'Responsible person identified (name and employee ID)'],
                  [validChecklist.txs, `1 to 100 ledger entry numbers cited (${txList.length})`],
                  [validChecklist.docs, `1 to 20 received documents pinned (${docList.length})`],
                  [validChecklist.reason, 'Plain-text reasoning (50 to 4,000 characters)'],
                ].map(([ok, label], i) => (
                  <li key={i} className="flex items-start gap-2">
                    <CheckCircle2
                      className={`mt-0.5 h-4 w-4 shrink-0 ${ok ? 'text-emerald-700' : 'text-stone-300'}`}
                    />
                    <span className={ok ? 'text-stone-800' : 'text-stone-500'}>{label as string}</span>
                  </li>
                ))}
              </ul>

              {innocentNotes.length > 0 && (
                <div className="rounded-lg bg-stone-50 p-3 text-sm">
                  <div className="font-semibold text-stone-700">Ruled Out as Innocent:</div>
                  <ul className="mt-1 space-y-1 text-sm text-stone-600">
                    {innocentNotes.map((a) => (
                      <li key={a.person_id}>
                        • <strong>{a.name}</strong>: {a.note || 'Doing normal job'}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <button
                type="submit"
                disabled={!allValid || submitting}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-stone-900 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-stone-800 disabled:opacity-40"
              >
                <Send className="h-3.5 w-3.5" />
                {submitting ? 'Submitting...' : `Submit Formal Accusation (${dataset.toUpperCase()})`}
              </button>
              <p className="text-sm leading-relaxed text-stone-500">
                Unsupported accusations penalize points. Verify every cited source document directly before submitting.
              </p>
            </div>
          </div>
        </form>
      )}

      {/* Clean Source Document Preview Modal */}
      {previewDoc && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-6 backdrop-blur-[1px]"
          onClick={() => setPreviewDoc(null)}
        >
          <div
            className="flex h-[84vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-stone-200 bg-white shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-stone-200 px-5 py-3.5">
              <div>
                <div className="font-mono text-base font-semibold text-stone-900">{previewDoc.filename}</div>
                <div className="font-mono text-sm text-stone-500">{previewDoc.document_id}</div>
              </div>
              <div className="flex items-center gap-2">
                <a
                  href={api.documentRawUrl(dataset, previewDoc.document_id)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-lg border border-stone-200 px-3 py-1.5 text-sm font-medium text-stone-700 hover:border-stone-400"
                >
                  Open Raw <ExternalLink className="h-3.5 w-3.5" />
                </a>
                <button
                  onClick={() => setPreviewDoc(null)}
                  className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-900"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            {previewHtml ? (
              <iframe
                title={previewDoc.filename}
                srcDoc={previewHtml}
                sandbox="allow-same-origin"
                className="flex-1 bg-white"
              />
            ) : (
              <iframe
                title={previewDoc.filename}
                src={api.documentRawUrl(dataset, previewDoc.document_id)}
                className="flex-1 bg-white"
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
};
