import { Check, Hash, Lightbulb, Plus } from "lucide-react";
import { SLOT_IDS, SLOT_META, humanKind, useHypothesis, usePlan, type SlotId } from "@/api/engine";

function isSlot(s: unknown): s is SlotId {
  return typeof s === "string" && (SLOT_IDS as string[]).includes(s);
}

/**
 * The planner's single best next request (GET /api/plan): the entry, the proof slot it targets and its
 * one-sentence reason. It only proposes; the caller adds it to a batch and the auditor still presses
 * Request. Held or already-requested entries are never planned, so it always costs one unit.
 */
export function RecommendedRequest({
  selected = [],
  onSelect,
  variant = "card",
}: {
  selected?: string[];
  onSelect: (entryNumber: string) => void;
  variant?: "card" | "inline";
}) {
  const { data, isLoading, error } = usePlan(25);
  const top = data?.plan?.[0] ?? null;
  const { data: h } = useHypothesis(top?.hypothesis_id ?? null);

  if (isLoading) {
    return variant === "card" ? <div className="skeleton-block h-28 w-full" aria-busy="true" /> : null;
  }
  if (error || !top) {
    if (variant === "inline") return null;
    return (
      <section className="console-panel p-4 text-[var(--text-xs)] text-ink-2" aria-label="Recommended request">
        {error instanceof Error ? error.message : "The planner has nothing to propose: every case is either accusable or has no request that could move it."}
      </section>
    );
  }

  const slot = isSlot(top.slot) ? top.slot : null;
  const isSelected = selected.includes(top.entry_number);
  const filled = h ? SLOT_IDS.filter((s) => h.slots[s]).length : null;
  const who = h?.person?.name ?? top.person ?? "";
  const caseLabel = h ? `case ${h.id}: ${who}${h.party ? ` × ${h.party}` : ""}${filled != null ? `, ${filled}/5 slots` : ""}` : top.hypothesis_id != null ? `case ${top.hypothesis_id}` : "";

  if (variant === "inline") {
    return (
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-pill)] border border-rule bg-paper-3 px-3 py-2 text-[var(--text-xs)]">
        <p className="min-w-0 flex-1 text-ink-2">
          <Lightbulb className="mr-1 inline h-3.5 w-3.5 text-accent" aria-hidden="true" />
          <span className="font-medium text-ink">Planner recommends </span>
          <span className="measured text-ink">{top.entry_number}</span>
          {slot && (
            <>
              {" "}
              (fills <span className="measured">{slot}</span> {SLOT_META[slot].short}
              {caseLabel ? ` of ${caseLabel}` : ""})
            </>
          )}
          : {top.reason}
        </p>
        <button
          type="button"
          disabled={isSelected}
          onClick={() => onSelect(top.entry_number)}
          className="btn min-h-[2rem] shrink-0 px-2.5 text-[var(--text-xs)] whitespace-nowrap"
        >
          {isSelected ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <Plus className="h-3.5 w-3.5" aria-hidden="true" />}
          <span>{isSelected ? "In this batch" : "Add to batch"}</span>
        </button>
      </div>
    );
  }

  return (
    <section className="console-panel overflow-hidden" aria-labelledby="recommended-request-heading">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-5 py-3">
        <h2 id="recommended-request-heading" className="flex items-center gap-2 text-[var(--text-sm)] font-medium text-ink">
          <Lightbulb className="h-4 w-4 text-accent" aria-hidden="true" />
          <span>Recommended 1-unit request</span>
        </h2>
        <span className="text-[var(--text-xs)] text-muted">The planner's top proposal; nothing is sent from here</span>
      </div>
      <div className="space-y-3 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="citation-chip cursor-default">
                <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                <span>{top.entry_number}</span>
              </span>
              {top.entry_type && (
                <span className="rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2 py-0.5 text-[var(--text-xs)] text-ink-2">
                  {humanKind(top.entry_type)} entry
                </span>
              )}
              {slot && (
                <span className="rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-2 py-0.5 text-[var(--text-xs)] font-medium text-ink">
                  Targets <span className="measured">{slot}</span> {SLOT_META[slot].short}
                </span>
              )}
            </div>
            <p className="text-[var(--text-sm)] text-ink">{top.reason}</p>
            {caseLabel && <p className="text-[var(--text-xs)] text-muted">For {caseLabel}.</p>}
            {top.kinds_expected.length > 0 && (
              <p className="text-[var(--text-xs)] text-muted">Expected documents: {top.kinds_expected.map(humanKind).join(", ")}</p>
            )}
          </div>
          <div className="text-right">
            <p className="measured text-[var(--text-md)] font-medium text-ink">1 unit</p>
            <p className="text-[var(--text-xs)] text-muted">not held, not asked for before</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-rule pt-3">
          <p className="text-[var(--text-xs)] text-muted">
            Adds it to the batch below. You still press Request batch; the engine refuses requests unless started with --live.
          </p>
          <button
            type="button"
            disabled={isSelected}
            onClick={() => onSelect(top.entry_number)}
            className="btn btn-primary whitespace-nowrap"
          >
            {isSelected ? <Check className="h-4 w-4" aria-hidden="true" /> : <Plus className="h-4 w-4" aria-hidden="true" />}
            <span>{isSelected ? "Selected for the batch" : "Select for batch"}</span>
          </button>
        </div>
      </div>
    </section>
  );
}
