import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, X } from "lucide-react";
import { engineApi } from "@/api/engine";
import { useUiStore } from "@/store/uiStore";

const MIN_CHARS = 50;
const MAX_CHARS = 4000;
const HOLD_MS = 800;

export function AccusationModal() {
  const queryClient = useQueryClient();
  const { accuseHypothesisId, closeAccusation } = useUiStore();

  const [reasoning, setReasoning] = useState("");
  const [checkedInnocent, setCheckedInnocent] = useState(false);
  const [holdProgress, setHoldProgress] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const rafRef = useRef<number | null>(null);
  const startRef = useRef<number | null>(null);

  const { data: hyp } = useQuery({
    queryKey: ["hypothesis-detail", accuseHypothesisId],
    queryFn: () => engineApi.getHypothesis(accuseHypothesisId!),
    enabled: accuseHypothesisId !== null,
  });

  useEffect(() => {
    if (accuseHypothesisId === null) return;
    setCheckedInnocent(false);
    setStatusMsg(null);
    setErrorMsg(null);
    setHoldProgress(0);
    setReasoning("");

    engineApi
      .getReasoning(accuseHypothesisId, true)
      .then((res) => setReasoning(res.reasoning))
      .catch(() => {});

    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") closeAccusation();
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, [accuseHypothesisId, closeAccusation]);

  if (accuseHypothesisId === null || !hyp) return null;

  const entryIds = Array.from(
    new Set(
      hyp.evidence
        .map((e) => e.entry_number)
        .filter((x): x is string => Boolean(x)),
    ),
  );
  const docIds = Array.from(
    new Set(
      hyp.evidence
        .map((e) => e.document_id)
        .filter((x): x is string => Boolean(x)),
    ),
  );

  const count = reasoning.trim().length;
  const reasoningOk = count >= MIN_CHARS && count <= MAX_CHARS;
  const isAccusable = hyp.status === "accusable";
  const canFile =
    Boolean(hyp.person?.name) &&
    entryIds.length >= 1 &&
    docIds.length >= 1 &&
    reasoningOk &&
    checkedInnocent;

  async function submit() {
    if (!hyp?.person?.name || !canFile || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      await engineApi.submitAccusation({
        name: hyp.person.name,
        employee_id: hyp.person.id,
        transaction_ids: entryIds,
        document_ids: docIds,
        reasoning: reasoning.trim(),
      });
      setStatusMsg("Accusation submitted to Cortea.");
      queryClient.invalidateQueries({ queryKey: ["engine-summary"] });
      queryClient.invalidateQueries({ queryKey: ["accusations"] });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Accusation failed.");
    } finally {
      setSubmitting(false);
      setHoldProgress(0);
    }
  }

  function startHold() {
    if (!canFile || submitting) return;
    startRef.current = performance.now();
    const tick = (now: number) => {
      if (startRef.current === null) return;
      const pct = Math.min(1, (now - startRef.current) / HOLD_MS);
      setHoldProgress(pct);
      if (pct >= 1) {
        startRef.current = null;
        rafRef.current = null;
        submit();
        return;
      }
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
  }

  function cancelHold() {
    if (rafRef.current) cancelAnimationFrame(rafRef.current);
    rafRef.current = null;
    startRef.current = null;
    setHoldProgress(0);
  }

  const circ = 2 * Math.PI * 8;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="accuse-title"
      className="ac-scrim fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
      style={{ background: "var(--color-scrim)" }}
      onClick={closeAccusation}
    >
      <div
        className="ac-modal overlay-surface w-full max-w-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-3 border-b border-rule px-6 py-4">
          <h2 id="accuse-title" className="editorial-dialog-title text-ink">
            Accusation: {hyp.person?.name ?? hyp.party ?? `Hypothesis #${hyp.id}`}
          </h2>
          <button
            type="button"
            onClick={closeAccusation}
            className="btn min-h-[2rem] px-2"
            aria-label="Close accusation dialog"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="grid grid-cols-1 gap-5 p-6 md:grid-cols-12">
          <div className="space-y-3 md:col-span-7">
            {!isAccusable && (
              <div className="flex items-start gap-2 rounded-[var(--radius-chip)] border border-accent bg-accent-soft p-3 text-[var(--text-xs)] text-ink">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
                <span>
                  This hypothesis is currently <strong>{hyp.status}</strong> (missing{" "}
                  <strong className="measured">{hyp.next_empty_slot ?? "documents"}</strong>). Request supporting documents before filing.
                </span>
              </div>
            )}

            <div className="flex items-center justify-between text-[var(--text-xs)]">
              <label htmlFor="accuse-memo" className="font-medium text-ink">
                Reasoning memo (pre-filled from engine)
              </label>
              <span className={`measured ${reasoningOk ? "font-medium text-ink" : "text-muted"}`}>
                {count} / {MAX_CHARS}
              </span>
            </div>

            <textarea
              id="accuse-memo"
              rows={7}
              value={reasoning}
              onChange={(e) => setReasoning(e.target.value)}
              placeholder="Explain why this person is responsible, citing Entry numbers and received document IDs (50 to 4,000 characters)..."
              className="console-input resize-y leading-relaxed"
            />

            <label className="flex cursor-pointer items-start gap-2.5 text-[var(--text-xs)] text-ink-2">
              <input
                type="checkbox"
                checked={checkedInnocent}
                onChange={(e) => setCheckedInnocent(e.target.checked)}
                className="mt-0.5 h-4 w-4 shrink-0"
              />
              <span>
                I verified supporting documents and checked that neighbouring colleagues are not falsely accused.
              </span>
            </label>
          </div>

          <div className="space-y-3 md:col-span-5">
            <div className="console-well p-3.5 space-y-2 text-[var(--text-xs)]">
              <p className="font-medium text-ink">Cited provenance</p>
              <p className="text-ink-2">
                Entries: <strong className="num text-ink">{entryIds.length}</strong>, Documents:{" "}
                <strong className="num text-ink">{docIds.length}</strong>
              </p>
              {entryIds.length > 0 && (
                <p className="measured text-ink-2">{entryIds.slice(0, 4).join(", ")}</p>
              )}
              {docIds.length === 0 ? (
                <p className="text-muted">At least 1 received document ID is required.</p>
              ) : (
                <p className="measured text-cool">{docIds.slice(0, 4).join(", ")}</p>
              )}
            </div>

            <button
              type="button"
              disabled={!canFile || submitting}
              onPointerDown={startHold}
              onPointerUp={cancelHold}
              onPointerLeave={cancelHold}
              onPointerCancel={cancelHold}
              className="btn w-full whitespace-nowrap"
              style={{
                background: "var(--color-bad-fill)",
                borderColor: "var(--color-bad-fill)",
                color: "var(--color-bad-ink)",
              }}
            >
              <svg viewBox="0 0 20 20" className="h-4 w-4 shrink-0 -rotate-90" aria-hidden="true">
                <circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" strokeOpacity="0.3" strokeWidth="2" />
                <circle
                  cx="10"
                  cy="10"
                  r="8"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeDasharray={circ}
                  strokeDashoffset={circ * (1 - holdProgress)}
                />
              </svg>
              <span>
                {holdProgress > 0 ? "Hold to confirm…" : "Hold to file accusation"}
              </span>
            </button>

            <p className="text-center text-[var(--text-xs)] text-muted">
              Press and hold 0.8s (requires engine server --live)
            </p>

            {errorMsg && (
              <p className="rounded-[var(--radius-chip)] bg-bad-soft p-2.5 text-[var(--text-xs)] text-bad">
                {errorMsg}
              </p>
            )}

            {statusMsg && (
              <div className="ac-stamp flex items-center gap-2 rounded-[var(--radius-chip)] bg-ok-soft p-2.5 text-[var(--text-xs)] font-medium text-ok">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{statusMsg}</span>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
