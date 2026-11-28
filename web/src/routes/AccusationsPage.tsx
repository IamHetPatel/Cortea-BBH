import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Undo2 } from "lucide-react";
import { engineApi } from "@/api/engine";
import { ProofSlots } from "@/components/ProofSlots";
import { useUiStore } from "@/store/uiStore";

export function AccusationsPage() {
  const queryClient = useQueryClient();
  const { openAccusation } = useUiStore();
  const [feedback, setFeedback] = useState<string | null>(null);

  const { data: summary } = useQuery({
    queryKey: ["engine-summary"],
    queryFn: engineApi.getSummary,
  });

  const { data: accusable } = useQuery({
    queryKey: ["engine-hypotheses", "accusable"],
    queryFn: () => engineApi.getHypotheses({ status: "accusable", limit: 50 }),
  });

  const { data: standing } = useQuery({
    queryKey: ["accusations"],
    queryFn: engineApi.getAccusations,
  });

  const byStatus = summary?.hypotheses.by_status ?? {};
  const accusableList = accusable?.hypotheses ?? [];
  const standingList = standing?.accusations ?? [];

  async function handleWithdraw(id: string) {
    setFeedback(null);
    try {
      await engineApi.withdrawAccusation(id);
      setFeedback(`Withdrew accusation ${id}.`);
      queryClient.invalidateQueries({ queryKey: ["accusations"] });
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Could not withdraw.");
    }
  }

  return (
    <div className="mx-auto max-w-5xl px-5 py-8 sm:px-10 space-y-8 pb-24">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-rule pb-5">
        <div className="space-y-1">
          <h1 className="editorial-headline text-ink">Accusations</h1>
          <p className="text-[var(--text-sm)] text-ink-2">
            Cases that meet all 5 proof slots (S1 to S5) with zero vetoes, plus standing filings.
          </p>
        </div>
        <Link to="/" className="btn min-h-[2rem] px-3 text-xs no-underline whitespace-nowrap">
          <span>Back to Leads</span>
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
      </div>

      {feedback && (
        <div role="status" className="console-panel px-4 py-3 text-[var(--text-xs)] text-ink-2">
          {feedback}
        </div>
      )}

      {/* KPI strip */}
      <section className="console-seam-grid grid-cols-2 lg:grid-cols-4" aria-label="Engine metrics">
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">Accusable now</p>
          <p className="stat-figure mt-1.5 text-ok">{byStatus.accusable ?? 0}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">All 5 proof slots filled</p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">Open leads</p>
          <p className="stat-figure mt-1.5 text-ink">{byStatus.open ?? 0}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">Awaiting documents</p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">Units spent</p>
          <p className="stat-figure mt-1.5 text-ink">
            {(summary?.units_spent ?? 0).toLocaleString()}
          </p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            {summary?.documents_held ?? 0} documents held
          </p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">Naive baseline</p>
          <p className="stat-figure mt-1.5 text-ink-2">
            {(summary?.entries ?? 45165).toLocaleString()}
          </p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">1 unit per entry</p>
        </div>
      </section>

      {/* Ready to accuse */}
      <section className="console-panel overflow-hidden" aria-label="Accusable cases">
        <div className="border-b border-rule px-5 py-4">
          <h2>Ready to accuse ({accusableList.length})</h2>
        </div>
        {accusableList.length === 0 ? (
          <div className="p-8 text-center text-[var(--text-xs)] text-muted">
            No hypotheses are accusable yet. Request supporting PBC documents in Verify to fill remaining proof slots.
          </div>
        ) : (
          <div className="divide-y divide-rule">
            {accusableList.map((hyp) => (
              <div
                key={hyp.id}
                className="flex flex-wrap items-center justify-between gap-4 px-5 py-4"
              >
                <div>
                  <p className="text-[var(--text-sm)] font-medium text-ink">
                    {hyp.person?.name ?? hyp.party}
                  </p>
                  <p className="measured text-[var(--text-xs)] text-muted">
                    {hyp.person?.id ?? `H-${hyp.id}`} / {hyp.act}
                    {hyp.party ? ` / ${hyp.party}` : ""}
                  </p>
                </div>
                <div className="flex items-center gap-4">
                  <ProofSlots slots={hyp.slots} vetoes={hyp.vetoes} />
                  <button
                    type="button"
                    onClick={() => openAccusation(hyp.id)}
                    className="btn btn-primary text-xs whitespace-nowrap"
                  >
                    <span>Review & File</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Standing accusations */}
      <section className="console-panel overflow-hidden" aria-label="Standing accusations">
        <div className="border-b border-rule px-5 py-4">
          <h2>Standing accusations ({standingList.length})</h2>
        </div>
        {standingList.length === 0 ? (
          <div className="p-8 text-center text-[var(--text-xs)] text-muted">
            {standing?.live
              ? "No standing accusations filed on this dataset yet."
              : "Engine API is running in read-only mode. Start with --live to view or submit live accusations."}
          </div>
        ) : (
          <div className="divide-y divide-rule">
            {standingList.map((item, idx) => {
              const id = String(item.accusation_id ?? item.id ?? idx);
              return (
                <div key={id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                  <div>
                    <p className="text-[var(--text-sm)] font-medium text-ink">
                      {String(item.name ?? "Accusation")}
                    </p>
                    <p className="measured text-[var(--text-xs)] text-muted">
                      {String(item.employee_id ?? id)}
                    </p>
                  </div>
                  {summary?.dataset === "final" && (
                    <button
                      type="button"
                      onClick={() => handleWithdraw(id)}
                      className="btn min-h-[2rem] px-3 text-xs whitespace-nowrap"
                    >
                      <Undo2 className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Withdraw</span>
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
