import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  FileText,
  ShieldCheck,
  Sparkles,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import { api, getAccusationGateBlock, MIN_OVERRIDE_REASON_CHARS } from '../api';
import type { AccusationGateDetail } from '../api';
import type { Accusation, AccusationSafetyCheck, DatasetName, StaffMember } from '../types';
import { HoldToFileButton } from './HoldToFileButton';
import { InfoTooltip } from './InfoTooltip';
import { runViewTransition, useMotion } from './MotionContext';
import { ProofSlotsCompact } from './ProofSlotsBar';
import type { PersonAssessment } from './Step3InspectEvidence';

interface Props {
  dataset: DatasetName;
  staffList: StaffMember[];
  initialTxIds: string[];
  initialDocIds: string[];
  assessments: Record<string, PersonAssessment>;
  initialMode: 'dossier' | 'draft';
  hideApiAccusations: boolean;
  sessionAccusationIds: string[];
  onToggleHideApiAccusations: () => void;
  onRecordSessionAccusation: (accusationId?: string) => void;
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
  hideApiAccusations,
  sessionAccusationIds,
  onToggleHideApiAccusations,
  onRecordSessionAccusation,
  onModeChange,
  onInspectEntry,
  onAccusationsChanged,
  onResetCaseDraft,
}) => {
  const [mode, setMode] = useState<'dossier' | 'draft'>(initialMode);
  const [caseFilter, setCaseFilter] = useState<'all' | 'confirmed' | 'false' | 'withdrawn'>('all');
  const [accusations, setAccusations] = useState<Accusation[]>([]);
  const [loadingAcc, setLoadingAcc] = useState(true);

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
  const [previewText, setPreviewText] = useState<string | null>(null);
  const [previewFailed, setPreviewFailed] = useState(false);
  // Last machine-written reasoning: it names one person, so it is dropped when the person is changed.
  const autoDraftRef = useRef<string | null>(null);

  const previewType = (previewDoc?.content_type || '').toLowerCase();
  const previewIsHtml = Boolean(previewDoc && (previewType.includes('html') || /\.html?$/i.test(previewDoc.filename)));
  // PDFs and images render in a frame; CSV and other text would be downloaded by the browser instead.
  const previewInFrame = Boolean(
    previewDoc &&
      (previewType.includes('pdf') ||
        previewType.startsWith('image/') ||
        /\.(pdf|png|jpe?g|webp)$/i.test(previewDoc.filename)),
  );
  const [expandedEntries, setExpandedEntries] = useState<Record<string, boolean>>({});
  const [expandedDocs, setExpandedDocs] = useState<Record<string, boolean>>({});
  const [safetyCheck, setSafetyCheck] = useState<AccusationSafetyCheck | null>(null);
  const [checkingSafety, setCheckingSafety] = useState(false);
  const [filedStamp, setFiledStamp] = useState<{ label: string; tone: 'emerald' | 'stone' | 'rose' } | null>(null);
  const { motionEnabled } = useMotion();
  const [safetyError, setSafetyError] = useState<string | null>(null);
  const [preflightNonce, setPreflightNonce] = useState(0);
  const [overrideReason, setOverrideReason] = useState('');
  const [serverBlock, setServerBlock] = useState<AccusationGateDetail | null>(null);

  useEffect(() => {
    if (!previewDoc) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPreviewDoc(null);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [previewDoc]);

  useEffect(() => {
    setPreviewHtml(null);
    setPreviewText(null);
    setPreviewFailed(false);
    if (!previewDoc || previewInFrame) return;
    let active = true;
    fetch(api.documentRawUrl(dataset, previewDoc.document_id), { credentials: 'include' })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((raw) => {
        if (!active) return;
        if (!previewIsHtml) {
          setPreviewText(raw);
          return;
        }
        const sanitized = raw.replace(/<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>/gi, '');
        const boostStyle =
          '<style>html{font-size:11.5pt !important;}body{padding:24px 28px !important;background:#ffffff !important;}</style>';
        setPreviewHtml(
          sanitized.includes('</head>')
            ? sanitized.replace('</head>', `${boostStyle}</head>`)
            : `${boostStyle}${sanitized}`,
        );
      })
      .catch(() => {
        if (active) setPreviewFailed(true);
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
    setCaseFilter('all');
    loadAccusations();
  }, [dataset]);

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  useEffect(() => {
    if (initialTxIds.length > 0) setTxInput(Array.from(new Set(initialTxIds)).join(', '));
    if (initialDocIds.length > 0) setDocInput(Array.from(new Set(initialDocIds)).join(', '));
    const markedSuspect = Object.values(assessments).find((a) => a.status === 'suspect');
    if (markedSuspect) {
      const found =
        staffList.find((s) => s.person_id === markedSuspect.person_id) ||
        staffList.find((s) => s.employee_no === markedSuspect.person_id) ||
        staffList.find((s) => s.name.toLowerCase() === markedSuspect.name.toLowerCase());
      if (found) {
        setSelectedPerson(found);
      } else {
        setSelectedPerson({
          person_id: markedSuspect.person_id,
          employee_no: '',
          name: markedSuspect.name,
          title: markedSuspect.roleHint || 'Suspect',
          department: '',
          site: '',
          manager_id: '',
          prepared_count: 0,
          prepared_volume: 0,
          approved_count: 0,
          approved_volume: 0,
          approval_limit: '',
          access_rights: [],
          disclosures: [],
        });
      }
    }
  }, [initialTxIds, initialDocIds, assessments, staffList]);

  useEffect(() => {
    if (mode !== 'draft' || !selectedPerson || txList.length === 0 || reasoning.trim().length > 0 || drafting) {
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      setDrafting(true);
      api
        .draftReasoning(dataset, {
          person_id: selectedPerson.person_id,
          transaction_ids: txList,
          document_ids: docList,
        })
        .then((res) => {
          if (!active || !res?.reasoning) return;
          let text = res.reasoning;
          if (innocentNotes.length > 0) {
            text +=
              '\n\nOthers reviewed and ruled out as innocent:\n' +
              innocentNotes
                .map((a) => `- ${a.name} (${a.person_id}): ${a.note || 'Normal job duties, no personal gain.'}`)
                .join('\n');
          }
          autoDraftRef.current = text;
          setReasoning((cur) => (cur.trim().length === 0 ? text : cur));
        })
        .catch(() => {})
        .finally(() => {
          if (active) setDrafting(false);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [dataset, mode, selectedPerson?.person_id, txInput, docInput]);

  const txList = txInput.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
  const docList = docInput.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
  const innocentNotes = Object.values(assessments).filter((a) => a.status === 'innocent');

  // A typed override reason belongs to one person's case; start over when the person changes.
  useEffect(() => {
    setOverrideReason('');
  }, [dataset, selectedPerson?.person_id]);

  // Automatic zero-cost Pre-Submission False-Accusation Safety Check.
  // Any change to the case clears the previous result first, so a stale "safe" verdict can never
  // unlock the submit button while the new check is still pending (debounce included).
  useEffect(() => {
    setServerBlock(null);
    setSafetyError(null);
    setSafetyCheck(null);
    if (mode !== 'draft' || !selectedPerson || txList.length === 0) {
      setCheckingSafety(false);
      return;
    }
    let active = true;
    setCheckingSafety(true);
    const timer = window.setTimeout(() => {
      api
        .preflightAccusation(dataset, {
          person_id: selectedPerson.person_id,
          transaction_ids: txList,
          document_ids: docList,
        })
        .then((res) => {
          if (active) setSafetyCheck(res);
        })
        .catch((e: any) => {
          if (active) setSafetyError(e?.message || 'The safety check did not respond.');
        })
        .finally(() => {
          if (active) setCheckingSafety(false);
        });
    }, 220);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [dataset, mode, selectedPerson?.person_id, txInput, docInput, preflightNonce]);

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
      .slice(0, 10);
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
            .map((a) => `- ${a.name} (${a.person_id}): ${a.note || 'Normal job duties, no personal gain.'}`)
            .join('\n');
      }
      autoDraftRef.current = text;
      setReasoning(text);
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    } finally {
      setDrafting(false);
    }
  };

  const handleEngineDraft = async () => {
    const hid = safetyCheck?.engine_verification?.matched_hypothesis_id;
    if (!hid) return;
    setDrafting(true);
    setFeedback(null);
    try {
      const isAcc = safetyCheck?.engine_verification?.status === 'accusable';
      const res = await api.getEngineReasoning(dataset, hid, !isAcc);
      autoDraftRef.current = res.reasoning;
      setReasoning(res.reasoning);
      if (res.entry_numbers.length > 0 && txList.length === 0) {
        setTxInput(res.entry_numbers.join(', '));
      }
      if (res.document_ids.length > 0 && docList.length === 0) {
        setDocInput(res.document_ids.join(', '));
      }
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
  // Submit stays locked until the preflight has actually answered for the current case.
  const preflightOk = !checkingSafety && !safetyError && safetyCheck !== null;
  // Anything other than an explicit "safe_to_submit" (or a server 409) needs a typed override reason.
  const gateFlagged = (preflightOk && safetyCheck?.verdict !== 'safe_to_submit') || serverBlock !== null;
  const overrideLen = overrideReason.trim().length;
  const overrideOk = overrideLen >= MIN_OVERRIDE_REASON_CHARS;
  const safetyPassed = preflightOk && (!gateFlagged || overrideOk);
  const safetyLabel = checkingSafety
    ? 'Safety check running...'
    : safetyError
      ? 'Safety check unavailable (retry below)'
      : !safetyCheck
        ? 'Safety check (needs person and entries)'
        : gateFlagged
          ? overrideOk
            ? 'Safety check flagged · override reason given'
            : `Safety check flagged · reason needed (${overrideLen}/${MIN_OVERRIDE_REASON_CHARS})`
          : 'Safety check passed';
  const allValid =
    validChecklist.person &&
    validChecklist.txs &&
    validChecklist.docs &&
    validChecklist.reason &&
    safetyPassed;

  const executeSubmit = async () => {
    if (!selectedPerson || !allValid) return;
    setSubmitting(true);
    setFeedback(null);
    setFiledStamp(null);
    try {
      const res = await api.submitAccusation(dataset, {
        name: selectedPerson.name,
        employee_id: selectedPerson.employee_no || selectedPerson.person_id,
        transaction_ids: txList,
        document_ids: docList,
        reasoning: reasoning.trim(),
        ...(gateFlagged ? { override_reason: overrideReason.trim() } : {}),
      });
      if (res.accusation_id) {
        onRecordSessionAccusation(res.accusation_id);
      }
      setFeedback({
        ok: res.correct !== false,
        msg: res.message || `Accusation submitted (${res.accusation_id}).`,
      });
      // Quiet post-submit stamp ONLY after the API resolves (never celebratory for incorrect)
      if (dataset === 'final') {
        setFiledStamp({ label: 'Filed', tone: 'stone' });
      } else if (res.correct === true) {
        setFiledStamp({ label: 'Confirmed', tone: 'emerald' });
      } else if (res.correct === false) {
        setFiledStamp({ label: 'Incorrect', tone: 'rose' });
      } else {
        setFiledStamp({ label: 'Filed', tone: 'stone' });
      }
      setServerBlock(null);
      setOverrideReason('');
      loadAccusations();
      onAccusationsChanged();
      if (res.correct !== false) {
        onResetCaseDraft();
        window.setTimeout(() => {
          runViewTransition(() => {
            setMode('dossier');
            onModeChange?.('dossier');
            setSelectedPerson(null);
            setTxInput('');
            setDocInput('');
            setReasoning('');
            setFeedback(null);
            setFiledStamp(null);
          }, motionEnabled);
        }, motionEnabled ? 700 : 0);
      }
    } catch (e: any) {
      const block = getAccusationGateBlock(e);
      if (block) {
        // Shown next to the submit button with its blockers + the override reason box.
        setServerBlock(block);
      } else {
        setFeedback({ ok: false, msg: e.message });
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await executeSubmit();
  };

  // Withdrawing takes two clicks, confirmed in place (no blocking popup).
  const [confirmWithdrawId, setConfirmWithdrawId] = useState<string | null>(null);

  const handleWithdraw = async (id: string) => {
    setConfirmWithdrawId(null);
    try {
      await api.withdrawAccusation(dataset, id);
      loadAccusations();
      onAccusationsChanged();
    } catch (e: any) {
      setFeedback({ ok: false, msg: e.message });
    }
  };

  const visibleAccusations = useMemo(() => {
    if (!hideApiAccusations) return accusations;
    const allowed = new Set(sessionAccusationIds);
    return accusations.filter((a) => allowed.has(a.accusation_id));
  }, [accusations, hideApiAccusations, sessionAccusationIds]);
  const hiddenApiCount = accusations.length - visibleAccusations.length;

  const standingCases = visibleAccusations.filter(
    (a) => !a.withdrawn && (a.correct === true || (dataset === 'final' && a.correct !== false)),
  );
  const wrongCases = visibleAccusations.filter((a) => !a.withdrawn && a.correct === false);
  const withdrawnCases = visibleAccusations.filter((a) => Boolean(a.withdrawn));
  const totalFraudAmount = standingCases.reduce((sum, c) => sum + (c.total_amount || 0), 0);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Clean Header + Mode Switcher */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 flex-1 basis-96">
          <h1 className="text-2xl font-semibold tracking-tight text-stone-900">
            {mode === 'dossier' ? 'Filed Dossiers' : 'Draft Verdict'}
          </h1>
          <p className="mt-1 text-sm text-stone-500">
            {mode === 'dossier' ? (
              <>
                <button
                  type="button"
                  onClick={() => setCaseFilter('confirmed')}
                  className="font-medium text-emerald-800 underline decoration-emerald-300 underline-offset-2 hover:text-emerald-950"
                >
                  {standingCases.length} {dataset === 'practice' ? 'API-confirmed' : 'standing'}
                </button>
                {wrongCases.length > 0 && (
                  <>
                    {' · '}
                    <button
                      type="button"
                      onClick={() => setCaseFilter('false')}
                      className="font-medium text-rose-700 underline decoration-rose-300 underline-offset-2 hover:text-rose-900"
                    >
                      {wrongCases.length} false {wrongCases.length === 1 ? 'accusation' : 'accusations'}
                    </button>
                  </>
                )}
                {withdrawnCases.length > 0 && (
                  <>
                    {' · '}
                    <button
                      type="button"
                      onClick={() => setCaseFilter('withdrawn')}
                      className="font-medium text-stone-600 underline decoration-stone-300 underline-offset-2 hover:text-stone-900"
                    >
                      {withdrawnCases.length} withdrawn
                    </button>
                  </>
                )}
                {' · '}
                {fmtMoney(totalFraudAmount)} {dataset === 'practice' ? 'confirmed' : 'standing'} total — click any entry or document to verify the source.
              </>
            ) : (
              'Cite the responsible person, ledger entries, and proving documents.'
            )}
          </p>
        </div>

        <div className="flex rounded-lg border border-stone-200 bg-white p-0.5 text-xs">
          <button
            type="button"
            onClick={() => {
              setMode('dossier');
              onModeChange?.('dossier');
            }}
            className={`rounded-md px-3 py-1.5 font-medium transition ${
              mode === 'dossier' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
            }`}
          >
            Filed Dossiers ({standingCases.length})
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('draft');
              onModeChange?.('draft');
            }}
            className={`rounded-md px-3 py-1.5 font-medium transition ${
              mode === 'draft' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
            }`}
          >
            Draft Verdict
          </button>
        </div>
      </div>

      {/* MODE 1: FILED DOSSIERS (CONCLUSION -> SOURCE) */}
      {mode === 'dossier' ? (
        <div key="dossier-view" className="space-y-4 animate-fp-tab-in">
          {/* Top Classification Filter: All | Confirmed Scammers | False Accusations */}
          {!loadingAcc && visibleAccusations.length > 0 && (
            <div
              role="tablist"
              aria-label="Filter filed dossiers by classification"
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-stone-200 bg-white px-3 py-2"
            >
              <div className="flex flex-wrap items-center gap-1 text-xs">
                <button
                  type="button"
                  role="tab"
                  aria-selected={caseFilter === 'all'}
                  onClick={() => setCaseFilter('all')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                    caseFilter === 'all'
                      ? 'bg-stone-900 text-white'
                      : 'text-stone-600 hover:bg-stone-100 hover:text-stone-900'
                  }`}
                >
                  <span>All Cases</span>
                  <span
                    className={`font-mono text-[11px] tabular-nums ${
                      caseFilter === 'all' ? 'text-stone-300' : 'text-stone-400'
                    }`}
                  >
                    {visibleAccusations.length}
                  </span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={caseFilter === 'confirmed'}
                  onClick={() => setCaseFilter('confirmed')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                    caseFilter === 'confirmed'
                      ? 'bg-emerald-800 text-white'
                      : 'text-stone-700 hover:bg-emerald-50 hover:text-emerald-900'
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      caseFilter === 'confirmed' ? 'bg-emerald-300' : 'bg-emerald-500'
                    }`}
                  />
                  <span>{dataset === 'practice' ? 'Confirmed Scammers' : 'Standing Cases'}</span>
                  <span
                    className={`font-mono text-[11px] tabular-nums ${
                      caseFilter === 'confirmed' ? 'text-emerald-200' : 'text-stone-400'
                    }`}
                  >
                    {standingCases.length}
                  </span>
                </button>

                <button
                  type="button"
                  role="tab"
                  aria-selected={caseFilter === 'false'}
                  onClick={() => setCaseFilter('false')}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                    caseFilter === 'false'
                      ? 'bg-rose-700 text-white'
                      : 'text-stone-700 hover:bg-rose-50 hover:text-rose-900'
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      caseFilter === 'false' ? 'bg-rose-200' : 'bg-rose-500'
                    }`}
                  />
                  <span>False Accusations</span>
                  <span
                    className={`font-mono text-[11px] tabular-nums ${
                      caseFilter === 'false' ? 'text-rose-200' : 'text-stone-400'
                    }`}
                  >
                    {wrongCases.length}
                  </span>
                </button>

                {withdrawnCases.length > 0 && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={caseFilter === 'withdrawn'}
                    onClick={() => setCaseFilter('withdrawn')}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                      caseFilter === 'withdrawn'
                        ? 'bg-stone-700 text-white'
                        : 'text-stone-600 hover:bg-stone-100 hover:text-stone-900'
                    }`}
                  >
                    <span>Withdrawn</span>
                    <span
                      className={`font-mono text-[11px] tabular-nums ${
                        caseFilter === 'withdrawn' ? 'text-stone-300' : 'text-stone-400'
                      }`}
                    >
                      {withdrawnCases.length}
                    </span>
                  </button>
                )}
              </div>

              <span className="text-xs text-stone-400">
                {caseFilter === 'all' && `Showing all ${visibleAccusations.length} filed cases`}
                {caseFilter === 'confirmed' &&
                  (dataset === 'practice'
                    ? 'Graded correct: true by Audit Clue API'
                    : 'Standing accusations awaiting final scoring')}
                {caseFilter === 'false' && 'Graded correct: false by Audit Clue API'}
                {caseFilter === 'withdrawn' && 'Previously submitted and withdrawn'}
              </span>
            </div>
          )}

          {hideApiAccusations && hiddenApiCount > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-stone-200 bg-stone-50 px-3.5 py-2 text-xs text-stone-600">
              <span>
                Showing current session results only —{' '}
                <strong className="font-medium text-stone-800">
                  {hiddenApiCount} prior API {hiddenApiCount === 1 ? 'accusation' : 'accusations'}
                </strong>{' '}
                hidden (Developer Mode).
              </span>
              <button
                type="button"
                onClick={onToggleHideApiAccusations}
                className="font-medium text-stone-900 underline decoration-stone-300 underline-offset-2 hover:decoration-stone-900"
              >
                Show all API accusations
              </button>
            </div>
          )}

          {loadingAcc ? (
            <div className="py-12 text-center text-sm text-stone-500">Loading dossiers...</div>
          ) : visibleAccusations.length === 0 ? (
            <div className="rounded-xl border border-dashed border-stone-300 bg-white p-12 text-center">
              <p className="text-sm font-medium text-stone-700">
                {hideApiAccusations && hiddenApiCount > 0
                  ? `No accusations filed in this session on ${dataset} yet.`
                  : `No filed dossiers on ${dataset} yet.`}
              </p>
              <button
                type="button"
                onClick={() => {
                  setMode('draft');
                  onModeChange?.('draft');
                }}
                className="mt-4 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white"
              >
                Draft First Verdict
              </button>
            </div>
          ) : (
            <>
              {(caseFilter === 'all' || caseFilter === 'confirmed') &&
                (standingCases.length === 0 && caseFilter === 'confirmed' ? (
                  <div className="rounded-xl border border-dashed border-stone-300 bg-white p-10 text-center text-sm text-stone-500">
                    No {dataset === 'practice' ? 'confirmed scammers' : 'standing cases'} yet.
                  </div>
                ) : (
                  standingCases.map((acc, idx) => (
              <article
                key={acc.accusation_id}
                style={{ animationDelay: `${Math.min(idx * 45, 280)}ms` }}
                className="rounded-xl border border-stone-200 bg-white p-5 space-y-4 animate-fp-fade-up fp-card-interactive"
              >
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-stone-100 pb-3.5">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs text-stone-400">
                        CASE {String(idx + 1).padStart(2, '0')}
                      </span>
                      <InfoTooltip
                        align="left"
                        content={
                          acc.correct === true
                            ? 'Confirmed by the Audit Clue API (correct: true). This accusation has been verified as a real culprit.'
                            : 'Submitted to the Audit Clue API and currently standing (not yet graded). Only API-verified cases with correct: true are marked Confirmed.'
                        }
                      >
                        <span
                          tabIndex={0}
                          className={`inline-flex cursor-help items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${
                            acc.correct === true
                              ? 'bg-emerald-50 text-emerald-800'
                              : 'bg-stone-100 text-stone-700'
                          }`}
                        >
                          <CheckCircle2 className="h-3 w-3" />
                          <span className="underline decoration-dotted underline-offset-2">
                            {acc.correct === true ? 'Confirmed' : 'Standing'}
                          </span>
                        </span>
                      </InfoTooltip>
                      <span className="font-mono text-xs text-stone-500">#{acc.employee_id}</span>
                    </div>
                    <h2 className="mt-1 text-lg font-semibold text-stone-900">{acc.name}</h2>
                  </div>

                  <div className="flex items-center gap-3">
                    <div className="text-right">
                      <div className="font-mono text-base font-semibold text-stone-900 tabular-nums">
                        {fmtMoney(acc.total_amount || 0)}
                      </div>
                      <div className="text-xs text-stone-500">
                        {acc.transaction_ids?.length || 0} {acc.transaction_ids?.length === 1 ? 'entry' : 'entries'} ·{' '}
                        {acc.cited_documents?.length || 0} {acc.cited_documents?.length === 1 ? 'doc' : 'docs'}
                      </div>
                    </div>
                    {dataset === 'final' &&
                      !acc.withdrawn &&
                      (confirmWithdrawId === acc.accusation_id ? (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => handleWithdraw(acc.accusation_id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-rose-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-rose-800"
                          >
                            <Trash2 className="h-3 w-3" /> Confirm withdraw
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmWithdrawId(null)}
                            className="text-xs text-stone-500 hover:text-stone-900"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmWithdrawId(acc.accusation_id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-stone-200 px-2.5 py-1 text-xs font-medium text-stone-600 hover:border-rose-300 hover:text-rose-700"
                        >
                          <Trash2 className="h-3 w-3" /> Withdraw
                        </button>
                      ))}
                  </div>
                </div>

                <p className="text-sm leading-relaxed whitespace-pre-wrap text-stone-700">
                  {acc.reasoning || acc.message || 'Accusation filed.'}
                </p>

                <div className="grid grid-cols-1 gap-4 border-t border-stone-100 pt-3.5 md:grid-cols-2">
                  <div>
                    <div className="mb-1.5 text-xs font-medium text-stone-500">
                      Cited Ledger Entries
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {(expandedEntries[acc.accusation_id]
                        ? acc.entry_summaries || []
                        : (acc.entry_summaries || []).slice(0, 8)
                      ).map((e) => (
                        <button
                          key={e.entry_id}
                          type="button"
                          onClick={() => onInspectEntry(e.entry_id)}
                          className="rounded-md border border-stone-200 bg-stone-50 px-2 py-1 font-mono text-xs text-stone-800 transition hover:border-stone-900 hover:bg-white"
                        >
                          {e.entry_id} <span className="text-stone-400">· {fmtMoney(e.total_debit)}</span>
                        </button>
                      ))}
                      {(acc.entry_summaries?.length || 0) > 8 && (
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedEntries((prev) => ({
                              ...prev,
                              [acc.accusation_id]: !prev[acc.accusation_id],
                            }))
                          }
                          className="self-center rounded-md border border-stone-200 bg-white px-2 py-1 font-mono text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900"
                        >
                          {expandedEntries[acc.accusation_id]
                            ? 'Show less'
                            : `+${(acc.entry_summaries?.length || 0) - 8} more`}
                        </button>
                      )}
                    </div>
                  </div>

                  <div>
                    <div className="mb-1.5 text-xs font-medium text-stone-500">
                      Proving Source Documents
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {(acc.cited_documents || []).map((d) => (
                        <button
                          key={d.document_id}
                          type="button"
                          onClick={() => setPreviewDoc(d)}
                          className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-stone-50 px-2 py-1 font-mono text-xs text-stone-800 transition hover:border-stone-900 hover:bg-white"
                        >
                          <FileText className="h-3 w-3 text-stone-400" />
                          {d.filename}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </article>
                  ))
                ))}

              {(caseFilter === 'all' || caseFilter === 'false') &&
                (wrongCases.length === 0 && caseFilter === 'false' ? (
                  <div className="rounded-xl border border-dashed border-emerald-200 bg-emerald-50/40 p-10 text-center text-sm text-emerald-900">
                    No false accusations on {dataset}.
                  </div>
                ) : (
                  wrongCases.length > 0 && (
                    <section id="false-accusations" className={caseFilter === 'all' ? 'space-y-3 pt-4' : 'space-y-3'}>
                      <div
                        className={`flex flex-wrap items-baseline justify-between gap-2 ${
                          caseFilter === 'all' ? 'border-t border-stone-200 pt-5' : ''
                        }`}
                      >
                <div>
                  <h2 className="text-base font-semibold text-stone-900">
                    False Accusations ({wrongCases.length})
                  </h2>
                  <p className="text-xs text-stone-500">
                    Accusations graded <code className="font-mono">correct: false</code> by the Audit Clue API — shown with who was accused and the submitted reasoning.
                  </p>
                </div>
              </div>

              {wrongCases.map((w, idx) => (
                <article
                  key={w.accusation_id}
                  className="rounded-xl border border-rose-200/80 bg-rose-50/30 p-5 space-y-3.5"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3 border-b border-rose-200/60 pb-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-stone-400">
                          FALSE {String(idx + 1).padStart(2, '0')}
                        </span>
                        <InfoTooltip
                          align="left"
                          content="The Audit Clue API returned correct: false for this accusation. Accusing an innocent employee costs points."
                        >
                          <span
                            tabIndex={0}
                            className="inline-flex cursor-help items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-xs font-medium text-rose-800"
                          >
                            <XCircle className="h-3 w-3" />
                            <span className="underline decoration-dotted underline-offset-2">
                              False (API: correct: false)
                            </span>
                          </span>
                        </InfoTooltip>
                        {w.employee_id && (
                          <span className="font-mono text-xs text-stone-500">#{w.employee_id}</span>
                        )}
                      </div>
                      <h3 className="mt-1 text-lg font-semibold text-stone-900">{w.name}</h3>
                    </div>

                    <div className="text-right">
                      <div className="font-mono text-base font-semibold text-stone-800 tabular-nums">
                        {fmtMoney(w.total_amount || 0)}
                      </div>
                      <div className="text-xs text-stone-500">
                        {w.transaction_ids?.length || 0} {w.transaction_ids?.length === 1 ? 'entry' : 'entries'} ·{' '}
                        {w.cited_documents?.length || 0} {w.cited_documents?.length === 1 ? 'doc' : 'docs'}
                      </div>
                    </div>
                  </div>

                  <div className="space-y-1">
                    <div className="text-xs font-medium text-stone-500">Submitted Reasoning (Why Accused)</div>
                    <p className="text-sm leading-relaxed whitespace-pre-wrap text-stone-700">
                      {w.reasoning || w.message || 'No reasoning recorded.'}
                    </p>
                  </div>

                  {((w.entry_summaries?.length || 0) > 0 || (w.cited_documents?.length || 0) > 0) && (
                    <div className="grid grid-cols-1 gap-4 border-t border-rose-200/60 pt-3 md:grid-cols-2">
                      <div>
                        <div className="mb-1.5 text-xs font-medium text-stone-500">Cited Ledger Entries</div>
                        <div className="flex flex-wrap gap-1.5">
                          {(expandedEntries[w.accusation_id]
                            ? w.entry_summaries || []
                            : (w.entry_summaries || []).slice(0, 6)
                          ).map((e) => (
                            <button
                              key={e.entry_id}
                              type="button"
                              onClick={() => onInspectEntry(e.entry_id)}
                              className="rounded-md border border-stone-200 bg-white px-2 py-1 font-mono text-xs text-stone-700 transition hover:border-stone-900"
                            >
                              {e.entry_id} <span className="text-stone-400">· {fmtMoney(e.total_debit)}</span>
                            </button>
                          ))}
                          {(w.entry_summaries?.length || 0) > 6 && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedEntries((prev) => ({
                                  ...prev,
                                  [w.accusation_id]: !prev[w.accusation_id],
                                }))
                              }
                              className="self-center rounded-md border border-stone-200 bg-white px-2 py-1 font-mono text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900"
                            >
                              {expandedEntries[w.accusation_id]
                                ? 'Show less'
                                : `+${(w.entry_summaries?.length || 0) - 6} more`}
                            </button>
                          )}
                        </div>
                      </div>

                      <div>
                        <div className="mb-1.5 text-xs font-medium text-stone-500">Cited Documents</div>
                        <div className="flex flex-wrap gap-1.5">
                          {(expandedDocs[w.accusation_id]
                            ? w.cited_documents || []
                            : (w.cited_documents || []).slice(0, 6)
                          ).map((d) => (
                            <button
                              key={d.document_id}
                              type="button"
                              onClick={() => setPreviewDoc(d)}
                              className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2 py-1 font-mono text-xs text-stone-700 transition hover:border-stone-900"
                            >
                              <FileText className="h-3 w-3 text-stone-400" />
                              {d.filename}
                            </button>
                          ))}
                          {(w.cited_documents?.length || 0) > 6 && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedDocs((prev) => ({
                                  ...prev,
                                  [w.accusation_id]: !prev[w.accusation_id],
                                }))
                              }
                              className="self-center rounded-md border border-stone-200 bg-white px-2 py-1 font-mono text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900"
                            >
                              {expandedDocs[w.accusation_id]
                                ? 'Show less'
                                : `+${(w.cited_documents?.length || 0) - 6} more`}
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                </article>
              ))}
                    </section>
                  )
                ))}

              {(caseFilter === 'all' || caseFilter === 'withdrawn') && withdrawnCases.length > 0 && (
                <section id="withdrawn-accusations" className={caseFilter === 'all' ? 'space-y-3 pt-4' : 'space-y-3'}>
                  <div className={caseFilter === 'all' ? 'border-t border-stone-200 pt-5' : ''}>
                <h2 className="text-base font-semibold text-stone-900">
                  Withdrawn Accusations ({withdrawnCases.length})
                </h2>
                <p className="text-xs text-stone-500">
                  Accusations previously submitted on {dataset} and later withdrawn.
                </p>
              </div>
              {withdrawnCases.map((w) => (
                <article
                  key={w.accusation_id}
                  className="rounded-xl border border-stone-200 bg-stone-50/70 p-4 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm text-stone-900">{w.name}</span>
                      {w.employee_id && <span className="font-mono text-xs text-stone-500">#{w.employee_id}</span>}
                      <span className="rounded-full bg-stone-200 px-2 py-0.5 text-xs font-medium text-stone-700">
                        Withdrawn
                      </span>
                    </div>
                    <span className="font-mono text-xs text-stone-500">
                      {w.transaction_ids?.length || 0} {w.transaction_ids?.length === 1 ? 'entry' : 'entries'}
                    </span>
                  </div>
                  {w.reasoning && (
                    <p className="text-xs leading-relaxed text-stone-600">{w.reasoning}</p>
                  )}
                </article>
              ))}
                </section>
              )}
            </>
          )}
        </div>
      ) : (
        /* MODE 2: CLEAN DRAFT VERDICT BUILDER */
        <form key="draft-view" onSubmit={handleSubmit} className="grid grid-cols-1 gap-5 lg:grid-cols-12 animate-fp-tab-in">
          <div className="space-y-4 rounded-xl border border-stone-200 bg-white p-5 lg:col-span-8">
            {feedback && (
              <div
                className={`rounded-lg border px-3.5 py-2.5 text-xs ${
                  feedback.ok
                    ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                    : 'border-rose-200 bg-rose-50 text-rose-900'
                }`}
              >
                {feedback.msg}
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-stone-800">Responsible Person</label>
              {selectedPerson ? (
                <div className="flex items-center justify-between rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs">
                  <div>
                    <span className="font-semibold text-stone-900">{selectedPerson.name}</span>
                    <span className="ml-2 font-mono text-stone-500">
                      {selectedPerson.person_id} · #{selectedPerson.employee_no}
                    </span>
                    <span className="ml-2 text-stone-500">{selectedPerson.title}</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedPerson(null);
                      setReasoning((cur) => (cur === autoDraftRef.current ? '' : cur));
                    }}
                    className="text-stone-500 hover:text-stone-900"
                  >
                    Change
                  </button>
                </div>
              ) : (
                <div className="space-y-1.5">
                  <input
                    value={staffQuery}
                    onChange={(e) => setStaffQuery(e.target.value)}
                    placeholder="Search staff by name, ID, or title..."
                    className="w-full rounded-lg border border-stone-200 px-3 py-2 text-xs focus:border-stone-900 focus:outline-none"
                  />
                  {filteredStaff.length > 0 && (
                    <div className="max-h-40 divide-y divide-stone-100 overflow-y-auto rounded-lg border border-stone-200">
                      {filteredStaff.map((s) => (
                        <button
                          key={s.person_id}
                          type="button"
                          onClick={() => {
                            setSelectedPerson(s);
                            setStaffQuery('');
                          }}
                          className="flex w-full items-center justify-between px-3 py-2 text-left text-xs hover:bg-stone-50"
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

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-stone-800">
                  Cited Ledger Entries ({txList.length})
                </label>
                <textarea
                  rows={3}
                  value={txInput}
                  onChange={(e) => setTxInput(e.target.value)}
                  placeholder="GJ-2025-0000884, ..."
                  className="w-full rounded-lg border border-stone-200 p-2.5 font-mono text-xs focus:border-stone-900 focus:outline-none"
                />
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-stone-800">
                  Pinned Document IDs ({docList.length})
                </label>
                <textarea
                  rows={3}
                  value={docInput}
                  onChange={(e) => setDocInput(e.target.value)}
                  placeholder="doc-..., ..."
                  className="w-full rounded-lg border border-stone-200 p-2.5 font-mono text-xs focus:border-stone-900 focus:outline-none"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="text-xs font-semibold text-stone-800">
                  Written Reasoning (50–4,000 chars)
                </label>
                <div className="flex items-center gap-1.5">
                  {safetyCheck?.engine_verification?.matched_hypothesis_id && (
                    <button
                      type="button"
                      disabled={drafting}
                      onClick={handleEngineDraft}
                      className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-700 hover:border-stone-900 disabled:opacity-40"
                    >
                      <ShieldCheck className="h-3 w-3" /> 5-Slot Engine Draft
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={!selectedPerson || drafting}
                    onClick={handleSuggestDraft}
                    className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-stone-50 px-2.5 py-1 text-xs font-medium text-stone-700 hover:border-stone-900 disabled:opacity-40"
                  >
                    <Sparkles className="h-3 w-3" /> {drafting ? 'Drafting...' : 'Auto-Draft from Evidence'}
                  </button>
                </div>
              </div>
              <textarea
                rows={7}
                value={reasoning}
                onChange={(e) => setReasoning(e.target.value)}
                placeholder="Explain how the cited entries and source documents prove knowing fraud..."
                className="w-full rounded-lg border border-stone-200 p-3 text-sm leading-relaxed focus:border-stone-900 focus:outline-none"
              />
              <div className="text-right font-mono text-xs text-stone-400">
                {reasoning.trim().length} / 4,000
              </div>
            </div>
          </div>

          <div className="lg:col-span-4">
            <div className="rounded-xl border border-stone-200 bg-white p-5 space-y-4">
              <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                Pre-Submission Sign-Off
              </div>
              <ul className="space-y-2 text-xs">
                {[
                  [validChecklist.person, 'Responsible person selected'],
                  [validChecklist.txs, `1–100 ledger entries cited (${txList.length})`],
                  [validChecklist.docs, `1–20 source documents pinned (${docList.length})`],
                  [validChecklist.reason, 'Reasoning 50–4,000 characters'],
                  [safetyPassed, safetyLabel],
                ].map(([ok, label], i) => (
                  <li key={i} className="flex items-center gap-2">
                    <CheckCircle2
                      className={`h-3.5 w-3.5 shrink-0 ${ok ? 'text-emerald-700' : 'text-stone-300'}`}
                    />
                    <span className={ok ? 'text-stone-800' : 'text-stone-400'}>{label as string}</span>
                  </li>
                ))}
              </ul>

              {innocentNotes.length > 0 && (
                <div className="rounded-lg bg-stone-50 p-3 text-xs text-stone-600 space-y-1">
                  <div className="font-semibold text-stone-700">Ruled Out as Innocent</div>
                  {innocentNotes.map((a) => (
                    <div key={a.person_id}>
                      • <strong>{a.name}</strong>: {a.note || 'Routine duties'}
                    </div>
                  ))}
                </div>
              )}

              {/* Hard Pre-Submission False-Accusation Safety Gate */}
              {checkingSafety && (
                <div className="rounded-lg border border-stone-200 bg-stone-50 px-3 py-2 text-xs text-stone-500">
                  Verifying factual contradictions &amp; person attribution...
                </div>
              )}
              {!checkingSafety && safetyError && (
                <div className="rounded-lg border border-rose-200 bg-rose-50/80 p-3 text-xs text-rose-950 space-y-1.5">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <AlertCircle className="h-3.5 w-3.5 text-rose-700" />
                    <span>Safety check could not run</span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-rose-900">
                    {safetyError} Filing stays off until the check answers.
                  </p>
                  <button
                    type="button"
                    onClick={() => setPreflightNonce((n) => n + 1)}
                    className="text-[11px] font-medium text-rose-900 underline decoration-rose-300 underline-offset-2 hover:decoration-rose-900"
                  >
                    Retry check
                  </button>
                </div>
              )}
              {!checkingSafety && safetyCheck && (
                <div
                  className={`rounded-lg border p-3 text-xs space-y-2 ${
                    safetyCheck.verdict === 'safe_to_submit'
                      ? 'border-emerald-200 bg-emerald-50/70 text-emerald-950'
                      : safetyCheck.verdict === 'high_false_accusation_risk'
                        ? 'border-rose-200 bg-rose-50/80 text-rose-950'
                        : 'border-amber-200 bg-amber-50/70 text-amber-950'
                  }`}
                >
                  <div className="flex items-center gap-1.5 font-semibold">
                    {safetyCheck.verdict === 'safe_to_submit' ? (
                      <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />
                    ) : safetyCheck.verdict === 'high_false_accusation_risk' ? (
                      <AlertCircle className="h-3.5 w-3.5 text-rose-700" />
                    ) : (
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-700" />
                    )}
                    <span>
                      {safetyCheck.verdict === 'safe_to_submit'
                        ? 'Factual Contradiction & Attribution Verified'
                        : safetyCheck.verdict === 'high_false_accusation_risk'
                          ? 'High False-Accusation Risk'
                          : 'Additional Verification Recommended'}
                    </span>
                  </div>

                  {safetyCheck.blockers.length > 0 && (
                    <ul className="space-y-1 text-[11px] leading-relaxed text-rose-900">
                      {safetyCheck.blockers.map((b, i) => (
                        <li key={i}>• {b}</li>
                      ))}
                    </ul>
                  )}

                  {safetyCheck.engine_verification?.available && (
                    <div className="rounded-md border border-stone-200/80 bg-white/85 px-2.5 py-2 text-[11px] text-stone-700 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-stone-800">5-Slot Proof Engine Gate</span>
                        <ProofSlotsCompact
                          slots={safetyCheck.engine_verification.slots}
                          vetoes={safetyCheck.engine_verification.vetoes.length}
                          status={safetyCheck.engine_verification.status}
                        />
                      </div>
                      <p className="leading-relaxed text-stone-600">
                        {safetyCheck.engine_verification.summary}
                      </p>
                    </div>
                  )}

                  {safetyCheck.warnings.length > 0 && (
                    <ul className="space-y-1 text-[11px] leading-relaxed text-amber-900">
                      {safetyCheck.warnings.map((w, i) => (
                        <li key={i}>• {w}</li>
                      ))}
                    </ul>
                  )}

                  {safetyCheck.contradictions.length > 0 && (
                    <div className="text-[11px] text-emerald-900">
                      <strong>Proof:</strong> {safetyCheck.contradictions.map((c) => c.label).slice(0, 2).join('; ')}
                    </div>
                  )}

                  {safetyCheck.collusion_signals.length > 0 && (
                    <div className="rounded bg-white/80 px-2 py-1 text-[11px] text-rose-800">
                      <strong>Convergence alert:</strong> {safetyCheck.collusion_signals[0].label}
                    </div>
                  )}

                </div>
              )}

              {/* Server-side gate refusal (HTTP 409): message + blockers, cleared when the case changes */}
              {serverBlock && (
                <div
                  role="alert"
                  className="rounded-lg border border-rose-200 bg-rose-50/80 p-3 text-xs text-rose-950 space-y-1.5"
                >
                  <div className="flex items-center gap-1.5 font-semibold">
                    <AlertCircle className="h-3.5 w-3.5 text-rose-700" />
                    <span>
                      {serverBlock.code === 'already_accused'
                        ? 'Not filed: this person is already accused'
                        : 'Not filed: the server safety gate blocked it'}
                    </span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-rose-900">{serverBlock.message}</p>
                  {serverBlock.blockers.length > 0 && (
                    <ul className="space-y-1 text-[11px] leading-relaxed text-rose-900">
                      {serverBlock.blockers.map((b, i) => (
                        <li key={i}>• {b}</li>
                      ))}
                    </ul>
                  )}
                  {serverBlock.engine_status && (
                    <div className="text-[11px] text-stone-600">
                      Proof engine status: <span className="font-mono">{serverBlock.engine_status}</span>
                    </div>
                  )}
                </div>
              )}

              {/* Flagged cases can only be filed with a typed reason, which the server logs */}
              {gateFlagged && (
                <div className="space-y-1.5 rounded-lg border border-stone-200 bg-stone-50 p-3">
                  <label htmlFor="override-reason" className="block text-xs font-semibold text-stone-800">
                    Reason to file anyway
                  </label>
                  <p className="text-[11px] leading-relaxed text-stone-500">
                    Only if you checked the flagged points yourself. Your reason is logged with the accusation.
                  </p>
                  <textarea
                    id="override-reason"
                    rows={3}
                    value={overrideReason}
                    onChange={(e) => setOverrideReason(e.target.value)}
                    placeholder="What did you verify that the check could not?"
                    className="w-full rounded-md border border-stone-200 bg-white p-2 text-xs leading-relaxed focus:border-stone-900 focus:outline-none"
                  />
                  <div
                    className={`text-right font-mono text-[11px] tabular-nums ${
                      overrideOk ? 'text-emerald-700' : 'text-stone-400'
                    }`}
                  >
                    {overrideLen} / {MIN_OVERRIDE_REASON_CHARS} min
                  </div>
                </div>
              )}

              {filedStamp && (
                <div
                  className={`fp-stamp-land rounded-lg border px-3 py-2 text-center font-mono text-xs font-semibold uppercase tracking-wider ${
                    filedStamp.tone === 'emerald'
                      ? 'border-emerald-300 bg-emerald-50 text-emerald-900'
                      : filedStamp.tone === 'rose'
                        ? 'border-rose-300 bg-rose-50 text-rose-900'
                        : 'border-stone-300 bg-stone-100 text-stone-800'
                  }`}
                >
                  {filedStamp.label}
                </div>
              )}

              <HoldToFileButton
                disabled={!allValid}
                submitting={submitting}
                label={
                  gateFlagged
                    ? `File Anyway with Reason (${dataset.toUpperCase()})`
                    : `Submit Accusation (${dataset.toUpperCase()})`
                }
                onConfirm={executeSubmit}
              />
              <p className="text-xs leading-relaxed text-stone-500">
                Accusing an innocent employee costs points. Verify every source document before filing.
              </p>
            </div>
          </div>
        </form>
      )}

      {/* Clean Source Document Preview Modal (portaled to body to escape ancestor transform containing block) */}
      {previewDoc &&
        typeof document !== 'undefined' &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`Source document preview: ${previewDoc.filename}`}
            className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-6 backdrop-blur-[1px]"
            onClick={() => setPreviewDoc(null)}
          >
            <div
              className="flex h-[84vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-stone-200 bg-white shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between border-b border-stone-200 px-5 py-3">
                <div>
                  <div className="font-mono text-sm font-semibold text-stone-900">{previewDoc.filename}</div>
                  <div className="font-mono text-xs text-stone-500">{previewDoc.document_id}</div>
                </div>
                <div className="flex items-center gap-2">
                  <a
                    href={api.documentRawUrl(dataset, previewDoc.document_id)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg border border-stone-200 px-2.5 py-1 text-xs font-medium text-stone-700 hover:border-stone-400"
                  >
                    Open Raw <ExternalLink className="h-3 w-3" />
                  </a>
                  <button
                    type="button"
                    aria-label="Close document preview"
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
              ) : previewInFrame ? (
                <iframe
                  title={previewDoc.filename}
                  src={api.documentRawUrl(dataset, previewDoc.document_id)}
                  className="flex-1 bg-white"
                />
              ) : previewText !== null ? (
                <pre className="flex-1 overflow-auto bg-white p-5 font-mono text-xs leading-relaxed whitespace-pre-wrap text-stone-800">
                  {previewText}
                </pre>
              ) : (
                <div className="flex flex-1 items-center justify-center text-sm text-stone-500">
                  {previewFailed ? 'Could not load this document.' : 'Loading document...'}
                </div>
              )}
            </div>
          </div>,
          document.body,
        )}
    </div>
  );
};
