import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  FileText,
  Hand,
  Loader2,
  Play,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Zap,
} from 'lucide-react';
import { api, getAccusationGateBlock } from '../api';
import type { AccusationGateDetail } from '../api';
import { CATEGORY_LABELS, expandShorthand } from '../leadFormatter';
import type {
  AccusationProposal,
  AutonomySettings,
  AutopilotProposalResponse,
  AutopilotStepResponse,
  DatasetName,
  DocumentProposal,
  Lead,
} from '../types';
import { InfoTooltip } from './InfoTooltip';

interface Props {
  dataset: DatasetName;
  settings: AutonomySettings;
  clearedLeadIds: string[];
  allTargetsConfirmed: boolean;
  confirmedCount: number;
  targetCulprits: number;
  leads: Lead[];
  onOpenSettings: () => void;
  onDataChanged: () => Promise<void> | void;
  onRecordSessionAccusation?: (accusationId?: string) => void;
  onRecordSessionRequest?: (txIds: string[]) => void;
  onClearLeadSilent: (leadId: string, note: string) => void;
  onInspectEntry: (entryId: string, leadId?: string | null) => void;
  onOpenRequestGate: (lead: Lead) => void;
  onEditProposalInDraft: (proposal: AccusationProposal) => void;
  onOpenDossiers: () => void;
}

interface TraceLogItem {
  id: string;
  entry_id: string;
  entity_name: string;
  outcome: AutopilotStepResponse['outcome'];
  units: number;
  summary: string;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n || 0);

const fmtExactMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n || 0);

const ProposedEntryHover: React.FC<{ doc: DocumentProposal; children: React.ReactNode }> = ({ doc, children }) => (
  <span className="group/entry relative inline-flex items-center">
    <span
      tabIndex={0}
      className="inline-flex cursor-help items-center gap-1.5 rounded-md border border-stone-200 bg-stone-50 px-2 py-0.5 transition hover:border-stone-400 hover:bg-white focus:border-stone-900 focus:outline-none"
    >
      {children}
    </span>

    <div
      role="tooltip"
      className="pointer-events-none invisible absolute top-full left-0 z-50 mt-2 w-[420px] max-w-[90vw] rounded-xl border border-stone-200 bg-white p-3.5 text-left opacity-0 shadow-xl transition duration-150 group-hover/entry:visible group-hover/entry:opacity-100 group-focus-within/entry:visible group-focus-within/entry:opacity-100"
    >
      <div className="flex items-start justify-between gap-3 border-b border-stone-100 pb-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-xs font-semibold text-stone-900">{doc.entry_id}</span>
            {doc.posting_date && <span className="font-mono text-[11px] text-stone-500">{doc.posting_date}</span>}
            {doc.source && (
              <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[10px] font-medium text-stone-600">
                {doc.source}
              </span>
            )}
          </div>
          {doc.doc_num && (
            <div className="mt-0.5 font-mono text-[11px] text-stone-400">Doc: {doc.doc_num}</div>
          )}
        </div>
        <div className="shrink-0 text-right">
          <div className="font-mono text-xs font-semibold text-stone-900 tabular-nums">
            {fmtExactMoney(doc.total_debit)}
          </div>
          <div className="text-[10px] text-amber-700">
            {doc.cost_units === 0 ? 'Already retrieved' : '1 metered unit'}
          </div>
        </div>
      </div>

      {doc.memo && (
        <div className="mt-2 text-xs text-stone-700">
          <span className="text-stone-400">Memo: </span>
          {doc.memo}
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-stone-600">
        <span>
          <span className="text-stone-400">Preparer:</span>{' '}
          <strong className="font-medium text-stone-800">{doc.preparer || 'SYSTEM'}</strong>
        </span>
        <span>
          <span className="text-stone-400">Approver:</span>{' '}
          <strong className="font-medium text-stone-800">{doc.approver || 'Auto-matched'}</strong>
        </span>
        {doc.doa_check?.self_approved && (
          <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-medium text-rose-700">
            Self-approved
          </span>
        )}
        {doc.doa_check?.over_limit && (
          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
            Over limit
          </span>
        )}
      </div>

      {doc.lines && doc.lines.length > 0 && (
        <div className="mt-2.5 border-t border-stone-100 pt-2">
          <div className="mb-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
            Journal Lines ({doc.lines.length})
          </div>
          <table className="w-full font-mono text-[11px]">
            <tbody className="divide-y divide-stone-100">
              {doc.lines.map((l, idx) => (
                <tr key={idx}>
                  <td className="py-0.5 pr-2 font-sans text-stone-700 truncate max-w-[210px]">{l.account}</td>
                  <td className="py-0.5 pr-2 text-right text-stone-900 tabular-nums">
                    {l.debit > 0 ? fmtExactMoney(l.debit) : ''}
                  </td>
                  <td className="py-0.5 text-right text-stone-500 tabular-nums">
                    {l.credit > 0 ? fmtExactMoney(l.credit) : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  </span>
);

const proposalKey = (p: AccusationProposal) => `${p.suspect.person_id}:${p.entry_id}`;

/**
 * One-click filing is allowed only when every eligibility flag the server sent is true and the
 * safety check lists no blockers. Missing flags count as "not eligible".
 */
function getProposalGate(p: AccusationProposal): { eligible: boolean; reasons: string[] } {
  const sc = p.safety_check ?? null;
  const flags: unknown[] = [p.auto_accuse_eligible];
  if (sc && typeof sc.auto_accuse_eligible === 'boolean') flags.push(sc.auto_accuse_eligible);
  if (sc && typeof sc.eligible === 'boolean') flags.push(sc.eligible);
  const blockers = (sc?.blockers ?? []).filter((b) => typeof b === 'string' && b.trim() !== '');
  const eligible = flags.every((f) => f === true) && blockers.length === 0;
  if (eligible) return { eligible, reasons: [] };
  let reasons = blockers.length > 0 ? blockers : (sc?.warnings ?? []).filter((w) => w && w.trim() !== '');
  if (reasons.length === 0) {
    reasons = (p.auto_accuse_reason || '')
      .split(/;\s+/)
      .map((s) => s.trim())
      .filter(Boolean);
  }
  if (reasons.length === 0) reasons = ['Needs a human review before filing.'];
  return { eligible, reasons };
}

/** Error text including any structured blockers the server attached. */
function describeError(e: any): string {
  const msg = String(e?.message || 'Request failed.');
  const blockers: string[] = Array.isArray(e?.blockers) ? e.blockers : [];
  return blockers.length > 0 ? `${msg} — ${blockers.join(' · ')}` : msg;
}

const isCaseClosed = (e: any) =>
  e?.code === 'CASE_CLOSED' || /found every culprit/i.test(String(e?.message || ''));

const MODE_META = {
  manual: {
    label: 'Manual Co-Pilot',
    short: 'Propose doc + chain · you click each step',
    icon: Hand,
  },
  assisted: {
    label: 'Assisted',
    short: 'Auto-loads docs · you approve accusations',
    icon: ShieldCheck,
  },
  autonomous: {
    label: 'Full Autopilot',
    short: 'Auto-loads docs & clears look-alikes · you approve accusations',
    icon: Zap,
  },
} as const;

// Assisted and Full Autopilot pause after this many paid requests in a row with no accusation-ready case.
const MAX_PAID_STEPS_WITHOUT_PROOF = 3;

export const AutopilotCard: React.FC<Props> = ({
  dataset,
  settings,
  clearedLeadIds,
  allTargetsConfirmed,
  confirmedCount,
  targetCulprits,
  leads,
  onOpenSettings,
  onDataChanged,
  onRecordSessionAccusation,
  onRecordSessionRequest,
  onClearLeadSilent,
  onInspectEntry,
  onOpenRequestGate,
  onEditProposalInDraft,
  onOpenDossiers,
}) => {
  const [proposalData, setProposalData] = useState<AutopilotProposalResponse | null>(null);
  const [loadingProposal, setLoadingProposal] = useState(false);
  const [activeProposal, setActiveProposal] = useState<AccusationProposal | null>(null);
  // Refs (not state) so a refresh right after dismissing/filing already sees the new keys.
  const dismissedRef = useRef<Set<string>>(new Set());
  const filedSuspectsRef = useRef<Set<string>>(new Set());
  const [gateBlock, setGateBlock] = useState<{ key: string; detail: AccusationGateDetail } | null>(null);
  const [showChain, setShowChain] = useState(true);
  const [showReasoning, setShowReasoning] = useState(false);

  const [stepping, setStepping] = useState(false);
  const [runningLoop, setRunningLoop] = useState(false);
  const [unitsSpentInRun, setUnitsSpentInRun] = useState(0);
  const [submittingAcc, setSubmittingAcc] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; msg: string } | null>(null);
  const [traceLog, setTraceLog] = useState<TraceLogItem[]>([]);
  const stopRef = useRef(false);
  const runningRef = useRef(false);
  // Latest cleared ids + request counter, so an older response can never overwrite a newer one.
  const clearedRef = useRef(clearedLeadIds);
  clearedRef.current = clearedLeadIds;
  const proposalSeqRef = useRef(0);
  const [proposalError, setProposalError] = useState(false);

  // Leaving the page removes the Stop button, so it must stop the loop: otherwise it keeps spending units.
  useEffect(
    () => () => {
      stopRef.current = true;
    },
    [],
  );

  const clearedKey = clearedLeadIds.join(',');

  const caseClosedNote =
    dataset === 'practice'
      ? `All ${targetCulprits} practice culprits are already confirmed by the API. Turn off "Hide API Accusations" in ⋮ to see every filed dossier.`
      : `The API says every culprit on ${dataset} is already accounted for. Open Filed Dossiers to review what was filed.`;

  const refreshProposal = useCallback(async () => {
    const seq = ++proposalSeqRef.current;
    setLoadingProposal(true);
    try {
      const res = await api.getAutopilotProposal(dataset, clearedRef.current);
      if (seq !== proposalSeqRef.current) return;
      setProposalError(false);
      setProposalData(res);
      // Never re-offer a dismissed proposal or a person already filed from this card.
      const firstUnseen = res.pending_accusations.find(
        (p) => !dismissedRef.current.has(proposalKey(p)) && !filedSuspectsRef.current.has(p.suspect.person_id),
      );
      // Only fill an empty slot; never swap out the proposal the user is currently reading.
      // While the loop runs, keep its Stop button on screen.
      if (firstUnseen && !runningRef.current) {
        setActiveProposal((prev) => prev ?? firstUnseen);
      }
    } catch {
      if (seq === proposalSeqRef.current) setProposalError(true);
    } finally {
      if (seq === proposalSeqRef.current) setLoadingProposal(false);
    }
  }, [dataset]);

  // Reset only when the dataset changes. Clearing a lead must not wipe the step log or feedback.
  useEffect(() => {
    dismissedRef.current = new Set();
    filedSuspectsRef.current = new Set();
    setGateBlock(null);
    setActiveProposal(null);
    setTraceLog([]);
    setFeedback(null);
  }, [dataset]);

  useEffect(() => {
    setActiveProposal((prev) => (prev?.lead_id && clearedRef.current.includes(prev.lead_id) ? null : prev));
    refreshProposal();
  }, [dataset, clearedKey, refreshProposal]);

  const appendLog = (step: AutopilotStepResponse) => {
    setTraceLog((prev) => [
      {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        entry_id: step.entry_id || '—',
        entity_name: step.entity_name || 'Lead',
        outcome: step.outcome,
        units: step.metered_units_spent || 0,
        summary:
          step.outcome === 'auto_accused'
            ? `Auto-filed accusation for ${step.proposal?.suspect.name || step.entity_name}`
            : step.outcome === 'proposal_ready'
              ? `Fraud indicated (${step.proposal?.suspect.name || step.entity_name}) — awaiting your approval`
              : step.outcome === 'cleared_innocent'
                ? step.verdict?.headline || 'Cleared as innocent look-alike'
                : step.verdict?.headline || step.message || 'Retrieved for review',
      },
      ...prev.slice(0, 14),
    ]);
  };

  // Manual 1-step execution: load the proposed 1-unit document & update everything
  const handleManualLoadNext = async () => {
    const nextDoc = proposalData?.next_document;
    if (!nextDoc || stepping) return;
    setStepping(true);
    setFeedback(null);
    try {
      const res = await api.runAutopilotStep(dataset, {
        mode: 'manual',
        lead_id: nextDoc.lead_id,
        entry_id: nextDoc.entry_id,
        auto_submit_accusation: false,
        require_multi_doc: settings.requireMultiDocForAutoAccuse,
        exclude_lead_ids: clearedLeadIds,
      });
      appendLog(res);
      if (res.entry_id) {
        onRecordSessionRequest?.([res.entry_id]);
      }
      if (res.benefit_probe && res.message) {
        setFeedback({ ok: true, msg: res.message });
      }
      if (res.outcome === 'proposal_ready' && res.proposal) {
        setActiveProposal(res.proposal);
      } else if (res.outcome === 'cleared_innocent' && res.lead_id && settings.autoClearLookalikes) {
        onClearLeadSilent(res.lead_id, res.verdict?.summary || 'Cleared after 1-unit verification');
      }
      await onDataChanged();
      await refreshProposal();
    } catch (e: any) {
      if (isCaseClosed(e)) {
        setFeedback({ ok: true, msg: `${e.message} (${caseClosedNote})` });
        setActiveProposal(null);
      } else {
        setFeedback({ ok: false, msg: describeError(e) });
      }
    } finally {
      setStepping(false);
    }
  };

  // Assisted or Autonomous multi-step loop with instant Stop
  const handleStartLoop = async () => {
    if (runningLoop) return;
    stopRef.current = false;
    runningRef.current = true;
    setRunningLoop(true);
    setUnitsSpentInRun(0);
    setFeedback(null);

    let spent = 0;
    let paidWithoutProof = 0; // paid requests in a row that produced no accusation-ready case
    const localCleared = [...clearedLeadIds];

    try {
      while (!stopRef.current) {
        const res = await api.runAutopilotStep(dataset, {
          mode: settings.mode,
          auto_submit_accusation: settings.mode === 'autonomous',
          require_multi_doc: settings.requireMultiDocForAutoAccuse,
          exclude_lead_ids: localCleared,
        });

        if (res.done || res.outcome === 'no_more_leads') {
          setFeedback({ ok: true, msg: 'No more pending leads to request.' });
          break;
        }

        const paidNow = res.metered_units_spent || 0;
        spent += paidNow;
        setUnitsSpentInRun(spent);
        appendLog(res);
        if (res.outcome === 'proposal_ready' || res.outcome === 'auto_accused' || res.engine_case_ready) {
          paidWithoutProof = 0;
        } else if (paidNow > 0) {
          paidWithoutProof += 1;
        }
        if (res.entry_id) {
          onRecordSessionRequest?.([res.entry_id]);
        }

        if (res.outcome === 'cleared_innocent' && res.lead_id) {
          localCleared.push(res.lead_id);
          if (settings.autoClearLookalikes) {
            onClearLeadSilent(res.lead_id, res.verdict?.summary || 'Auto-cleared by exculpatory evidence');
          }
        }

        await onDataChanged();

        if (res.engine_case_ready) {
          setFeedback({ ok: true, msg: `Paused: ${res.message || 'a benefit check completed a case.'}` });
          break;
        }

        if (res.outcome === 'proposal_ready' && res.proposal) {
          setActiveProposal(res.proposal);
          const autoFileError =
            res.accusation_result && typeof res.accusation_result.error === 'string'
              ? ` Autopilot did not file: ${res.accusation_result.error}`
              : '';
          setFeedback({
            ok: !autoFileError,
            msg:
              (settings.mode === 'assisted'
                ? `Paused for your approval: review the evidence chain for ${res.proposal.suspect.name}.`
                : `Paused for human review: ${res.proposal.filing_note || res.proposal.auto_accuse_reason}`) + autoFileError,
          });
          break;
        }

        if (paidWithoutProof >= MAX_PAID_STEPS_WITHOUT_PROOF) {
          setFeedback({
            ok: true,
            msg: `Paused: ${MAX_PAID_STEPS_WITHOUT_PROOF} paid requests in a row added no accusation-ready case (${spent} unit${spent === 1 ? '' : 's'} this run). Review the leads before spending more.`,
          });
          break;
        }

        if (res.outcome === 'auto_accused') {
          if (res.accusation_result?.accusation_id) {
            onRecordSessionAccusation?.(res.accusation_result.accusation_id);
          }
          if (res.proposal) filedSuspectsRef.current.add(res.proposal.suspect.person_id);
          setFeedback({
            ok: true,
            msg: `Autopilot filed accusation for ${res.proposal?.suspect.name || res.entity_name}.`,
          });
        }
      }
    } catch (e: any) {
      if (isCaseClosed(e)) {
        setFeedback({ ok: true, msg: `${e.message} (${caseClosedNote})` });
        setActiveProposal(null);
      } else {
        // Stop the loop on any error (including a 409 from the accusation gate) and show why.
        setFeedback({ ok: false, msg: describeError(e) });
      }
    } finally {
      runningRef.current = false;
      setRunningLoop(false);
      await refreshProposal();
    }
  };

  const handleStopLoop = () => {
    stopRef.current = true;
  };

  const handleApproveAccusation = async (prop: AccusationProposal) => {
    // Hard client-side guard: the button is disabled too, but never file an ineligible proposal.
    if (!getProposalGate(prop).eligible || filedSuspectsRef.current.has(prop.suspect.person_id)) return;
    setSubmittingAcc(true);
    setFeedback(null);
    setGateBlock(null);
    try {
      const res = await api.submitAccusation(dataset, {
        name: prop.suspect.name,
        employee_id: prop.suspect.employee_no || prop.suspect.person_id,
        transaction_ids: prop.transaction_ids,
        document_ids: prop.document_ids,
        reasoning: prop.draft_reasoning,
      });
      if (res.accusation_id) {
        onRecordSessionAccusation?.(res.accusation_id);
      }
      filedSuspectsRef.current.add(prop.suspect.person_id);
      dismissedRef.current.add(proposalKey(prop));
      setFeedback({
        ok: res.correct !== false,
        msg:
          res.message ||
          (res.correct === true
            ? `Confirmed by API (correct: true): ${prop.suspect.name}`
            : `Accusation submitted for ${prop.suspect.name}.`),
      });
      setActiveProposal(null);
      await onDataChanged();
      await refreshProposal();
    } catch (e: any) {
      const block = getAccusationGateBlock(e);
      if (block) {
        // Keep the proposal open, show the server's message + blockers next to the disabled button.
        if (block.code === 'already_accused') filedSuspectsRef.current.add(prop.suspect.person_id);
        setGateBlock({ key: proposalKey(prop), detail: block });
      } else if (isCaseClosed(e)) {
        setFeedback({ ok: true, msg: `${e.message} (${caseClosedNote})` });
        setActiveProposal(null);
      } else {
        setFeedback({ ok: false, msg: describeError(e) });
      }
    } finally {
      setSubmittingAcc(false);
    }
  };

  const meta = MODE_META[settings.mode];
  const ModeIcon = meta.icon;
  const nextDoc = proposalData?.next_document || null;
  const nextLeadObj = nextDoc ? leads.find((l) => l.lead_id === nextDoc.lead_id) || null : null;

  const activeGate = activeProposal ? getProposalGate(activeProposal) : null;
  const activeServerBlock =
    activeProposal && gateBlock && gateBlock.key === proposalKey(activeProposal) ? gateBlock.detail : null;
  const activeAlreadyFiled = activeProposal ? filedSuspectsRef.current.has(activeProposal.suspect.person_id) : false;
  const canApprove = Boolean(activeGate?.eligible) && !activeServerBlock && !activeAlreadyFiled;
  const approveBlockReasons: string[] = activeServerBlock
    ? activeServerBlock.blockers
    : activeAlreadyFiled
      ? ['This person was already filed from this card.']
      : activeGate?.reasons ?? [];

  return (
    <section className="rounded-xl border border-stone-200 bg-white">
      {/* Optional Goal Complete Slim Banner inside the card when every target is API-confirmed (practice only) */}
      {allTargetsConfirmed && !activeProposal && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-t-xl border-b border-emerald-200 bg-emerald-50/70 px-5 py-3">
          <div className="flex items-center gap-2 text-xs text-emerald-900">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
            <InfoTooltip
              align="left"
              position="bottom"
              content={`Confirmed means the Audit Clue API returned correct: true for all ${targetCulprits} ${dataset} accusations.`}
            >
              <span className="cursor-help font-semibold underline decoration-emerald-400/70 decoration-dotted underline-offset-4">
                Goal Complete on {dataset} · {confirmedCount} of {targetCulprits} Accusations Confirmed by API
              </span>
            </InfoTooltip>
            <span className="hidden text-emerald-800/80 md:inline">
              — all target cases returned <code className="font-mono text-[11px]">correct: true</code>.
            </span>
          </div>
          <button
            type="button"
            onClick={onOpenDossiers}
            className="inline-flex items-center gap-1 rounded-lg bg-emerald-800 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-emerald-900"
          >
            Review Filed Dossiers <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Calm Top Control Strip: Active Autonomy Mode + 1-Click Settings */}
      <div
        className={`flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 bg-stone-50/60 px-5 py-2.5 ${
          !(allTargetsConfirmed && !activeProposal) ? 'rounded-t-xl' : ''
        }`}
      >
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-stone-900 px-2.5 py-0.5 font-medium text-white">
            <ModeIcon className="h-3 w-3" />
            {meta.label}
          </span>
          <span className="text-stone-500">{meta.short}</span>
        </div>

        <button
          type="button"
          onClick={onOpenSettings}
          className="inline-flex items-center gap-1 text-xs font-medium text-stone-600 transition hover:text-stone-900"
        >
          <SlidersHorizontal className="h-3 w-3" /> Change mode
        </button>
      </div>

      {/* Feedback Notice */}
      {feedback && (
        <div
          className={`border-b px-5 py-2.5 text-xs ${
            feedback.ok
              ? 'border-emerald-200 bg-emerald-50/70 text-emerald-900'
              : 'border-rose-200 bg-rose-50 text-rose-800'
          }`}
        >
          {feedback.msg}
        </div>
      )}

      {/* BODY STATE A: Pending Accusation Proposal Awaiting Human Approval */}
      {activeProposal ? (
        <div className="space-y-4 bg-rose-50/25 p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2 text-xs font-semibold tracking-wide text-rose-700 uppercase">
                <AlertCircle className="h-3.5 w-3.5" />
                Approval Required · Proposed Accusation
              </div>
              <div className="mt-1 flex flex-wrap items-baseline gap-2">
                <h2 className="text-lg font-semibold text-stone-900">{activeProposal.suspect.name}</h2>
                <span className="font-mono text-xs text-stone-500">
                  {activeProposal.suspect.person_id}
                  {activeProposal.suspect.employee_no ? ` · #${activeProposal.suspect.employee_no}` : ''}
                </span>
                <span className="text-xs text-stone-500">{activeProposal.suspect.title}</span>
              </div>
            </div>

            <div className="text-right">
              <div className="font-mono text-base font-semibold text-stone-900 tabular-nums">
                {fmtMoney(activeProposal.total_amount)}
              </div>
              <div className="text-xs text-stone-500">
                {activeProposal.transaction_ids.length}{' '}
                {activeProposal.transaction_ids.length === 1 ? 'entry' : 'entries'} ·{' '}
                {activeProposal.cited_documents.length} {activeProposal.cited_documents.length === 1 ? 'doc' : 'docs'}
              </div>
            </div>
          </div>

          {/* 3-Step Evidence Chain */}
          <ol className="space-y-2 rounded-lg border border-stone-200 bg-white p-3.5 text-xs">
            {activeProposal.evidence_chain.map((item) => (
              <li key={item.step} className="leading-relaxed text-stone-700">
                <strong className="text-stone-900">{item.step}:</strong> {expandShorthand(item.detail)}
              </li>
            ))}
          </ol>

          {/* Cited Docs + Reasoning Toggle */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              {activeProposal.cited_documents.slice(0, 5).map((d) => (
                <span
                  key={d.document_id}
                  className="inline-flex items-center gap-1 rounded border border-stone-200 bg-white px-2 py-0.5 font-mono text-[11px] text-stone-700"
                >
                  <FileText className="h-3 w-3 text-stone-400" />
                  {d.filename}
                </span>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setShowReasoning((v) => !v)}
              className="font-medium text-stone-600 underline underline-offset-2 hover:text-stone-900"
            >
              {showReasoning ? 'Hide drafted reasoning' : 'Preview drafted reasoning'}
            </button>
          </div>

          {showReasoning && (
            <pre className="max-h-44 overflow-auto rounded-lg border border-stone-200 bg-white p-3 font-sans text-xs leading-relaxed whitespace-pre-wrap text-stone-700">
              {activeProposal.draft_reasoning}
            </pre>
          )}

          {/* Why one-click filing is off: plain blockers from the safety check or the server's 409 */}
          {!canApprove && (
            <div
              role={activeServerBlock ? 'alert' : undefined}
              className="space-y-1 rounded-lg border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-950"
            >
              <div className="font-semibold">
                {activeServerBlock
                  ? activeServerBlock.code === 'already_accused'
                    ? 'Not filed: this person is already accused'
                    : 'Not filed: the server safety gate blocked it'
                  : activeAlreadyFiled
                    ? 'Already filed'
                    : 'Not ready to file yet'}
              </div>
              {activeServerBlock?.message && (
                <p className="leading-relaxed text-amber-900">{activeServerBlock.message}</p>
              )}
              {approveBlockReasons.length > 0 && (
                <ul className="space-y-0.5 leading-relaxed text-amber-900">
                  {approveBlockReasons.map((r, i) => (
                    <li key={i}>• {r}</li>
                  ))}
                </ul>
              )}
              {!activeAlreadyFiled && activeServerBlock?.code !== 'already_accused' && (
                <p className="text-[11px] text-amber-900/80">
                  To file anyway, use Edit in Draft and write down why.
                </p>
              )}
            </div>
          )}

          {/* Approval Actions */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-rose-200/60 pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={submittingAcc || !canApprove}
                onClick={() => handleApproveAccusation(activeProposal)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <Send className="h-3.5 w-3.5" />
                {submittingAcc ? 'Submitting to API...' : `Approve & File Accusation (${dataset.toUpperCase()})`}
              </button>
              <button
                type="button"
                onClick={() => onEditProposalInDraft(activeProposal)}
                className="rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs font-medium text-stone-700 hover:border-stone-400"
              >
                Edit in Draft
              </button>
              <button
                type="button"
                onClick={() => onInspectEntry(activeProposal.entry_id, activeProposal.lead_id)}
                className="rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs font-medium text-stone-700 hover:border-stone-400"
              >
                Inspect Documents
              </button>
            </div>

            <button
              type="button"
              onClick={() => {
                dismissedRef.current.add(proposalKey(activeProposal));
                setActiveProposal(null);
              }}
              className="text-xs text-stone-500 hover:text-stone-900"
            >
              Dismiss
            </button>
          </div>
        </div>
      ) : settings.mode === 'manual' ? (
        /* BODY STATE B1: MANUAL MODE — Proposed Next Document + Evidence Chain + 1-Click Load */
        <div className="p-5 space-y-3.5">
          {loadingProposal && !nextDoc ? (
            <div className="text-xs text-stone-500">Computing next highest-VoI document proposal...</div>
          ) : nextDoc ? (
            <>
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-stone-500">
                    <ProposedEntryHover doc={nextDoc}>
                      <span className="font-semibold text-stone-800">Proposed Next Document</span>
                      <span className="font-mono text-stone-700 underline decoration-stone-400/70 decoration-dotted underline-offset-2">
                        {nextDoc.entry_id}
                      </span>
                    </ProposedEntryHover>
                    <span>·</span>
                    <span>{CATEGORY_LABELS[nextDoc.category] || nextDoc.category}</span>
                    <span>·</span>
                    <span className="font-mono font-medium text-stone-800 tabular-nums">
                      {fmtMoney(nextDoc.materiality)}
                    </span>
                  </div>
                  <div className="text-base font-semibold text-stone-900">{nextDoc.entity_name}</div>
                </div>

                <div className="flex shrink-0 items-center gap-2">
                  {nextLeadObj && (
                    <button
                      type="button"
                      onClick={() => onOpenRequestGate(nextLeadObj)}
                      className="rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs font-medium text-stone-700 transition hover:border-stone-400"
                    >
                      Review Gate
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={stepping}
                    onClick={handleManualLoadNext}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-40"
                  >
                    {stepping ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading &amp; Analyzing...
                      </>
                    ) : (
                      <>
                        <Download className="h-3.5 w-3.5" />
                        Load Next Document ({nextDoc.cost_units} {nextDoc.cost_units === 1 ? 'unit' : 'units'})
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* Evidence Chain Explaining Why This Document Is Proposed Next */}
              <div className="rounded-lg border border-stone-200/80 bg-stone-50/70">
                <button
                  type="button"
                  onClick={() => setShowChain((v) => !v)}
                  className="flex w-full items-center justify-between px-3.5 py-2 text-xs font-medium text-stone-600 hover:text-stone-900"
                >
                  <span className="inline-flex items-center gap-1.5">
                    {showChain ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                    Evidence chain for this proposal
                  </span>
                  <span className="font-mono text-[11px] text-stone-400">VoI {nextDoc.voi_score}</span>
                </button>
                {showChain && (
                  <ol className="space-y-1.5 border-t border-stone-200/70 px-3.5 py-2.5 text-xs text-stone-600">
                    {nextDoc.evidence_chain.map((step) => (
                      <li key={step.step} className="leading-relaxed">
                        <strong className="text-stone-800">{step.step}:</strong> {expandShorthand(step.detail)}
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </>
          ) : proposalError ? (
            <div className="text-xs text-rose-800">
              Could not load the next document proposal.{' '}
              <button type="button" onClick={refreshProposal} className="font-medium underline underline-offset-2">
                Retry
              </button>
            </div>
          ) : (
            <div className="text-xs text-stone-500">All pending leads have been reviewed or cleared.</div>
          )}
        </div>
      ) : (
        /* BODY STATE B2: ASSISTED OR AUTONOMOUS LOOP RUNNER */
        <div className="flex flex-wrap items-center justify-between gap-4 p-5">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="text-sm font-semibold text-stone-900">
              {settings.mode === 'assisted'
                ? 'Auto-load documents, pause for your accusation approval'
                : 'Full autopilot: auto-load documents & clear look-alikes, you approve every accusation'}
            </div>
            <p className="text-xs leading-relaxed text-stone-500">
              {nextDoc ? (
                <>
                  Next in VoI queue: <strong className="font-medium text-stone-700">{nextDoc.entity_name}</strong>{' '}
                  <ProposedEntryHover doc={nextDoc}>
                    <span className="font-mono text-[11px] text-stone-700 underline decoration-stone-400/70 decoration-dotted underline-offset-2">
                      {nextDoc.entry_id}
                    </span>
                  </ProposedEntryHover>
                  {' · '}
                </>
              ) : (
                'No pending leads left in queue. '
              )}
              {settings.mode === 'assisted'
                ? 'Stops when fraud evidence is ready so you can review the chain and approve the API call.'
                : 'Never files by itself: stops when an accusation is ready for your approval.'}{' '}
              {`Also pauses after ${MAX_PAID_STEPS_WITHOUT_PROOF} paid requests in a row that add no accusation-ready case.`}
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {runningLoop ? (
              <button
                type="button"
                onClick={handleStopLoop}
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-700 px-4 py-2 text-xs font-medium text-white transition hover:bg-rose-800"
              >
                <Square className="h-3 w-3 fill-current" />
                Stop ({unitsSpentInRun}u pulled)
              </button>
            ) : (
              <button
                type="button"
                disabled={!nextDoc}
                onClick={handleStartLoop}
                className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-40"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                {settings.mode === 'assisted' ? 'Run Assisted' : 'Start Autopilot'}
              </button>
            )}
          </div>
        </div>
      )}

      {/* Live Step-by-Step Trace Log (only shown once at least 1 step has run) */}
      {traceLog.length > 0 && (
        <div className="border-t border-stone-100 bg-stone-50/50 px-5 py-3 space-y-1.5">
          <div className="flex items-center justify-between text-[11px] font-semibold tracking-wide text-stone-400 uppercase">
            <span>Recent Steps ({traceLog.length})</span>
            <button
              type="button"
              onClick={() => setTraceLog([])}
              className="font-normal normal-case text-stone-400 hover:text-stone-700"
            >
              Clear log
            </button>
          </div>
          <div className="max-h-36 space-y-1 overflow-y-auto">
            {traceLog.map((item) => (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-stone-200/70 bg-white px-3 py-1.5 text-xs"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span
                    className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                      item.outcome === 'auto_accused'
                        ? 'bg-emerald-600'
                        : item.outcome === 'proposal_ready'
                          ? 'bg-rose-600'
                          : item.outcome === 'cleared_innocent'
                            ? 'bg-stone-400'
                            : 'bg-amber-500'
                    }`}
                  />
                  <span className="font-medium text-stone-900">{item.entity_name}</span>
                  <span className="font-mono text-[11px] text-stone-400">{item.entry_id}</span>
                  <span className="truncate text-stone-600">— {item.summary}</span>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <span className="font-mono text-[11px] text-stone-400">{item.units}u</span>
                  {item.entry_id !== '—' && (
                    <button
                      type="button"
                      onClick={() => onInspectEntry(item.entry_id)}
                      className="font-medium text-stone-700 hover:text-stone-900"
                    >
                      Inspect →
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
};
