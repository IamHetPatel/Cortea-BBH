import { useEffect, useRef, useState } from "react";
import { ArrowRight, Check, CheckCircle2, X } from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, Person } from "@/api/types";
import { useWorkspaceStore } from "@/store/workspaceStore";

const MIN_CHARS = 50;
const MAX_CHARS = 4000;
const HOLD_MS = 800;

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

  const [consideredInnocent, setConsideredInnocent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [doneMsg, setDoneMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [holdProgress, setHoldProgress] = useState(0);

  const holdRafRef = useRef<number | null>(null);
  const holdStartRef = useRef<number | null>(null);
  // The parent passes a new onClose on every render (live data refetches re-render it): keep the latest
  // in a ref so the reset below runs only when the dialog opens, not on every background refetch.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    setConsideredInnocent(false);
    setDoneMsg(null);
    setErrorMsg(null);
    setHoldProgress(0);
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onCloseRef.current();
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
  const hasEntry = citedEntries.length >= 1;
  const hasDoc = documents.length >= 1;
  const isLiveMode = mode !== "fixture";
  // Live engine: only a hypothesis with all five proof slots filled and no veto may be accused.
  const engineGateOpen = !isLiveMode || person.status === "ready";
  const ready = hasEntry && hasDoc && reasoningOk && consideredInnocent && engineGateOpen;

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
        transactionIds: citedEntries,
        documentIds: documents.map((d) => d.id),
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
        className="ac-modal overlay-surface w-full max-w-2xl overflow-hidden"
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
        <div className="grid grid-cols-1 gap-5 p-6 md:grid-cols-12">
          <div className="space-y-3 md:col-span-7">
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
              rows={6}
              value={draft}
              onChange={(e) => setReasoningDraft(person.id, e.target.value)}
              placeholder="Explain why this person is responsible, cite Entry numbers and received document IDs, and note why neighbouring colleagues are cleared (50 to 4,000 characters)..."
              className="console-input resize-y leading-relaxed"
            />
            <label className="flex cursor-pointer items-start gap-2.5 text-[var(--text-xs)] text-ink-2">
              <input
                type="checkbox"
                checked={consideredInnocent}
                onChange={(e) => setConsideredInnocent(e.target.checked)}
                className="mt-0.5 h-4 w-4 shrink-0"
              />
              <span>
                I considered innocent explanations and verified neighbouring colleagues are not blamed.
              </span>
            </label>
          </div>

          <div className="space-y-3 md:col-span-5">
            <div className="console-well p-3.5 space-y-2 text-[var(--text-xs)]">
              <p className="font-medium text-ink">Cited evidence</p>
              {isLiveMode && person.hypothesisId != null && (
                <p className="text-muted">
                  The engine sends hypothesis {person.hypothesisId}: its cited entries, held documents and the reasoning
                  it writes from the evidence (the memo here is your working copy).
                </p>
              )}
              <p className="text-ink-2">
                Entries: <span className="num font-medium text-ink">{citedEntries.length}</span>,{" "}
                Documents: <span className="num font-medium text-ink">{documents.length}</span>
              </p>
              {citedEntries.length > 0 && (
                <p className="measured text-ink-2">
                  {citedEntries.slice(0, 3).join(", ")}
                </p>
              )}
              {documents.length === 0 ? (
                <p className="text-muted">
                  At least 1 received document ID is required before filing.
                </p>
              ) : (
                <p className="measured text-cool">
                  {documents.map((d) => d.id).join(", ")}
                </p>
              )}
            </div>

            <button
              type="button"
              disabled={!ready || submitting}
              onClick={isLiveMode ? undefined : handleFile}
              onPointerDown={isLiveMode ? startHold : undefined}
              onPointerUp={isLiveMode ? cancelHold : undefined}
              onPointerLeave={isLiveMode ? cancelHold : undefined}
              onPointerCancel={isLiveMode ? cancelHold : undefined}
              className="btn w-full whitespace-nowrap"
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
              <span>
                {mode === "fixture"
                  ? "File accusation (Fixture)"
                  : holdProgress > 0
                    ? "Hold to confirm..."
                    : mode === "final-live"
                      ? "Hold to file final accusation"
                      : "Hold to file practice accusation"}
              </span>
            </button>

            <p className="text-center text-[var(--text-xs)] text-muted">
              {mode === "fixture"
                ? "Fixture: nothing is sent"
                : mode === "final-live"
                  ? "Final live: stands until withdrawn"
                  : "Practice live: press and hold 0.8s to submit"}
            </p>

            {isLiveMode && !engineGateOpen && (
              <p className="rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-3 py-2 text-[var(--text-xs)] text-ink-2">
                Engine gate closed: proof {person.proofSlotsFilled ?? 0}/5
                {person.nextEmptySlot ? `, next empty slot ${person.nextEmptySlot}` : ""}. Accusations are sent only for a
                case with all five slots filled and no veto.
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
    </div>
  );
}
