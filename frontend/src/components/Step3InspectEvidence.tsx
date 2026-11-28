import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileCode2,
  FileText,
  Pin,
  ShieldCheck,
  Sparkles,
  UserCheck,
  UserX,
} from 'lucide-react';
import { api } from '../api';
import type { DatasetName, EntryDetail, Lead, PBCDocument, StaffMember } from '../types';

export interface PersonAssessment {
  person_id: string;
  name: string;
  roleHint: string;
  status: 'unreviewed' | 'suspect' | 'innocent';
  note: string;
}

interface Props {
  dataset: DatasetName;
  entryId: string;
  selectedDocId?: string | null;
  activeLead: Lead | null;
  staffList: StaffMember[];
  pinnedDocIds: string[];
  citedTxIds: string[];
  assessments: Record<string, PersonAssessment>;
  onTogglePinDoc: (docId: string) => void;
  onAddCitedTx: (txId: string) => void;
  onUpdateAssessment: (personId: string, patch: PersonAssessment) => void;
  onSelectDoc?: (docId: string) => void;
  onSwitchEntry: (entryId: string) => void;
  onBackToStep2: () => void;
  onClearLead: (leadId: string, note: string) => void;
  onProceedToVerdict: () => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

export const Step3InspectEvidence: React.FC<Props> = ({
  dataset,
  entryId,
  selectedDocId,
  activeLead,
  staffList,
  pinnedDocIds,
  citedTxIds,
  assessments,
  onTogglePinDoc,
  onAddCitedTx,
  onUpdateAssessment,
  onSelectDoc,
  onSwitchEntry,
  onBackToStep2,
  onClearLead,
  onProceedToVerdict,
}) => {
  const [detail, setDetail] = useState<EntryDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedDoc, setSelectedDoc] = useState<PBCDocument | null>(null);
  const [viewMode, setViewMode] = useState<'original' | 'text'>('original');
  const [showLines, setShowLines] = useState(false);
  const [showClearInput, setShowClearInput] = useState(false);
  const [clearNote, setClearNote] = useState('');
  const [analyzingDoc, setAnalyzingDoc] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);
  const [htmlSrcDoc, setHtmlSrcDoc] = useState<string | null>(null);

  useEffect(() => {
    setHtmlSrcDoc(null);
    if (!selectedDoc) return;
    const ct = (selectedDoc.content_type || '').toLowerCase();
    const isHtml = ct.includes('html') || /\.html?$/i.test(selectedDoc.filename);
    if (!isHtml) return;
    let active = true;
    fetch(api.documentRawUrl(dataset, selectedDoc.document_id))
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((raw) => {
        if (!active) return;
        const boostStyle =
          '<style>html{font-size:12pt !important;}body{padding:24px 28px !important;background:#ffffff !important;}</style>';
        const injected = raw.includes('</head>') ? raw.replace('</head>', `${boostStyle}</head>`) : `${boostStyle}${raw}`;
        setHtmlSrcDoc(injected);
      })
      .catch(() => {
        if (active) setHtmlSrcDoc(null);
      });
    return () => {
      active = false;
    };
  }, [dataset, selectedDoc?.document_id]);

  const handleAnalyzeDocAI = async (doc: PBCDocument) => {
    setAnalyzingDoc(true);
    setAiError(null);
    try {
      const res = await api.analyzeDocumentAI(dataset, doc.document_id, true);
      setDetail((prev) => {
        if (!prev) return prev;
        const docs = prev.documents.map((d) =>
          d.document_id === doc.document_id ? { ...d, parsed: res.parsed } : d,
        );
        return { ...prev, documents: docs };
      });
      setSelectedDoc((prev) =>
        prev && prev.document_id === doc.document_id ? { ...prev, parsed: res.parsed } : prev,
      );
    } catch (e: any) {
      setAiError(e.message);
    } finally {
      setAnalyzingDoc(false);
    }
  };

  const staffMap = useMemo(() => {
    const m: Record<string, StaffMember> = {};
    staffList.forEach((s) => {
      m[s.person_id] = s;
    });
    return m;
  }, [staffList]);

  useEffect(() => {
    if (!entryId) return;
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getEntryDetail(dataset, entryId)
      .then((res) => {
        if (!active) return;
        setDetail(res);
        onAddCitedTx(res.entry.entry_id);
        const sorted = [...res.documents].sort((a, b) => (b.red_flags?.length || 0) - (a.red_flags?.length || 0));
        const fromUrl = selectedDocId ? res.documents.find((d) => d.document_id === selectedDocId) : null;
        setSelectedDoc(fromUrl || sorted[0] || null);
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

  useEffect(() => {
    if (!detail) return;
    if (selectedDocId) {
      const found = detail.documents.find((d) => d.document_id === selectedDocId);
      if (found) setSelectedDoc(found);
    } else if (detail.documents.length > 0) {
      const sorted = [...detail.documents].sort((a, b) => (b.red_flags?.length || 0) - (a.red_flags?.length || 0));
      setSelectedDoc(sorted[0] || null);
    }
  }, [selectedDocId, detail]);

  // Build deduplicated list of people tied to this entry + its PBC documents
  const involvedPeople = useMemo(() => {
    if (!detail) return [];
    const people = new Map<string, { person_id: string; name: string; roleHint: string }>();
    const add = (pid: string | undefined, fallbackName: string, roleHint: string) => {
      if (!pid || !pid.startsWith('p-')) return;
      const st = staffMap[pid];
      const existing = people.get(pid);
      if (existing) {
        if (!existing.roleHint.includes(roleHint)) existing.roleHint += `, ${roleHint}`;
        return;
      }
      people.set(pid, {
        person_id: pid,
        name: st?.name || fallbackName || pid,
        roleHint: st ? `${st.title} (${roleHint})` : roleHint,
      });
    };

    if (detail.entry.preparer_id) add(detail.entry.preparer_id, detail.entry.preparer, 'Preparer');
    if (detail.entry.approver_id) add(detail.entry.approver_id, detail.entry.approver, 'Approver');
    detail.smoking_guns.forEach((sg) => {
      if (sg.linked_person) add(sg.linked_person.person_id, sg.linked_person.name, 'Linked via evidence');
    });
    detail.documents.forEach((d) => {
      (d.person_ids || []).forEach((pid) => add(pid, pid, 'Named in PBC'));
    });

    return Array.from(people.values()).slice(0, 8);
  }, [detail, staffMap]);

  const renderViewer = (doc: PBCDocument) => {
    const rawUrl = api.documentRawUrl(dataset, doc.document_id);
    const ct = (doc.content_type || '').toLowerCase();
    const isImage = ct.startsWith('image/') || /\.(png|jpg|jpeg|webp)$/i.test(doc.filename);
    const isPdf = ct.includes('pdf') || /\.pdf$/i.test(doc.filename);
    const isHtml = ct.includes('html') || /\.html?$/i.test(doc.filename);

    if (viewMode === 'original' && (isHtml || isPdf || isImage)) {
      if (isImage) {
        return (
          <div className="flex min-h-[520px] items-center justify-center rounded-lg border border-stone-200 bg-stone-50 p-4">
            <img src={rawUrl} alt={doc.filename} className="max-h-[560px] rounded shadow-sm object-contain" />
          </div>
        );
      }
      if (isHtml) {
        return htmlSrcDoc ? (
          <iframe
            title={doc.filename}
            srcDoc={htmlSrcDoc}
            sandbox="allow-same-origin"
            className="h-[600px] w-full rounded-lg border border-stone-200 bg-white"
          />
        ) : (
          <div className="flex h-[600px] items-center justify-center rounded-lg border border-stone-200 bg-stone-50 text-base text-stone-500">
            Loading document preview...
          </div>
        );
      }
      return (
        <iframe
          title={doc.filename}
          src={rawUrl}
          className="h-[600px] w-full rounded-lg border border-stone-200 bg-white"
        />
      );
    }

    return (
      <pre className="h-[580px] overflow-auto rounded-lg border border-stone-200 bg-stone-50 p-5 font-mono text-sm leading-relaxed whitespace-pre-wrap text-stone-800">
        {doc.parsed?.text || '(No extracted text available)'}
      </pre>
    );
  };

  if (loading) {
    return <div className="py-20 text-center text-base text-stone-500">Loading evidence bundle for {entryId}...</div>;
  }

  if (error || !detail) {
    return (
      <div className="mx-auto max-w-xl rounded-xl border border-stone-200 bg-white p-8 text-center">
        <p className="text-base text-stone-700">{error || 'Select a lead and request PBC documents first.'}</p>
        <button
          onClick={onBackToStep2}
          className="mt-4 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white"
        >
          Back to Step 2
        </button>
      </div>
    );
  }

  const suspectSelected = Object.values(assessments).some((a) => a.status === 'suspect');
  const verdict = detail.evidence_verdict;

  const jumpToDocument = (docId?: string | null) => {
    if (!docId) return;
    const doc = detail.documents.find((d) => d.document_id === docId);
    if (doc) {
      setSelectedDoc(doc);
      onSelectDoc?.(doc.document_id);
    }
  };

  return (
    <div className="mx-auto max-w-[1320px] space-y-5 pb-20">
      {/* Step Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 pb-4">
        <div>
          <p className="text-sm font-medium tracking-wide text-stone-500 uppercase">
            Stage 3 of 4 · Inspect Evidence and Separate Guilty from Innocent
          </p>
          <div className="mt-1 flex flex-wrap items-baseline gap-2.5">
            <h1 className="font-mono text-2xl font-semibold text-stone-900">{detail.entry.entry_id}</h1>
            <span className="font-mono text-base font-medium text-stone-700 tabular-nums">
              {fmtMoney(detail.entry.total_debit)}
            </span>
            <span className="text-sm text-stone-500">
              {detail.entry.posting_date} · {detail.entry.source} · {detail.entry.memo}
            </span>
          </div>
        </div>
        <button
          onClick={onBackToStep2}
          className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-sm font-medium text-stone-700 hover:border-stone-400"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Request another entry
        </button>
      </div>

      {/* Top Glass-Box Forensic Verdict & Exculpatory Checklist */}
      {verdict && verdict.status !== 'no_documents' && (
        <div
          className={`rounded-xl border p-4 sm:p-5 space-y-3.5 ${
            verdict.status === 'fraud_indicated'
              ? 'border-rose-200 bg-rose-50/70'
              : verdict.status === 'likely_not_fraud'
                ? 'border-emerald-200 bg-emerald-50/70'
                : 'border-amber-200 bg-amber-50/60'
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-2.5 min-w-0 flex-1">
              {verdict.status === 'fraud_indicated' ? (
                <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-700" />
              ) : verdict.status === 'likely_not_fraud' ? (
                <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700" />
              ) : (
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
              )}
              <div className="min-w-0">
                <h2
                  className={`text-base font-semibold ${
                    verdict.status === 'fraud_indicated'
                      ? 'text-rose-900'
                      : verdict.status === 'likely_not_fraud'
                        ? 'text-emerald-950'
                        : 'text-amber-950'
                  }`}
                >
                  {verdict.headline}
                </h2>
                <p
                  className={`mt-1 text-sm leading-relaxed ${
                    verdict.status === 'fraud_indicated'
                      ? 'text-rose-900/90'
                      : verdict.status === 'likely_not_fraud'
                        ? 'text-emerald-900/90'
                        : 'text-amber-900/90'
                  }`}
                >
                  {verdict.summary}
                </p>
              </div>
            </div>

            {verdict.status === 'likely_not_fraud' && activeLead && (
              <button
                type="button"
                onClick={() => onClearLead(activeLead.lead_id, verdict.summary)}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-emerald-800 px-3.5 py-2 text-sm font-medium text-white shadow-xs transition hover:bg-emerald-900"
              >
                <ShieldCheck className="h-4 w-4" />
                Clear Lead (Not Fraud)
              </button>
            )}
          </div>

          {verdict.checks.length > 0 && (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {verdict.checks.map((chk) => {
                const clickable = Boolean(chk.document_id);
                return (
                  <div
                    key={chk.code}
                    onClick={() => jumpToDocument(chk.document_id)}
                    className={`rounded-lg border bg-white/90 p-3 text-sm transition ${
                      chk.status === 'fail'
                        ? 'border-rose-200'
                        : chk.status === 'pass'
                          ? 'border-emerald-200/80'
                          : 'border-amber-200'
                    } ${clickable ? 'cursor-pointer hover:border-stone-400 hover:shadow-xs' : ''}`}
                  >
                    <div className="flex items-start gap-2">
                      {chk.status === 'fail' ? (
                        <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                      ) : chk.status === 'pass' ? (
                        <Check className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                      ) : (
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="font-semibold text-stone-900">{chk.label}</div>
                        <p className="mt-0.5 text-xs leading-relaxed text-stone-600">{chk.detail}</p>
                        {chk.filename && (
                          <div className="mt-1.5 inline-flex items-center gap-1 font-mono text-[11px] text-stone-500">
                            <FileText className="h-3 w-3 shrink-0" />
                            <span className="truncate underline decoration-stone-300 underline-offset-2">
                              {chk.filename}
                            </span>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Main Split Workspace */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* LEFT RAIL: Journal Lines + Hints + Document List + People Assessment */}
        <div className="space-y-4 lg:col-span-4">
          {/* 1. Collapsible Ledger Entry Details */}
          <div className="rounded-xl border border-stone-200 bg-white">
            <button
              onClick={() => setShowLines((v) => !v)}
              className="flex w-full items-center justify-between px-4 py-3 text-left text-sm font-semibold text-stone-800"
            >
              <span>Journal Lines ({detail.lines.length}) &amp; Related Entries ({detail.related_entries.length})</span>
              {showLines ? <ChevronUp className="h-4 w-4 text-stone-400" /> : <ChevronDown className="h-4 w-4 text-stone-400" />}
            </button>
            {showLines && (
              <div className="border-t border-stone-100 px-4 py-3 space-y-3 text-sm">
                <table className="w-full font-mono text-sm">
                  <tbody className="divide-y divide-stone-100">
                    {detail.lines.map((l) => (
                      <tr key={l.line_no}>
                        <td className="py-1 pr-2 font-sans text-stone-700">{l.account_clean}</td>
                        <td className="py-1 pr-2 text-right text-stone-900 tabular-nums">
                          {l.debit > 0 ? fmtMoney(l.debit) : ''}
                        </td>
                        <td className="py-1 text-right text-stone-500 tabular-nums">
                          {l.credit > 0 ? fmtMoney(l.credit) : ''}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {detail.related_entries.length > 0 && (
                  <div className="space-y-1 pt-2 border-t border-stone-100">
                    <div className="text-sm font-medium text-stone-500">Related ledger entries:</div>
                    <div className="flex flex-wrap gap-1.5">
                      {detail.related_entries.slice(0, 6).map((rel) => (
                        <button
                          key={rel.entry_id}
                          onClick={() => {
                            onAddCitedTx(rel.entry_id);
                            if (rel.pbc_cached) onSwitchEntry(rel.entry_id);
                          }}
                          title={`${rel.posting_date} · ${rel.source} · ${rel.memo}`}
                          className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 font-mono text-xs text-stone-700 hover:border-stone-400"
                        >
                          {rel.entry_id} ({rel.source === 'Cash Disbursements' ? 'Payment' : rel.source})
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* 2. Co-Pilot Cross-Check Hints (Non-blocking, verifiable!) */}
          {(detail.smoking_guns.length > 0 || detail.trap_warnings.length > 0) && (
            <div className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
              <div className="text-sm font-semibold text-stone-900">Co-Pilot Findings to Verify</div>
              {detail.smoking_guns.map((sg, i) => (
                <div
                  key={`sg-${i}`}
                  onClick={() => {
                    if (sg.document_id) {
                      const doc = detail.documents.find((d) => d.document_id === sg.document_id);
                      if (doc) setSelectedDoc(doc);
                    }
                  }}
                  className="cursor-pointer rounded-lg border border-rose-200 bg-rose-50/70 p-2.5 text-sm transition hover:bg-rose-50"
                >
                  <div className="flex items-start gap-1.5 font-semibold text-rose-800">
                    <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{sg.label}</span>
                  </div>
                  <p className="mt-1 leading-relaxed text-rose-900/80">{sg.detail}</p>
                </div>
              ))}
              {detail.trap_warnings.map((t, i) => (
                <div
                  key={`tr-${i}`}
                  className="rounded-lg border border-amber-200 bg-amber-50/70 p-2.5 text-sm"
                >
                  <div className="flex items-start gap-1.5 font-semibold text-amber-900">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-700" />
                    <span>{t.label}</span>
                  </div>
                  <p className="mt-1 leading-relaxed text-amber-900/80">{t.detail}</p>
                </div>
              ))}
            </div>
          )}

          {/* 3. PBC Source Documents Checklist */}
          <div className="rounded-xl border border-stone-200 bg-white overflow-hidden">
            <div className="flex items-center justify-between border-b border-stone-100 bg-stone-50/70 px-4 py-2.5">
              <span className="text-sm font-semibold text-stone-800">
                Received Documents ({detail.documents.length})
              </span>
              <span className="text-sm text-stone-500">Pin docs that prove it</span>
            </div>
            {detail.documents.length === 0 ? (
              <div className="p-4 text-base text-stone-500">
                No documents have been requested for this entry yet. Return to Stage 2 to request supporting documents.
              </div>
            ) : (
              <div className="max-h-72 divide-y divide-stone-100 overflow-y-auto">
                {detail.documents.map((doc) => {
                  const active = selectedDoc?.document_id === doc.document_id;
                  const pinned = pinnedDocIds.includes(doc.document_id);
                  const flagged = doc.red_flags.length > 0;
                  return (
                    <div
                      key={doc.document_id}
                      onClick={() => {
                        setSelectedDoc(doc);
                        onSelectDoc?.(doc.document_id);
                      }}
                      className={`flex cursor-pointer items-center justify-between gap-2 px-3.5 py-2.5 transition ${
                        active ? 'bg-stone-100' : 'hover:bg-stone-50'
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <FileText
                          className={`h-3.5 w-3.5 shrink-0 ${
                            flagged ? 'text-rose-600' : 'text-stone-400'
                          }`}
                        />
                        <div className="min-w-0">
                          <div className="truncate font-mono text-sm font-medium text-stone-900">
                            {doc.filename}
                          </div>
                          {flagged && (
                            <div className="truncate text-xs text-rose-700">{doc.red_flags[0].label}</div>
                          )}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onTogglePinDoc(doc.document_id);
                        }}
                        title={pinned ? 'Pinned as evidence' : 'Pin document to case'}
                        className={`shrink-0 rounded-md p-1.5 transition ${
                          pinned
                            ? 'bg-stone-900 text-white'
                            : 'text-stone-400 hover:bg-stone-200 hover:text-stone-800'
                        }`}
                      >
                        <Pin className="h-3 w-3" />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* 4. People Triage: Guilty vs Innocent (Official Instructions Requirement!) */}
          <div className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
            <div>
              <div className="text-sm font-semibold text-stone-900">Who Is Responsible?</div>
              <p className="mt-0.5 text-sm text-stone-500">
                Mark who knowingly committed fraud vs. innocent employees simply doing their job.
              </p>
            </div>

            <div className="space-y-2.5">
              {involvedPeople.map((p) => {
                const attr = detail.person_attributions?.find((a) => a.person_id === p.person_id);
                const cur = assessments[p.person_id] || {
                  ...p,
                  status: 'unreviewed' as const,
                  note: '',
                };
                return (
                  <div key={p.person_id} className="rounded-lg border border-stone-200 bg-stone-50/50 p-3 space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate text-sm font-semibold text-stone-900">{p.name}</span>
                          {attr && (
                            <span
                              className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                                attr.classification === 'strong_suspect'
                                  ? 'bg-rose-100 text-rose-800'
                                  : attr.classification === 'suspect'
                                    ? 'bg-amber-100 text-amber-900'
                                    : attr.classification === 'keyer_only'
                                      ? 'bg-emerald-50 text-emerald-800'
                                      : 'bg-stone-200/70 text-stone-700'
                              }`}
                            >
                              {attr.classification_label}
                            </span>
                          )}
                        </div>
                        <div className="truncate text-xs text-stone-500">
                          <span className="font-mono">{p.person_id}</span> · {p.roleHint}
                        </div>
                      </div>
                      <div className="flex shrink-0 gap-1">
                        <button
                          type="button"
                          onClick={() =>
                            onUpdateAssessment(p.person_id, {
                              ...cur,
                              status: cur.status === 'suspect' ? 'unreviewed' : 'suspect',
                            })
                          }
                          className={`inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-semibold transition ${
                            cur.status === 'suspect'
                              ? 'bg-rose-700 text-white'
                              : 'border border-stone-200 bg-white text-stone-600 hover:border-rose-300 hover:text-rose-700'
                          }`}
                        >
                          <UserX className="h-3 w-3" /> Suspect
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            onUpdateAssessment(p.person_id, {
                              ...cur,
                              status: cur.status === 'innocent' ? 'unreviewed' : 'innocent',
                            })
                          }
                          className={`inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-semibold transition ${
                            cur.status === 'innocent'
                              ? 'bg-emerald-700 text-white'
                              : 'border border-stone-200 bg-white text-stone-600 hover:border-emerald-300 hover:text-emerald-700'
                          }`}
                        >
                          <UserCheck className="h-3 w-3" /> Innocent
                        </button>
                      </div>
                    </div>
                    {attr && (attr.benefit.length > 0 || attr.knowledge.length > 0) && (
                      <div className="space-y-1 border-t border-stone-200/70 pt-2 text-xs text-stone-700">
                        {attr.benefit.length > 0 && (
                          <div>
                            <strong className="text-rose-800">Personal benefit:</strong> {attr.benefit[0]}
                          </div>
                        )}
                        {attr.knowledge.length > 0 && (
                          <div>
                            <strong className="text-stone-900">Knowledge / action:</strong> {attr.knowledge[0]}
                          </div>
                        )}
                      </div>
                    )}
                    {cur.status !== 'unreviewed' && (
                      <input
                        value={cur.note}
                        onChange={(e) => onUpdateAssessment(p.person_id, { ...cur, note: e.target.value })}
                        placeholder={
                          cur.status === 'innocent'
                            ? 'Why not to blame (e.g. just keyed invoice as AP clerk)...'
                            : 'How documents tie this person to the fraud...'
                        }
                        className="w-full rounded border border-stone-200 bg-white px-2.5 py-1.5 text-sm text-stone-800 placeholder-stone-400 focus:border-stone-900 focus:outline-none"
                      />
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* RIGHT MAIN PANE: Distraction-Free Source Document Viewer */}
        <div className="lg:col-span-8">
          <div className="rounded-xl border border-stone-200 bg-white p-5 space-y-4">
            {selectedDoc ? (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-100 pb-3.5">
                  <div className="min-w-0">
                    <div className="truncate font-mono text-base font-semibold text-stone-900">
                      {selectedDoc.filename}
                    </div>
                    <div className="font-mono text-sm text-stone-500">
                      {selectedDoc.document_id} · {selectedDoc.content_type}
                      {selectedDoc.parsed?.ocr_used && ' · OCR extracted'}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex rounded-lg border border-stone-200 bg-stone-50 p-0.5 text-sm">
                      <button
                        onClick={() => setViewMode('original')}
                        className={`rounded-md px-2.5 py-1 font-medium transition ${
                          viewMode === 'original' ? 'bg-white text-stone-900 shadow-xs' : 'text-stone-500'
                        }`}
                      >
                        <FileText className="mr-1 inline h-3 w-3" /> Original
                      </button>
                      <button
                        onClick={() => setViewMode('text')}
                        className={`rounded-md px-2.5 py-1 font-medium transition ${
                          viewMode === 'text' ? 'bg-white text-stone-900 shadow-xs' : 'text-stone-500'
                        }`}
                      >
                        <FileCode2 className="mr-1 inline h-3 w-3" /> Extracted Text
                      </button>
                    </div>

                    <a
                      href={api.documentRawUrl(dataset, selectedDoc.document_id)}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-lg border border-stone-200 p-1.5 text-stone-500 hover:border-stone-400 hover:text-stone-900"
                      title="Open original file in new tab"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>

                    <button
                      type="button"
                      disabled={analyzingDoc}
                      onClick={() => handleAnalyzeDocAI(selectedDoc)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-stone-50 px-3 py-1.5 text-sm font-medium text-stone-800 transition hover:border-stone-900 hover:bg-white disabled:opacity-40"
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      {analyzingDoc
                        ? 'Analyzing...'
                        : selectedDoc.parsed?.vision_extraction || selectedDoc.parsed?.ai_analysis
                          ? 'Re-run AI Read'
                          : 'AI Read'}
                    </button>

                    <button
                      onClick={() => onTogglePinDoc(selectedDoc.document_id)}
                      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                        pinnedDocIds.includes(selectedDoc.document_id)
                          ? 'bg-stone-900 text-white'
                          : 'border border-stone-300 bg-white text-stone-800 hover:border-stone-900'
                      }`}
                    >
                      {pinnedDocIds.includes(selectedDoc.document_id) ? (
                        <>
                          <Check className="h-3.5 w-3.5" /> Pinned to Case
                        </>
                      ) : (
                        <>
                          <Pin className="h-3.5 w-3.5" /> Pin as Evidence
                        </>
                      )}
                    </button>
                  </div>
                </div>

                {selectedDoc.red_flags.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedDoc.red_flags.map((rf, i) => (
                      <span
                        key={i}
                        className="rounded-full bg-rose-50 px-2.5 py-0.5 text-sm font-medium text-rose-800"
                      >
                        {rf.label}
                      </span>
                    ))}
                  </div>
                )}

                {aiError && (
                  <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800">
                    {aiError}
                  </div>
                )}

                {/* Grounded Gemini Vision Structured Extraction (for scanned/photo receipts) */}
                {selectedDoc.parsed?.vision_extraction && (
                  <div className="rounded-xl border border-stone-200 bg-stone-50 p-4 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-stone-900">
                        Gemini Vision Extraction
                      </span>
                      {selectedDoc.parsed.vision_extraction.is_cropped_or_partial && (
                        <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-900">
                          Partially cropped image — inspect visually
                        </span>
                      )}
                    </div>
                    <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
                      <div>
                        <div className="text-xs text-stone-500">Merchant</div>
                        <div className="font-medium text-stone-900">
                          {selectedDoc.parsed.vision_extraction.merchant_or_issuer || 'Not visible'}
                        </div>
                      </div>
                      <div>
                        <div className="text-xs text-stone-500">Date</div>
                        <div className="font-mono text-stone-900">
                          {selectedDoc.parsed.vision_extraction.date || 'Not visible'}
                        </div>
                      </div>
                      <div>
                        <div className="text-xs text-stone-500">Payment Method</div>
                        <div className="text-stone-900">
                          {selectedDoc.parsed.vision_extraction.payment_method || 'Not visible'}
                        </div>
                      </div>
                      <div>
                        <div className="text-xs text-stone-500">Extracted Total</div>
                        <div className="font-mono font-semibold text-stone-900">
                          {selectedDoc.parsed.vision_extraction.total != null
                            ? fmtMoney(selectedDoc.parsed.vision_extraction.total)
                            : 'Not visible'}
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* Grounded Gemini Semantic Correspondence / Document Analysis */}
                {selectedDoc.parsed?.ai_analysis && (
                  <div className="rounded-xl border border-stone-200 bg-stone-50 p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-stone-900">
                        AI Semantic Review (Verbatim-Grounded)
                      </span>
                      <div className="flex flex-wrap gap-1.5">
                        {(selectedDoc.parsed.ai_analysis.forensic_labels || []).map((lbl, idx) => (
                          <span
                            key={idx}
                            className="rounded-full border border-stone-200 bg-white px-2.5 py-0.5 text-xs font-medium text-stone-700"
                          >
                            {lbl}
                          </span>
                        ))}
                      </div>
                    </div>
                    {selectedDoc.parsed.ai_analysis.summary && (
                      <p className="text-sm leading-relaxed text-stone-700">
                        {selectedDoc.parsed.ai_analysis.summary}
                      </p>
                    )}
                    {(selectedDoc.parsed.ai_analysis.suspicious_signals || []).map((sig, i) => (
                      <div key={`sus-${i}`} className="rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-sm">
                        <div className="font-semibold text-rose-900">{sig.label}</div>
                        <blockquote className="mt-1 border-l-2 border-rose-300 pl-2.5 font-mono text-xs text-rose-900/90">
                          “{sig.quote}”
                        </blockquote>
                        <p className="mt-1 text-stone-700">{sig.explanation}</p>
                      </div>
                    ))}
                    {(selectedDoc.parsed.ai_analysis.innocent_context || []).map((inn, i) => (
                      <div key={`inn-${i}`} className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3 text-sm">
                        <div className="font-semibold text-emerald-900">{inn.label}</div>
                        <blockquote className="mt-1 border-l-2 border-emerald-300 pl-2.5 font-mono text-xs text-emerald-900/90">
                          “{inn.quote}”
                        </blockquote>
                        <p className="mt-1 text-stone-700">{inn.explanation}</p>
                      </div>
                    ))}
                  </div>
                )}

                {renderViewer(selectedDoc)}
              </>
            ) : (
              <div className="py-24 text-center text-base text-stone-500">
                Select a document from the left list to inspect its contents.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Sticky Bottom Auditor Decision Bar */}
      <div className="fixed right-0 bottom-0 left-0 z-30 border-t border-stone-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1320px] flex-wrap items-center justify-between gap-3 px-6 py-3">
          <div className="flex items-center gap-3">
            {activeLead && !showClearInput && (
              <button
                onClick={() => setShowClearInput(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 px-3 py-1.5 text-sm font-medium text-stone-600 transition hover:border-emerald-400 hover:text-emerald-800"
              >
                <ShieldCheck className="h-3.5 w-3.5" /> Clear Lead as Innocent
              </button>
            )}
            {activeLead && showClearInput && (
              <div className="flex items-center gap-2">
                <input
                  value={clearNote}
                  onChange={(e) => setClearNote(e.target.value)}
                  placeholder="Why this lead is innocent..."
                  className="w-64 rounded-lg border border-stone-300 px-2.5 py-1.5 text-sm focus:border-stone-900 focus:outline-none"
                />
                <button
                  onClick={() => onClearLead(activeLead.lead_id, clearNote.trim() || 'Cleared after document inspection')}
                  className="rounded-lg bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800"
                >
                  Confirm Clear
                </button>
                <button
                  onClick={() => setShowClearInput(false)}
                  className="text-sm text-stone-500 hover:text-stone-900"
                >
                  Cancel
                </button>
              </div>
            )}
          </div>

          <div className="flex items-center gap-4">
            <div className="text-sm text-stone-600">
              <strong className="font-mono text-stone-900">{citedTxIds.length}</strong>{' '}
              {citedTxIds.length === 1 ? 'entry' : 'entries'} ·{' '}
              <strong className="font-mono text-stone-900">{pinnedDocIds.length}</strong> pinned{' '}
              {pinnedDocIds.length === 1 ? 'document' : 'documents'}
              {suspectSelected && <span className="ml-2 font-medium text-rose-700">· Suspect marked</span>}
            </div>
            <button
              onClick={onProceedToVerdict}
              className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-stone-800"
            >
              Stage 4: Verdict and Dossier <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
