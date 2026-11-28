import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowRight, Check, CheckCircle2, CircleDashed, FileText, Hash, ShieldCheck, X } from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, Person } from "@/api/types";
import {
  SLOT_IDS,
  SLOT_META,
  citedOf,
  groupRoleRecords,
  isClearedVerdict,
  slotRows,
  useHypothesis,
  verdictLabel,
} from "@/api/engine";
import { SourceDocumentDialog, type SourceDocumentTarget } from "@/components/SourceDocument";
import { InnocenceList } from "@/components/VerdictStrip";
import { useWorkspaceStore } from "@/store/workspaceStore";

const MIN_CHARS = 50;
const MAX_CHARS = 4000;
const HOLD_MS = 800;
const MAX_ENTRIES = 100;
const MAX_DOCS = 20;

function CheckRow({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <li className="flex items-start gap-2.5 text-[var(--text-xs)]">
      <span
        className={`mt-0.5 inline-flex h-4.5 w-4.5 shrink-0 items-center justify-center rounded-[var(--radius-chip)] border ${
          ok ? "border-ok bg-ok-soft text-ok" : "border-rule-2 bg-paper-3 text-muted"
        }`}
        aria-hidden="true"
      >
        {ok ? <Check className="h-3 w-3" /> : <CircleDashed className="h-3 w-3" />}
      </span>
      <span className={`min-w-0 ${ok ? "text-ink" : "text-muted"}`}>{children}</span>
    </li>
  );
}

export function AccusationModal({
  open,
  person,
  citedEntries,
  documents,
  onClose,
}: {
  open: boolean;
  person: Person | null;
  citedEntries: string[];
  documents: Doc[];
  onClose: () => void;
}) {
  const {
    mode,
    reasoningDrafts,
    setReasoningDraft,
    recordSessionAccusation,
  } = useWorkspaceStore();

  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);
  const isLiveMode = mode !== "fixture";

  const [consideredInnocent, setConsideredInnocent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [doneMsg, setDoneMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [holdProgress, setHoldProgress] = useState(0);
  const [doc, setDoc] = useState<SourceDocumentTarget | null>(null);

  const holdRafRef = useRef<number | null>(null);
  const holdStartRef = useRef<number | null>(null);
  // The parent passes a new onClose on every render (live data refetches re-render it): keep the latest
  // in a ref so the reset below runs only when the dialog opens, not on every background refetch.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const docOpenRef = useRef(false);
  docOpenRef.current = doc !== null;

  // Live engine: the case behind this person, read fresh so the gate reflects the engine, not the list row.
  const hypothesisId = isLiveMode ? (person?.hypothesisId ?? null) : null;
  const { data: h, isLoading: caseLoading, error: caseError } = useHypothesis(open ? hypothesisId : null);

  useEffect(() => {
    if (!open) return;
    setConsideredInnocent(false);
    setDoneMsg(null);
    setErrorMsg(null);
    setHoldProgress(0);
    setDoc(null);
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && !docOpenRef.current) onCloseRef.current();
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (holdRafRef.current) cancelAnimationFrame(holdRafRef.current);
    };
  }, [open, person?.id]);

  if (!open || !person) return null;

  const draft = reasoningDrafts[person.id] ?? "";
  const count = draft.length;
  const reasoningOk = count >= MIN_CHARS && count <= MAX_CHARS;

  // What would be cited: the engine case's lists in live mode, the caller's lists otherwise.
  const engineCited = h ? citedOf(h) : null;
  const entryList = isLiveMode && person.citedEntries.length > 0 ? person.citedEntries : citedEntries;
  const docList =
    isLiveMode && person.citedDocuments.length > 0
      ? person.citedDocuments
      : engineCited && engineCited.documents.length > 0
        ? engineCited.documents
        : documents.map((d) => d.id);
  const hasEntry = entryList.length >= 1 && entryList.length <= MAX_ENTRIES;
  const hasDoc = docList.length >= 1 && docList.length <= MAX_DOCS;

  // Live engine: only a hypothesis with all five proof slots filled and no veto may be accused.
  const engineAccusable = h ? h.status === "accusable" : person.status === "ready";
  const engineGateOpen = !isLiveMode || engineAccusable;
  const ready = hasEntry && hasDoc && reasoningOk && consideredInnocent && engineGateOpen;

  const people = h ? groupRoleRecords(h.role_records, h.person?.id) : [];
  const ruledOut = people.filter((p) => isClearedVerdict(p.verdict));
  const stillOpen = people.filter((p) => !isClearedVerdict(p.verdict));

  const currentStep = !hasEntry || !hasDoc ? 2 : !reasoningOk ? 3 : 4;
  const progressRatio = (currentStep - 1) / 3;

  async function handleFile() {
    if (!person || !ready || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await adapter.submitAccusation(dataset, {
        name: person.staffMatched ? person.name : person.id,
        employeeId: person.employeeId || person.id,
        personId: person.id,
        transactionIds: entryList,
        documentIds: docList,
        reasoning: draft,
        hypothesisId: person.hypothesisId ?? null,
      });
      recordSessionAccusation(res.accusation);
      setDoneMsg(
        res.dryRun
          ? "Fixture: nothing is sent. Recorded locally for review."
          : mode === "final-live"
            ? "Final live: accusation submitted (stands until withdrawn)."
            : res.accusation.practiceResult
              ? `Practice live: accusation submitted. Cortea says ${res.accusation.practiceResult.correct ? "correct" : "not correct"} (${res.accusation.practiceResult.entriesMatched} of ${res.accusation.practiceResult.entriesCited} entries matched).`
              : "Practice live: accusation submitted.",
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Accusation failed.");
    } finally {
      setSubmitting(false);
      setHoldProgress(0);
    }
  }

  function startHold() {
    if (!ready || submitting || !isLiveMode) return;
    holdStartRef.current = performance.now();
    const tick = (now: number) => {
      if (holdStartRef.current === null) return;
      const elapsed = now - holdStartRef.current;
      const pct = Math.min(1, elapsed / HOLD_MS);
      setHoldProgress(pct);
      if (pct >= 1) {
        holdStartRef.current = null;
        holdRafRef.current = null;
        handleFile();
        return;
      }
      holdRafRef.current = requestAnimationFrame(tick);
    };
    holdRafRef.current = requestAnimationFrame(tick);
  }

  function cancelHold() {
    if (holdRafRef.current) cancelAnimationFrame(holdRafRef.current);
    holdRafRef.current = null;
    holdStartRef.current = null;
    setHoldProgress(0);
  }

  const ringCircumference = 2 * Math.PI * 8;
  const ringOffset = ringCircumference * (1 - holdProgress);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="accuse-modal-title"
      className="ac-scrim fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
      style={{ background: "var(--color-scrim)" }}
      onClick={onClose}
    >
      <div
        className="ac-modal overlay-surface flex max-h-[94vh] w-full max-w-4xl flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header with Editorial Serif Title */}
        <div className="flex items-center justify-between gap-3 border-b border-rule px-6 py-4">
          <h2
            id="accuse-modal-title"
            className="editorial-dialog-title text-ink"
          >
            Accusation: {person.staffMatched ? person.name : "ID only"}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="btn min-h-[2rem] px-2"
            aria-label="Close accusation dialog"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 4-Step Progress Bar with animated fill line */}
        <div className="relative border-b border-rule bg-paper px-6 py-3">
          <div className="flex flex-wrap items-center gap-2 text-[var(--text-xs)]">
            {[
              { n: 1, label: "Person" },
              { n: 2, label: "Evidence" },
              { n: 3, label: "Reasoning" },
              { n: 4, label: "Confirm" },
            ].map((s, idx) => {
              const active = currentStep === s.n;
              const passed = currentStep > s.n;
              return (
                <div key={s.n} className="flex items-center gap-2">
                  <span
                    className={`inline-flex h-5 w-5 items-center justify-center rounded-full border text-[var(--text-xs)] font-medium transition-colors ${
                      active
                        ? "border-ink bg-ink text-paper-2"
                        : passed
                          ? "border-ok bg-ok-soft text-ok"
                          : "border-rule-2 text-muted"
                    }`}
                  >
                    {passed ? <Check className="h-3 w-3" /> : s.n}
                  </span>
                  <span className={active ? "font-medium text-ink" : "text-muted"}>
                    {s.label}
                  </span>
                  {idx < 3 && <ArrowRight className="h-3 w-3 text-muted" aria-hidden="true" />}
                </div>
              );
            })}
          </div>
          {/* Hairline step fill */}
          <div
            aria-hidden="true"
            className="absolute bottom-0 left-0 h-[2px] w-full origin-left bg-ink transition-transform duration-300"
            style={{ transform: `scaleX(${progressRatio})` }}
          />
        </div>

        {/* Body */}
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-5 overflow-y-auto p-6 md:grid-cols-12">
          {/* Pre-submit checklist (engine) */}
          <section className="space-y-4 md:col-span-7" aria-labelledby="presubmit-heading">
            <h3 id="presubmit-heading" className="text-[var(--text-sm)] font-medium text-ink">
              Pre-submit checklist
            </h3>

            {isLiveMode && hypothesisId == null && (
              <p className="console-well p-3 text-[var(--text-xs)] text-ink-2">
                The engine has no case for this person, so there is nothing it would accuse.
              </p>
            )}
            {isLiveMode && caseLoading && <div className="skeleton-block h-40 w-full" aria-busy="true" />}
            {isLiveMode && caseError instanceof Error && (
              <p role="alert" className="text-[var(--text-xs)] text-bad">{caseError.message}</p>
            )}

            {h && (
              <ul className="space-y-2" aria-label="Proof slots">
                {SLOT_IDS.map((s) => {
                  const top = slotRows(h, s).find((r) => r.field_label) ?? slotRows(h, s)[0];
                  return (
                    <CheckRow key={s} ok={h.slots[s]}>
                      <span className="font-medium">
                        <span className="measured">{s}</span> {SLOT_META[s].short}
                      </span>
                      {h.slots[s] ? (
                        top?.field_label ? (
                          <span className="text-ink-2">
                            : {top.field_label} <span className="measured text-ink">{top.field_value || "(blank)"}</span>
                          </span>
                        ) : (
                          <span className="text-ink-2">
                            :{" "}
                            {s === "S4"
                              ? "every check ran, none applies"
                              : s === "S5"
                                ? `${slotRows(h, s).filter((r) => r.document_id).length} documents held`
                                : "filled"}
                          </span>
                        )
                      ) : (
                        <span>: empty, {SLOT_META[s].label.toLowerCase()} not shown yet</span>
                      )}
                    </CheckRow>
                  );
                })}
                <CheckRow ok={h.vetoes === 0}>
                  {h.vetoes === 0 ? "No veto: no innocent explanation applies" : `${h.vetoes} veto: an innocent explanation applies`}
                </CheckRow>
                <CheckRow ok={h.status === "accusable"}>
                  Engine says <span className="font-medium">{h.status}</span>
                  {h.status === "accusable" ? " (case " + h.id + ")" : ""}
                </CheckRow>
              </ul>
            )}

            {!isLiveMode && (
              <ul className="space-y-2">
                <CheckRow ok={Boolean(person.id)}>Person identified ({person.id})</CheckRow>
              </ul>
            )}

            {/* Cited entries and documents */}
            <div className="space-y-2">
              <CheckRow ok={hasEntry}>
                {entryList.length} ledger {entryList.length === 1 ? "entry" : "entries"} cited (1 to {MAX_ENTRIES})
              </CheckRow>
              {entryList.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pl-7">
                  {entryList.slice(0, 12).map((e) => (
                    <span key={e} className="citation-chip cursor-default">
                      <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                      <span>{e}</span>
                    </span>
                  ))}
                  {entryList.length > 12 && <span className="text-[var(--text-xs)] text-muted">+{entryList.length - 12} more</span>}
                </div>
              )}
              <CheckRow ok={hasDoc}>
                {docList.length} held {docList.length === 1 ? "document" : "documents"} cited (1 to {MAX_DOCS})
              </CheckRow>
              {docList.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pl-7">
                  {docList.map((id) => (
                    <button
                      key={id}
                      type="button"
                      className="citation-chip"
                      onClick={() => (isLiveMode ? setDoc({ documentId: id, context: `Cited in the accusation of ${person.name}` }) : undefined)}
                      title={isLiveMode ? "Open the document" : id}
                    >
                      <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                      <span>{id}</span>
                    </button>
                  ))}
                </div>
              )}
              {!hasDoc && <p className="pl-7 text-[var(--text-xs)] text-muted">At least 1 received document ID is required before filing.</p>}
            </div>

            {/* Innocent explanations checked */}
            {h && (
              <div className="space-y-1.5">
                <CheckRow ok={h.slots.S4}>Innocent explanations checked</CheckRow>
                {h.slots.S4 && (
                  <div className="pl-7">
                    <InnocenceList rows={slotRows(h, "S4")} compact />
                  </div>
                )}
              </div>
            )}

            {/* Ruled out */}
            {h && (
              <div className="console-well space-y-1.5 p-3 text-[var(--text-xs)]">
                <p className="flex items-center gap-1.5 font-medium text-ink">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-ok" aria-hidden="true" />
                  <span>Ruled out ({ruledOut.length})</span>
                </p>
                {people.length === 0 && <p className="text-ink-2">Nobody else is named on this case's documents or entries.</p>}
                {ruledOut.map((p) => (
                  <p key={p.personId} className="text-ink-2">
                    <span className="font-medium text-ink">{p.name ?? p.personId}</span> ({verdictLabel(p.verdict).toLowerCase()}):{" "}
                    {p.reasons[0] ?? "routine duties"}
                  </p>
                ))}
                {stillOpen.length > 0 && (
                  <p className="text-muted">
                    Still open, not accused here: {stillOpen.map((p) => p.name ?? p.personId).join(", ")}.
                  </p>
                )}
              </div>
            )}
          </section>

          {/* Memo and confirm */}
          <div className="space-y-3 md:col-span-5">
            <div className="flex items-center justify-between text-[var(--text-xs)]">
              <label htmlFor="accuse-reasoning" className="font-medium text-ink">
                Plain-text reasoning memo
              </label>
              <span
                className={`measured transition-colors ${
                  reasoningOk ? "font-medium text-ink" : "text-muted"
                }`}
              >
                {count} / {MAX_CHARS}
              </span>
            </div>
            <textarea
              id="accuse-reasoning"
              rows={7}
              value={draft}
              onChange={(e) => setReasoningDraft(person.id, e.target.value)}
              placeholder="Explain why this person is responsible, cite Entry numbers and received document IDs, and note why neighbouring colleagues are cleared (50 to 4,000 characters)..."
              className="console-input resize-y leading-relaxed"
            />
            {isLiveMode && person.hypothesisId != null && (
              <p className="text-[var(--text-xs)] text-muted">
                The engine sends case {person.hypothesisId}: its cited entries, held documents and the reasoning it writes
                from the evidence. This memo is your working copy.
              </p>
            )}
            <label className="flex cursor-pointer items-start gap-2.5 text-[var(--text-xs)] text-ink-2">
              <input
                type="checkbox"
                checked={consideredInnocent}
                onChange={(e) => setConsideredInnocent(e.target.checked)}
                className="mt-0.5 h-4 w-4 shrink-0"
              />
              <span>
                I read the checklist: the innocent explanations were tested and the people ruled out did their job.
              </span>
            </label>

            <button
              type="button"
              disabled={!ready || submitting}
              onClick={isLiveMode ? undefined : handleFile}
              onPointerDown={isLiveMode ? startHold : undefined}
              onPointerUp={isLiveMode ? cancelHold : undefined}
              onPointerLeave={isLiveMode ? cancelHold : undefined}
              onPointerCancel={isLiveMode ? cancelHold : undefined}
              className="btn w-full min-w-0 text-center leading-tight"
              style={{
                background: "var(--color-bad-fill)",
                borderColor: "var(--color-bad-fill)",
                color: "var(--color-bad-ink)",
              }}
            >
              {isLiveMode && (
                <svg
                  viewBox="0 0 20 20"
                  className="h-4 w-4 shrink-0 -rotate-90"
                  aria-hidden="true"
                >
                  <circle
                    cx="10"
                    cy="10"
                    r="8"
                    fill="none"
                    stroke="currentColor"
                    strokeOpacity="0.3"
                    strokeWidth="2"
                  />
                  <circle
                    cx="10"
                    cy="10"
                    r="8"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeDasharray={ringCircumference}
                    strokeDashoffset={ringOffset}
                  />
                </svg>
              )}
              <span className="min-w-0">
                {mode === "fixture"
                  ? "File accusation (Fixture)"
                  : holdProgress > 0
                    ? "Hold to confirm..."
                    : mode === "final-live"
                      ? "Hold to file (Final)"
                      : "Hold to file (Practice)"}
              </span>
            </button>

            <p className="text-center text-[var(--text-xs)] text-muted">
              {mode === "fixture"
                ? "Fixture: nothing is sent"
                : mode === "final-live"
                  ? "Final live: press and hold 0.8s; stands until withdrawn"
                  : "Practice live: press and hold 0.8s to submit"}
            </p>

            {isLiveMode && !engineGateOpen && (
              <p className="rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-3 py-2 text-[var(--text-xs)] text-ink-2">
                Engine gate closed{h ? `: ${SLOT_IDS.filter((s) => h.slots[s]).length}/5 slots` : `: proof ${person.proofSlotsFilled ?? 0}/5`}
                {h?.next_empty_slot ? `, next empty slot ${h.next_empty_slot} ${SLOT_META[h.next_empty_slot].short}` : person.nextEmptySlot ? `, next empty slot ${person.nextEmptySlot}` : ""}
                {h && h.vetoes > 0 ? ", vetoed" : ""}. Accusations are sent only for a case with all five slots filled and no veto.
              </p>
            )}

            {errorMsg && (
              <p role="alert" className="rounded-[var(--radius-chip)] border border-bad bg-bad-soft px-3 py-2 text-[var(--text-xs)] text-bad">
                {errorMsg}
              </p>
            )}

            {doneMsg && (
              <div className="ac-stamp flex items-center gap-2 rounded-[var(--radius-chip)] border border-ok/40 bg-ok-soft px-3 py-2 text-[var(--text-xs)] font-medium text-ok">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{doneMsg}</span>
              </div>
            )}
          </div>
        </div>
      </div>
      <SourceDocumentDialog target={doc} onClose={() => setDoc(null)} />
    </div>
  );
}
