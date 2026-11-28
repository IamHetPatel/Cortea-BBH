import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Check,
  CheckCircle2,
  ChevronRight,
  FileText,
  Gavel,
  Hash,
  Printer,
  ShieldCheck,
  User,
  X,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import { FixtureTag } from "@/components/FixtureTag";
import { SeverityMeter } from "@/components/SeverityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

const MIN_REASONING = 50;
const MAX_REASONING = 4000;

export function CaseDossierDrawer({
  personId,
  onClose,
  onInspectEntry,
}: {
  personId: string | null;
  onClose: () => void;
  onInspectEntry?: (entryNumber: string) => void;
}) {
  const {
    mode,
    includeSampleFixture,
    reasoningDrafts,
    setReasoningDraft,
    sessionAccusations,
    recordSessionAccusation,
    withdrawSessionAccusation,
  } = useWorkspaceStore();

  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [tab, setTab] = useState<"evidence" | "neighbours" | "signoff">("evidence");
  const [consideredInnocent, setConsideredInnocent] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  useEffect(() => {
    setTab("evidence");
    setConsideredInnocent(false);
    setFeedback(null);
  }, [personId]);

  useEffect(() => {
    if (!personId) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [personId, onClose]);

  const { data, isLoading } = useQuery({
    queryKey: ["person-dossier", mode, dataset, personId, includeSampleFixture],
    queryFn: () =>
      adapter.getPersonDossier(dataset, personId!, { includeSampleFixture }),
    enabled: Boolean(personId),
  });

  if (!personId) return null;

  const person = data?.person;
  const signals = data?.signals ?? [];
  const documents = data?.documents ?? [];
  const whyNotThem = data?.whyNotThem ?? [];

  const standing =
    person && sessionAccusations[person.id]?.status === "standing"
      ? sessionAccusations[person.id]
      : data?.standingAccusation ?? null;

  const effectiveStatus =
    standing?.status === "standing" ? "accused" : (person?.status ?? "unproven");

  const draft = person ? (reasoningDrafts[person.id] ?? "") : "";
  const charCount = draft.length;
  const reasoningValid = charCount >= MIN_REASONING && charCount <= MAX_REASONING;
  const citedEntries = person
    ? person.citedEntries.length > 0
      ? person.citedEntries
      : (person.sampleEntries ?? []).slice(0, 4)
    : [];
  const citedDocs = documents.map((d) => d.id);

  const canConfirm =
    Boolean(person) &&
    citedEntries.length >= 1 &&
    citedDocs.length >= 1 &&
    reasoningValid &&
    consideredInnocent;

  async function handleConfirm() {
    if (!person || !canConfirm) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      const res = await adapter.submitAccusation(dataset, {
        name: person.staffMatched ? person.name : person.id,
        employeeId: person.employeeId || person.id,
        personId: person.id,
        transactionIds: citedEntries,
        documentIds: citedDocs,
        reasoning: draft,
      });
      recordSessionAccusation(res.accusation);
      setFeedback(
        res.dryRun
          ? "Fixture dry-run recorded locally. Nothing sent to Cortea."
          : mode === "final-live"
            ? "Final accusation submitted (stands until withdrawn)."
            : "Practice accusation submitted.",
      );
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Submission failed.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleWithdraw() {
    if (!person || !standing) return;
    setSubmitting(true);
    try {
      await adapter.withdrawAccusation(dataset, standing.id);
      withdrawSessionAccusation(person.id);
      setFeedback("Accusation withdrawn.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-[var(--z-modal)] flex justify-end"
      style={{ background: "var(--color-scrim)" }}
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Case Dossier drawer"
    >
      <div
        className="overlay-surface flex h-full w-full max-w-[36rem] flex-col rounded-none sm:rounded-l-[var(--radius-card)]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top bar */}
        <div className="flex items-start justify-between gap-3 border-b border-rule px-6 py-5">
          {isLoading || !person ? (
            <div className="flex-1 space-y-2">
              <div className="skeleton-block h-6 w-48" />
              <div className="skeleton-block h-4 w-36" />
            </div>
          ) : (
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-[var(--text-lg)] text-ink">
                  {person.staffMatched ? person.name : "ID only"}
                </h2>
                <StatusBadge status={effectiveStatus} />
                {person.isFixture && <FixtureTag />}
              </div>
              <p className="mt-1 text-[var(--text-xs)] text-muted">
                <span className="measured text-ink-2">{person.id}</span>
                {person.employeeId ? ` / ${person.employeeId}` : ""}
                {`, ${person.role}, ${person.department}`}
              </p>
            </div>
          )}

          <div className="flex items-center gap-1.5">
            {person && (
              <Link
                to={`/people/${encodeURIComponent(person.id)}`}
                onClick={onClose}
                className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] no-underline"
                title="Open full printable case file"
              >
                <Printer className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            )}
            <button
              type="button"
              onClick={onClose}
              className="btn min-h-[2rem] px-2"
              aria-label="Close dossier"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Quiet 3-tab strip */}
        <div className="flex items-center gap-6 border-b border-rule px-6">
          {(
            [
              { id: "evidence", label: "Evidence chain" },
              { id: "neighbours", label: `Why not them? (${whyNotThem.length})` },
              { id: "signoff", label: "Sign-off" },
            ] as const
          ).map((item) => {
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`relative min-h-[2.75rem] py-3 text-[var(--text-sm)] font-medium transition-colors duration-[var(--dur-micro)] ${
                  active ? "text-ink" : "text-muted hover:text-ink-2"
                }`}
              >
                {item.label}
                {active && (
                  <span className="absolute inset-x-0 bottom-0 h-0.5 bg-accent" />
                )}
              </button>
            );
          })}
        </div>

        {/* Scrollable body */}
        <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
          {isLoading || !person ? (
            <div className="space-y-3">
              <div className="skeleton-block h-16 w-full" />
              <div className="skeleton-block h-24 w-full" />
            </div>
          ) : (
            <>
              {/* Compact real figures strip */}
              <div className="flex flex-wrap items-center gap-6 border-b border-rule pb-4 text-[var(--text-xs)]">
                <div>
                  <span className="text-muted">Prepared</span>
                  <p className="num mt-0.5 text-[var(--text-md)] font-medium text-ink">
                    {(person.entriesPrepared ?? 0).toLocaleString()}
                  </p>
                </div>
                <div>
                  <span className="text-muted">Approved</span>
                  <p className="num mt-0.5 text-[var(--text-md)] font-medium text-ink">
                    {(person.entriesApproved ?? 0).toLocaleString()}
                  </p>
                </div>
                {person.severity && (
                  <div>
                    <span className="text-muted">Severity</span>
                    <div className="mt-1">
                      <SeverityMeter level={person.severity} />
                    </div>
                  </div>
                )}
              </div>

              {tab === "evidence" && (
                <div className="audit-spine space-y-4">
                  {/* Person summary */}
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 text-[var(--text-xs)] font-medium text-accent">
                      <User className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Subject</span>
                    </div>
                    <p className="text-[var(--text-sm)] text-ink-2">
                      {person.summary ??
                        `${person.staffMatched ? person.name : "Unmatched ledger ID"} appears on ${((person.entriesPrepared ?? 0) + (person.entriesApproved ?? 0)).toLocaleString()} practice ledger entries.`}
                    </p>
                  </div>

                  {/* Signals */}
                  <div className="space-y-2">
                    <p className="text-[var(--text-xs)] font-medium text-muted">
                      Engine signals
                    </p>
                    {signals.length === 0 ? (
                      <p className="text-[var(--text-sm)] text-muted">
                        No fraud hypotheses scored yet (awaiting Python engine).
                      </p>
                    ) : (
                      signals.map((sig) => (
                        <div key={sig.id} className="console-well p-3 space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[var(--text-sm)] font-medium text-ink">
                              {sig.label}
                            </span>
                            <span className="measured text-[var(--text-xs)] text-ink-2">
                              LR {sig.weight}x
                            </span>
                          </div>
                          <p className="text-[var(--text-xs)] text-ink-2">
                            {sig.explanation}
                          </p>
                        </div>
                      ))
                    )}
                  </div>

                  {/* Ledger entries */}
                  <div className="space-y-2">
                    <p className="text-[var(--text-xs)] font-medium text-muted">
                      Cited ledger entries
                    </p>
                    {citedEntries.length === 0 ? (
                      <p className="text-[var(--text-sm)] text-muted">
                        No direct ledger entries.
                      </p>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        {citedEntries.map((entryId) =>
                          onInspectEntry ? (
                            <button
                              key={entryId}
                              type="button"
                              onClick={() => onInspectEntry(entryId)}
                              className="citation-chip"
                            >
                              <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                              <span>{entryId}</span>
                            </button>
                          ) : (
                            <Link
                              key={entryId}
                              to={`/evidence?entry=${encodeURIComponent(entryId)}`}
                              onClick={onClose}
                              className="citation-chip no-underline"
                            >
                              <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                              <span>{entryId}</span>
                            </Link>
                          ),
                        )}
                      </div>
                    )}
                  </div>

                  {/* Documents */}
                  <div className="space-y-2">
                    <p className="text-[var(--text-xs)] font-medium text-muted">
                      Received source documents
                    </p>
                    {documents.length === 0 ? (
                      <p className="text-[var(--text-sm)] text-muted">
                        None held yet. Queue an entry in Requests to fetch supporting paperwork.
                      </p>
                    ) : (
                      documents.map((doc) => {
                        const contradiction = doc.facts.some(
                          (f) => f.relation === "contradiction",
                        );
                        return (
                          <div
                            key={doc.id}
                            className={`rounded-[var(--radius-pill)] border p-3 ${
                              contradiction
                                ? "border-bad bg-bad-soft"
                                : "border-rule bg-paper-3"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="measured text-[var(--text-xs)] font-medium text-ink">
                                {doc.id} ({doc.kind.toUpperCase()})
                              </span>
                              <span
                                className={`text-[var(--text-xs)] font-medium ${
                                  contradiction ? "text-bad" : "text-cool"
                                }`}
                              >
                                {contradiction ? "Contradiction" : "Held"}
                              </span>
                            </div>
                            <p className="measured mt-1 truncate text-[var(--text-xs)] text-muted">
                              sha256:{doc.sha256}
                            </p>
                            <Link
                              to={`/evidence?entry=${encodeURIComponent(doc.entryNumber)}`}
                              onClick={onClose}
                              className="mt-2 inline-flex items-center gap-1 text-[var(--text-xs)] font-medium text-ink hover:text-accent"
                            >
                              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Inspect document</span>
                              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                            </Link>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              )}

              {tab === "neighbours" && (
                <div className="space-y-3">
                  <p className="text-[var(--text-xs)] text-muted">
                    Colleagues who prepared or approved the same ledger entries. Reviewing their role prevents blaming innocent staff.
                  </p>
                  {whyNotThem.length === 0 ? (
                    <p className="text-[var(--text-sm)] text-muted">
                      No co-appearing colleagues on this person’s entries.
                    </p>
                  ) : (
                    <ul className="divide-y divide-rule">
                      {whyNotThem.map((co) => (
                        <li key={co.personId} className="py-3 space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[var(--text-sm)] font-medium text-ink">
                              {co.name}
                            </span>
                            <span className="inline-flex items-center gap-1 text-[var(--text-xs)] text-ok">
                              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                              <span className="num">{co.sharedEntries} shared</span>
                            </span>
                          </div>
                          <p className="text-[var(--text-xs)] text-muted">
                            <span className="measured text-ink-2">{co.personId}</span>, {co.role}
                          </p>
                          {co.reasonNotBlamed && (
                            <p className="text-[var(--text-xs)] text-ink-2">
                              {co.reasonNotBlamed}
                            </p>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {tab === "signoff" && (
                <div className="space-y-4">
                  {standing?.status === "standing" && (
                    <div className="rounded-[var(--radius-pill)] border border-cool bg-cool-soft p-3.5 flex items-center justify-between gap-2">
                      <span className="text-[var(--text-xs)] font-medium text-cool">
                        {standing.isFixture
                          ? "Fixture dry-run recorded locally"
                          : "Standing accusation active"}
                      </span>
                      <button
                        type="button"
                        onClick={handleWithdraw}
                        disabled={submitting}
                        className="btn btn-destructive min-h-[2rem] px-2.5 text-[var(--text-xs)]"
                      >
                        Withdraw
                      </button>
                    </div>
                  )}

                  <div>
                    <div className="flex items-center justify-between text-[var(--text-xs)]">
                      <label htmlFor="drawer-reasoning" className="font-medium text-ink">
                        Audit reasoning memo
                      </label>
                      <span
                        className={`measured ${
                          reasoningValid ? "text-ok" : "text-muted"
                        }`}
                      >
                        {charCount} / {MAX_REASONING}
                      </span>
                    </div>
                    <textarea
                      id="drawer-reasoning"
                      rows={5}
                      value={draft}
                      onChange={(e) => setReasoningDraft(person.id, e.target.value)}
                      placeholder="Cite the Entry numbers, received document IDs, and why neighbouring colleagues are not blamed (50 to 4,000 characters)..."
                      className="console-input mt-2 resize-y leading-relaxed"
                    />
                  </div>

                  <ul className="space-y-2 text-[var(--text-xs)]">
                    {[
                      { ok: true, label: `Person identified (${person.id})` },
                      { ok: citedEntries.length >= 1, label: "At least 1 ledger Entry number cited" },
                      { ok: citedDocs.length >= 1, label: "At least 1 received document ID cited" },
                      { ok: reasoningValid, label: "Reasoning between 50 and 4,000 characters" },
                    ].map((row) => (
                      <li key={row.label} className="flex items-center gap-2">
                        <span
                          className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-[var(--radius-chip)] border ${
                            row.ok
                              ? "border-ok bg-ok-soft text-ok"
                              : "border-rule-2 text-muted"
                          }`}
                        >
                          {row.ok && <Check className="h-3 w-3" />}
                        </span>
                        <span className={row.ok ? "text-ink" : "text-muted"}>
                          {row.label}
                        </span>
                      </li>
                    ))}
                  </ul>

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

                  <button
                    type="button"
                    disabled={!canConfirm || submitting}
                    onClick={handleConfirm}
                    className={`btn w-full ${
                      mode === "final-live" ? "btn-destructive" : "btn-primary"
                    }`}
                  >
                    <Gavel className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>
                      {mode === "fixture"
                        ? "Confirm dry-run (Fixture, nothing sent)"
                        : mode === "final-live"
                          ? "Submit Final accusation (stands until withdrawn)"
                          : "Submit Practice accusation"}
                    </span>
                  </button>

                  {feedback && (
                    <p className="flex items-center gap-2 text-[var(--text-xs)] text-ok">
                      <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span>{feedback}</span>
                    </p>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
