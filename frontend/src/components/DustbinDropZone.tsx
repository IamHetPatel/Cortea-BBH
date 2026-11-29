import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { CheckCircle2, RotateCcw, X } from 'lucide-react';
import type { Accusation, AccusationSafetyCheck, DatasetName, StaffMember } from '../types';
import { ENABLE_BIN } from './binConfig';
import { BinIcon } from './BinIcon';
import { DraggableVerdictWrapper, type VerdictCardItem } from './DraggableVerdictWrapper';
import './bin.css';

interface Props {
  dataset: DatasetName;
  mode: 'dossier' | 'draft';
  standingCases: Accusation[];
  selectedPerson: StaffMember | null;
  safetyCheck: AccusationSafetyCheck | null;
  allValid: boolean;
  submitting: boolean;
  feedback: { ok: boolean; msg: string } | null;
  onConfirmExistingSubmit: () => Promise<void> | void;
}

const REJECT_QUIPS: Record<'already_accused' | 'clean' | 'unproven', string> = {
  already_accused: 'Already in the bin. Greedy.',
  clean: "Nice try. This one's clean.",
  unproven: 'Not enough evidence for the bin.',
};

/**
 * Purely additive "Dustbin of Doom" drag-and-drop layer for the verdict stage.
 * - Starts empty (0 of N) so you can drag & drop every confirmed/filed culprit into the Audit Bin
 *   one by one (zero duplicate API calls; click the Bin to view everyone tossed in + Reset to replay).
 * - On Draft Verdict, dropping an eligible new suspect opens the confirmation modal and invokes
 *   the exact existing submit handler; ineligible/clean drafts are shaken & spat back.
 */
export const DustbinDropZone: React.FC<Props> = ({
  dataset,
  mode,
  standingCases,
  selectedPerson,
  safetyCheck,
  allValid,
  submitting,
  feedback,
  onConfirmExistingSubmit,
}) => {
  if (!ENABLE_BIN) return null;

  const binRef = useRef<HTMLDivElement | null>(null);
  const [nearBin, setNearBin] = useState(false);
  const [slamming, setSlamming] = useState(false);
  const [shaking, setShaking] = useState(false);
  const [burping, setBurping] = useState(false);
  const [binListOpen, setBinListOpen] = useState(false);
  const [tossedIds, setTossedIds] = useState<string[]>([]);
  const [cardPhase, setCardPhase] = useState<Record<string, 'idle' | 'crumpling' | 'spitting'>>({});
  const [pendingConfirm, setPendingConfirm] = useState<VerdictCardItem | null>(null);
  const [awaitingSubmit, setAwaitingSubmit] = useState(false);
  const [stamp, setStamp] = useState<{ text: string; tone: 'stone' | 'emerald' | 'rose' } | null>(null);
  const [banner, setBanner] = useState<{ quip: string; reason: string } | null>(null);
  const [liveAnnouncement, setLiveAnnouncement] = useState('');

  useEffect(() => {
    setTossedIds([]);
    setStamp(null);
    setBanner(null);
  }, [dataset]);

  const tossedSet = useMemo(() => new Set(tossedIds), [tossedIds]);
  const binnedCases = useMemo(
    () => standingCases.filter((acc) => tossedSet.has(acc.accusation_id)),
    [standingCases, tossedSet],
  );
  const targetCount = standingCases.length > 0 ? standingCases.length : dataset === 'practice' ? 6 : 20;

  // Build draggable cards: untossed filed culprits (ready to drag into bin!) + active Draft suspect
  const cards = useMemo<VerdictCardItem[]>(() => {
    const out: VerdictCardItem[] = [];
    const standingNames = new Set(standingCases.map((c) => c.name.trim().toLowerCase()));
    const standingEmpIds = new Set(
      standingCases.map((c) => String(c.employee_id || '').trim().toLowerCase()).filter(Boolean),
    );

    if (mode === 'draft' && selectedPerson) {
      const alreadyFiled =
        standingNames.has(selectedPerson.name.trim().toLowerCase()) ||
        (selectedPerson.employee_no && standingEmpIds.has(selectedPerson.employee_no.trim().toLowerCase()));
      const isClean = Boolean(
        safetyCheck?.is_keyer_only || safetyCheck?.engine_verification?.status === 'vetoed',
      );
      const eligible = !alreadyFiled && allValid && !isClean;
      let ineligibleKind: VerdictCardItem['ineligibleKind'];
      let ineligibleReason = '';

      if (alreadyFiled) {
        ineligibleKind = 'already_accused';
        ineligibleReason = `${selectedPerson.name} already has a standing accusation on ${dataset}.`;
      } else if (isClean) {
        ineligibleKind = 'clean';
        ineligibleReason =
          safetyCheck?.blockers?.[0] ||
          safetyCheck?.engine_verification?.summary ||
          'Keyer-only or vetoed by exculpatory control.';
      } else if (!allValid) {
        ineligibleKind = 'unproven';
        ineligibleReason =
          safetyCheck?.blockers?.[0] ||
          'Complete person, entries (1–100), pinned docs (1–20), and reasoning (50+ chars).';
      }

      out.push({
        id: `draft:${selectedPerson.person_id}`,
        name: selectedPerson.name,
        subtitle: eligible ? `Ready to file · ${selectedPerson.title}` : ineligibleReason,
        eligible,
        ineligibleKind,
        ineligibleReason,
      });
    }

    // Confirmed / standing culprits not yet tossed into the bin are draggable!
    standingCases.forEach((acc) => {
      if (tossedSet.has(acc.accusation_id)) return;
      out.push({
        id: `filed:${acc.accusation_id}`,
        name: acc.name,
        subtitle:
          acc.correct === true
            ? `API-confirmed culprit · #${acc.employee_id || 'verified'} · drag to bin`
            : `Standing verdict · drag to bin`,
        eligible: true,
      });
    });

    return out;
  }, [dataset, mode, selectedPerson, safetyCheck, allValid, standingCases, tossedSet]);

  // Observe real existing submit outcome for newly drafted accusations
  useEffect(() => {
    if (!awaitingSubmit || submitting || !feedback) return;
    setAwaitingSubmit(false);
    if (feedback.ok) {
      setBurping(true);
      const stampText =
        dataset === 'final'
          ? 'FILED UNDER: NOPE'
          : /incorrect|wrong|false/i.test(feedback.msg)
            ? 'INCORRECT'
            : 'CONFIRMED';
      const tone =
        stampText === 'CONFIRMED' ? 'emerald' : stampText === 'INCORRECT' ? 'rose' : 'stone';
      setStamp({ text: stampText, tone });
      setLiveAnnouncement(`Filed via Audit Bin: ${stampText}.`);
      window.setTimeout(() => setBurping(false), 500);
    } else {
      setShaking(true);
      setLiveAnnouncement(`Filing rejected: ${feedback.msg}`);
      window.setTimeout(() => setShaking(false), 460);
    }
  }, [awaitingSubmit, submitting, feedback, dataset]);

  const handleTriggerBin = (item: VerdictCardItem) => {
    setBanner(null);
    setStamp(null);

    if (!item.eligible) {
      const kind = item.ineligibleKind || 'unproven';
      const quip = REJECT_QUIPS[kind];
      const reason = item.ineligibleReason || 'Does not meet the accusation gate.';
      setShaking(true);
      setCardPhase((p) => ({ ...p, [item.id]: 'spitting' }));
      setBanner({ quip, reason });
      setLiveAnnouncement(`${quip} ${reason}`);
      window.setTimeout(() => {
        setShaking(false);
        setCardPhase((p) => ({ ...p, [item.id]: 'idle' }));
      }, 480);
      return;
    }

    // Already-filed culprit card -> crumple, slam, burp, stamp, and add to the Audit Bin list (0 API calls)
    if (item.id.startsWith('filed:')) {
      const accId = item.id.slice('filed:'.length);
      setCardPhase((p) => ({ ...p, [item.id]: 'crumpling' }));
      setSlamming(true);
      window.setTimeout(() => {
        setSlamming(false);
        setTossedIds((prev) => (prev.includes(accId) ? prev : [...prev, accId]));
        setBurping(true);
        const stampText = dataset === 'final' ? 'FILED UNDER: NOPE' : 'CONFIRMED';
        setStamp({ text: `${item.name} · ${stampText}`, tone: dataset === 'final' ? 'stone' : 'emerald' });
        setLiveAnnouncement(`Tossed ${item.name} into the Audit Bin.`);
        setCardPhase((p) => ({ ...p, [item.id]: 'idle' }));
        window.setTimeout(() => setBurping(false), 520);
      }, 420);
      return;
    }

    // New draft suspect -> crumple, slam, then open confirmation modal calling existing executeSubmit
    setCardPhase((p) => ({ ...p, [item.id]: 'crumpling' }));
    setSlamming(true);
    setLiveAnnouncement(`${item.name} dropped into Audit Bin. Confirmation required before filing.`);
    window.setTimeout(() => {
      setSlamming(false);
      setCardPhase((p) => ({ ...p, [item.id]: 'idle' }));
      setPendingConfirm(item);
    }, 420);
  };

  const handleCancelConfirm = () => {
    if (!pendingConfirm) return;
    const id = pendingConfirm.id;
    setPendingConfirm(null);
    setCardPhase((p) => ({ ...p, [id]: 'spitting' }));
    setLiveAnnouncement(`Cancelled. ${pendingConfirm.name} returned from the bin.`);
    window.setTimeout(() => {
      setCardPhase((p) => ({ ...p, [id]: 'idle' }));
    }, 440);
  };

  const handleProceedConfirm = async () => {
    setPendingConfirm(null);
    setAwaitingSubmit(true);
    await onConfirmExistingSubmit();
  };

  const portalContent =
    typeof document !== 'undefined'
      ? createPortal(
          <>
            {/* Popover showing the culprits you have tossed into the Audit Bin */}
            {binListOpen && (
              <div
                role="dialog"
                aria-label="Culprits inside Audit Bin"
                className="fixed right-5 bottom-22 z-50 w-80 max-w-[calc(100vw-2.5rem)] overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-2xl"
              >
                <div className="flex items-center justify-between border-b border-stone-100 bg-stone-50 px-4 py-2.5">
                  <div>
                    <div className="text-xs font-semibold text-stone-900">
                      Inside the Audit Bin ({binnedCases.length} of {targetCount})
                    </div>
                    <div className="text-[11px] text-stone-500">
                      Culprits tossed into the bin
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    {binnedCases.length > 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          setTossedIds([]);
                          setStamp(null);
                        }}
                        title="Empty bin to replay drag & drop"
                        className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2 py-1 text-[10px] font-medium text-stone-600 hover:border-stone-400 hover:text-stone-900"
                      >
                        <RotateCcw className="h-3 w-3" /> Reset
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => setBinListOpen(false)}
                      aria-label="Close bin list"
                      className="rounded-lg p-1 text-stone-400 hover:bg-stone-200/60 hover:text-stone-900"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <div className="max-h-72 divide-y divide-stone-100 overflow-y-auto">
                  {binnedCases.length === 0 ? (
                    <div className="px-4 py-6 text-center text-xs text-stone-500">
                      Bin is empty ({binnedCases.length} of {targetCount}). Drag a culprit card from Audit Bin Staging below and drop it here!
                    </div>
                  ) : (
                    binnedCases.map((acc, i) => (
                      <div key={acc.accusation_id} className="flex items-center justify-between gap-2 px-4 py-2.5 text-xs">
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono text-[10px] text-stone-400">
                              {String(i + 1).padStart(2, '0')}
                            </span>
                            <span className="truncate font-semibold text-stone-900">{acc.name}</span>
                          </div>
                          <div className="mt-0.5 font-mono text-[10px] text-stone-500">
                            {acc.employee_id ? `#${acc.employee_id} · ` : ''}
                            {acc.transaction_ids?.length || 0} entries
                          </div>
                        </div>
                        <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-800">
                          <CheckCircle2 className="h-3 w-3" />
                          {acc.correct === true ? 'Confirmed' : 'Standing'}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </div>
            )}

            {/* Lower-right Viewport-Pinned SVG Audit Bin */}
            <div
              ref={binRef}
              role="button"
              tabIndex={0}
              aria-expanded={binListOpen}
              aria-label={`Audit Bin. ${binnedCases.length} of ${targetCount} culprits tossed in. Click to view list or drop a verdict card here.`}
              onClick={() => setBinListOpen((v) => !v)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  setBinListOpen((v) => !v);
                }
              }}
              className={`fixed right-5 bottom-5 z-50 flex cursor-pointer items-center gap-3 rounded-2xl border px-3.5 py-2.5 shadow-xl transition-colors select-none ${
                shaking
                  ? 'bin-shake border-rose-500 bg-rose-950 text-rose-50'
                  : nearBin
                    ? 'bin-wobble border-amber-500 bg-stone-900 text-amber-50'
                    : 'border-stone-700 bg-stone-900 text-stone-100 hover:border-stone-500'
              }`}
            >
              <BinIcon lidOpen={nearBin || binListOpen} slamming={slamming} burping={burping} />
              <div className="pr-1 text-left">
                <div className="text-xs font-semibold tracking-tight">Audit Bin</div>
                <div className="font-mono text-[11px] text-stone-300 tabular-nums">
                  {binnedCases.length} of {targetCount} · {binListOpen ? 'Hide' : 'View list'}
                </div>
              </div>
            </div>

            {/* Confirmation modal before invoking existing submit handler (for new drafts) */}
            {pendingConfirm && (
              <div
                className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/40 p-4 backdrop-blur-[1px]"
                onClick={handleCancelConfirm}
              >
                <div
                  role="dialog"
                  aria-label="Confirm Audit Bin filing"
                  className="w-full max-w-md rounded-2xl border border-stone-200 bg-white p-5 shadow-2xl space-y-4"
                  onClick={(e) => e.stopPropagation()}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h3 className="text-sm font-semibold text-stone-900">
                        File accusation for {pendingConfirm.name}?
                      </h3>
                      <p className="mt-1 text-xs text-stone-500">
                        This invokes the standard {dataset.toUpperCase()} accusation submission using your drafted entries, pinned documents, and reasoning.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={handleCancelConfirm}
                      aria-label="Cancel"
                      className="rounded-lg p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-800"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  <div className="flex items-center justify-end gap-2 pt-1">
                    <button
                      type="button"
                      onClick={handleCancelConfirm}
                      className="rounded-lg border border-stone-200 bg-white px-3.5 py-1.5 text-xs font-medium text-stone-700 hover:border-stone-400"
                    >
                      Cancel (Return Card)
                    </button>
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={handleProceedConfirm}
                      className="rounded-lg bg-stone-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-40"
                    >
                      {submitting ? 'Filing...' : `Confirm & File (${dataset.toUpperCase()})`}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </>,
          document.body,
        )
      : null;

  return (
    <div className="mt-6 space-y-3" aria-label="Audit Bin verdict tray">
      <div className="sr-only" aria-live="polite" aria-atomic="true">
        {liveAnnouncement}
      </div>

      <div className="rounded-xl border border-stone-200 bg-stone-50/70 p-4 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="font-semibold text-stone-800">
            Audit Bin Staging — Drag each culprit card into the Audit Bin (lower right)
          </span>
          <div className="flex items-center gap-2">
            <span className="font-mono text-[11px] text-stone-500">
              {binnedCases.length} of {targetCount} in bin
            </span>
            {binnedCases.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setTossedIds([]);
                  setStamp(null);
                }}
                className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2 py-0.5 text-[11px] font-medium text-stone-600 hover:border-stone-400 hover:text-stone-900"
              >
                <RotateCcw className="h-3 w-3" /> Reset bin
              </button>
            )}
          </div>
        </div>

        {banner && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950">
            <strong>{banner.quip}</strong>{' '}
            <span className="text-amber-900">{banner.reason}</span>
          </div>
        )}

        {stamp && (
          <div
            className={`bin-stamp inline-block rounded-md border px-3 py-1 font-mono text-xs font-semibold tracking-wider uppercase ${
              stamp.tone === 'emerald'
                ? 'border-emerald-300 bg-emerald-50 text-emerald-900'
                : stamp.tone === 'rose'
                  ? 'border-rose-300 bg-rose-50 text-rose-900'
                  : 'border-stone-300 bg-stone-100 text-stone-800'
            }`}
          >
            {stamp.text}
          </div>
        )}

        {cards.length === 0 ? (
          <div className="rounded-lg border border-dashed border-stone-300 bg-white px-4 py-5 text-center text-xs text-stone-600">
            All {targetCount} culprits have been tossed into the Audit Bin! Click the Audit Bin in the lower right to view them, or click <strong>Reset bin</strong> to replay.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {cards.map((item) => (
              <DraggableVerdictWrapper
                key={item.id}
                item={item}
                binRef={binRef}
                phase={cardPhase[item.id] || 'idle'}
                onProximityChange={setNearBin}
                onTriggerBin={handleTriggerBin}
              />
            ))}
          </div>
        )}
      </div>

      {portalContent}
    </div>
  );
};
