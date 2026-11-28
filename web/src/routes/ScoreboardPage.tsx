import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, ShieldAlert, Undo2 } from "lucide-react";
import { getAdapter } from "@/api/client";
import { FixtureTag } from "@/components/FixtureTag";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

export function ScoreboardPage() {
  const {
    mode,
    includeSampleFixture,
    sessionAccusations,
    withdrawSessionAccusation,
  } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [withdrawingId, setWithdrawingId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const { data } = useQuery({
    queryKey: ["command-center", mode, dataset, includeSampleFixture],
    queryFn: () => adapter.getCommandCenter(dataset, { includeSampleFixture }),
  });

  const standingList = Object.values(sessionAccusations).filter(
    (a) => a.status === "standing",
  );
  const standingCount = standingList.length;
  const wronglyAccused = standingList.filter(
    (a) => a.practiceResult && !a.practiceResult.correct,
  ).length;

  const meteredUnits = mode === "fixture" ? 0 : (data?.usage.meteredUnits ?? 0);
  const naiveBaseline = data?.usage.naiveBaselineUnits ?? 45165;
  const people = data?.people ?? [];

  async function handleWithdraw(personId: string, accusationId: string) {
    setWithdrawingId(accusationId);
    setFeedback(null);
    try {
      await adapter.withdrawAccusation(dataset, accusationId);
      withdrawSessionAccusation(personId);
      setFeedback(`Withdrew accusation ${accusationId}.`);
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Could not withdraw accusation.");
    } finally {
      setWithdrawingId(null);
    }
  }

  return (
    <div className="mx-auto max-w-5xl px-5 py-8 sm:px-10 space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-rule pb-5">
        <div className="min-w-0 space-y-1.5">
          <h1 className="editorial-headline text-ink">Accusations</h1>
          <p className="text-[var(--text-sm)] text-ink-2">
            Standing accusations, precision tracking, and metered unit efficiency versus the full-ledger baseline.
          </p>
        </div>
        {mode === "fixture" && includeSampleFixture && <FixtureTag />}
      </div>

      {feedback && (
        <div
          role="status"
          className="console-panel flex items-center justify-between gap-3 px-4 py-3 text-[var(--text-xs)] text-ink-2"
        >
          <span>{feedback}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="btn min-h-[2rem] px-2.5 text-xs"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Primary KPI strip */}
      <section className="console-seam-grid grid-cols-2 lg:grid-cols-4" aria-label="Accusation metrics">
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Standing accusations
          </p>
          <p className="stat-figure mt-1.5 text-ink">{standingCount}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            {mode === "fixture" ? "Local dry-run count" : "Submitted to dataset"}
          </p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Wrongly accused
          </p>
          <p className="stat-figure mt-1.5 text-ok">{wronglyAccused}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            Precision-first gate active
          </p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Metered units spent
          </p>
          <p className="stat-figure mt-1.5 text-ink">{meteredUnits.toLocaleString()}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            {mode === "fixture" ? "0 in Fixture mode" : "From engine summary"}
          </p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Naive baseline
          </p>
          <p className="stat-figure mt-1.5 text-ink-2">{naiveBaseline.toLocaleString()}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            entry count × 1 unit
          </p>
        </div>
      </section>

      {/* Hypothesis funnel */}
      <section className="console-panel p-5" aria-label="Hypothesis funnel">
        <h2>Case status breakdown</h2>
        <p className="mt-1 text-[var(--text-xs)] text-muted">
          Counts reflect current workspace state (cleared colleagues are preserved as a first-class outcome).
        </p>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {(["unproven", "ready", "accused", "cleared"] as const).map((status) => {
            const count =
              status === "accused"
                ? standingCount + people.filter((p) => p.status === "accused").length
                : people.filter((p) => p.status === status).length;
            return (
              <div
                key={status}
                className="console-well flex items-center justify-between px-3.5 py-2.5"
              >
                <StatusBadge status={status} />
                <span className="num text-[var(--text-lg)] font-medium text-ink">
                  {count}
                </span>
              </div>
            );
          })}
        </div>
      </section>

      {/* Standing Accusations list */}
      <section className="console-panel overflow-hidden" aria-label="Standing accusations">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule px-5 py-4">
          <div>
            <h2>Standing accusations</h2>
            <p className="mt-0.5 text-[var(--text-xs)] text-muted">
              Every filing requires cited Entry numbers, received Document IDs, and 50 to 4,000 characters of reasoning.
            </p>
          </div>
          <Link to="/" className="btn min-h-[2rem] px-3 text-xs no-underline whitespace-nowrap">
            <span>Review leads</span>
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>

        {standingList.length === 0 ? (
          <div className="p-10 text-center space-y-2.5">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              No accusations filed yet
            </p>
            <p className="mx-auto max-w-[46ch] text-[var(--text-xs)] text-muted">
              Open a lead on Case Home, verify supporting documents in the Evidence overlay, and use Prepare accusation when all proof slots are met.
            </p>
          </div>
        ) : (
          <div className="divide-y divide-rule">
            {standingList.map((acc) => (
              <div key={acc.id} className="p-5 space-y-2.5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[var(--text-sm)] font-medium text-ink">
                        {acc.personName}
                      </span>
                      <span className="measured text-[var(--text-xs)] text-muted">
                        {acc.personId}
                      </span>
                      {acc.isFixture && <FixtureTag />}
                      {acc.practiceResult && (
                        <span
                          className={`inline-flex items-center gap-1 rounded-[var(--radius-chip)] px-2 py-0.5 text-[var(--text-xs)] font-medium ${
                            acc.practiceResult.correct
                              ? "bg-ok-soft text-ok"
                              : "bg-bad-soft text-bad"
                          }`}
                        >
                          {acc.practiceResult.correct ? (
                            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          ) : (
                            <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          <span>
                            {acc.practiceResult.correct ? "Confirmed" : "Incorrect"} (
                            {acc.practiceResult.entriesMatched}/{acc.practiceResult.entriesCited})
                          </span>
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-[var(--text-xs)] text-ink-2 leading-relaxed">
                      {acc.reasoning}
                    </p>
                  </div>

                  {(mode === "final-live" || mode === "fixture") && (
                    <button
                      type="button"
                      disabled={withdrawingId === acc.id}
                      onClick={() => handleWithdraw(acc.personId, acc.id)}
                      className="btn min-h-[2rem] px-3 text-xs whitespace-nowrap"
                    >
                      <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Withdraw</span>
                    </button>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-4 text-[var(--text-xs)] text-muted">
                  <span>
                    Entries:{" "}
                    <span className="measured text-ink-2">
                      {acc.entryNumbers.join(", ")}
                    </span>
                  </span>
                  <span>
                    Documents:{" "}
                    <span className="measured text-cool">
                      {acc.documentIds.join(", ")}
                    </span>
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
