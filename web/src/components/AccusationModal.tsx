import { useEffect, useState } from "react";
import { ArrowRight, Check, CheckCircle2, X } from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, Person } from "@/api/types";
import { useWorkspaceStore } from "@/store/workspaceStore";

const MIN_CHARS = 50;
const MAX_CHARS = 4000;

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

  useEffect(() => {
    if (!open) return;
    setConsideredInnocent(false);
    setDoneMsg(null);
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || !person) return null;

  const draft = reasoningDrafts[person.id] ?? "";
  const count = draft.length;
  const reasoningOk = count >= MIN_CHARS && count <= MAX_CHARS;
  const hasEntry = citedEntries.length >= 1;
  const hasDoc = documents.length >= 1;
  const ready = hasEntry && hasDoc && reasoningOk && consideredInnocent;

  const currentStep = !hasEntry || !hasDoc ? 2 : !reasoningOk ? 3 : 4;

  async function handleFile() {
    if (!person || !ready) return;
    setSubmitting(true);
    try {
      const res = await adapter.submitAccusation(dataset, {
        name: person.staffMatched ? person.name : person.id,
        employeeId: person.employeeId || person.id,
        personId: person.id,
        transactionIds: citedEntries,
        documentIds: documents.map((d) => d.id),
        reasoning: draft,
      });
      recordSessionAccusation(res.accusation);
      setDoneMsg(
        res.dryRun
          ? "Fixture dry-run recorded locally. Nothing sent to Cortea."
          : mode === "final-live"
            ? "Final accusation submitted (stands until withdrawn)."
            : "Practice accusation submitted.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="accuse-modal-title"
      className="fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
      style={{ background: "var(--color-scrim)" }}
      onClick={onClose}
    >
      <div
        className="overlay-surface w-full max-w-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-3 border-b border-rule px-6 py-4">
          <h2 id="accuse-modal-title" className="text-[var(--text-lg)] text-ink">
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

        {/* 4-Step Progress Bar: 1 Person -> 2 Evidence -> 3 Reasoning -> 4 Confirm */}
        <div className="flex flex-wrap items-center gap-2 border-b border-rule bg-paper px-6 py-3 text-[var(--text-xs)]">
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
                  className={`inline-flex h-5 w-5 items-center justify-center rounded-full border text-[var(--text-xs)] font-medium ${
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

        {/* Body */}
        <div className="grid grid-cols-1 gap-5 p-6 md:grid-cols-12">
          <div className="space-y-3 md:col-span-7">
            <div className="flex items-center justify-between text-[var(--text-xs)]">
              <label htmlFor="accuse-reasoning" className="font-medium text-ink">
                Plain-text reasoning memo
              </label>
              <span className={`measured ${reasoningOk ? "text-ok" : "text-muted"}`}>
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
              <p className="text-ink-2">
                Entries: <span className="num font-medium text-ink">{citedEntries.length}</span>
                {" · "}Documents: <span className="num font-medium text-ink">{documents.length}</span>
              </p>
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
              onClick={handleFile}
              className={`btn w-full whitespace-nowrap ${
                mode === "final-live" ? "btn-destructive" : "btn-primary"
              }`}
            >
              {mode === "fixture"
                ? "File Accusation (Fixture dry-run)"
                : mode === "final-live"
                  ? "File Final Accusation"
                  : "File Practice Accusation"}
            </button>
            <p className="text-center text-[var(--text-xs)] text-muted">
              {ready
                ? mode === "fixture"
                  ? "Precision gate verified (nothing sent in Fixture)"
                  : "Precision gate verified"
                : "Complete all 4 gate conditions to enable"}
            </p>

            {doneMsg && (
              <p className="flex items-center gap-1.5 text-[var(--text-xs)] text-ok">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{doneMsg}</span>
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
