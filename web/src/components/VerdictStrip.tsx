import { useState } from "react";
import { Check, CircleDashed, FileText, Hash, Send, ShieldCheck } from "lucide-react";
import {
  SLOT_IDS,
  SLOT_META,
  humanKind,
  parseInnocenceNote,
  slotRows,
  useHypothesis,
  usePlan,
  type ApiEvidenceRow,
  type ApiHypothesisDetail,
  type ApiPlanRow,
  type SlotId,
} from "@/api/engine";
import { SourceDocumentDialog, type SourceDocumentTarget } from "@/components/SourceDocument";

export function proofHeadline(h: Pick<ApiHypothesisDetail, "slots" | "vetoes" | "status" | "next_empty_slot">): string {
  const filled = SLOT_IDS.filter((s) => h.slots[s]).length;
  if (h.status === "accusable") return "Accusable: all five proof slots filled, no veto";
  if (h.status === "accused") return "Accused: an accusation was filed for this case";
  if (h.vetoes > 0 || h.status === "vetoed") return `Vetoed: an innocent explanation applies (${filled}/5 slots)`;
  if (h.status === "dropped") return "Dropped by the auditor";
  return `Open: ${filled}/5 slots filled${h.next_empty_slot ? `, next ${h.next_empty_slot} ${SLOT_META[h.next_empty_slot].short}` : ""}`;
}

/** The planner's best request for one empty slot of one case, if it has one. */
export function planForSlot(plan: ApiPlanRow[] | undefined, hypothesisId: number, slot: SlotId): ApiPlanRow | null {
  return (plan ?? []).find((p) => p.hypothesis_id === hypothesisId && p.slot === slot) ?? null;
}

function EvidenceLine({
  row,
  compact,
  onOpen,
}: {
  row: ApiEvidenceRow;
  compact: boolean;
  onOpen: (t: SourceDocumentTarget) => void;
}) {
  return (
    <li className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[var(--text-xs)] font-medium text-ink">{humanKind(row.kind)}</span>
        <span className="flex flex-wrap items-center gap-1.5">
          {row.entry_number && (
            <span className="citation-chip cursor-default" title={`Ledger entry ${row.entry_number}`}>
              <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
              <span>{row.entry_number}</span>
            </span>
          )}
          {row.document_id && (
            <button
              type="button"
              className="citation-chip"
              onClick={() =>
                onOpen({
                  documentId: row.document_id as string,
                  highlight: { label: row.field_label, value: row.field_value },
                  entryNumber: row.entry_number,
                  context: `Evidence ${row.id}: ${humanKind(row.kind)}${row.fills_slot ? `, fills ${row.fills_slot} ${SLOT_META[row.fills_slot].short}` : ""}`,
                })
              }
              title="Open the document at the quoted field"
            >
              <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
              <span>{compact ? "Open document" : row.document_id}</span>
            </button>
          )}
        </span>
      </div>
      {row.field_label && (
        <p className="mt-1.5 text-[var(--text-xs)] text-ink-2">
          <span className="text-muted">{row.field_label}:</span>{" "}
          <span className="measured font-medium text-ink">{row.field_value || "(blank)"}</span>
        </p>
      )}
      {row.note && !compact && <p className="mt-1 text-[var(--text-xs)] text-muted">{row.note}</p>}
    </li>
  );
}

/**
 * Five proof-slot pills for one engine case (Actor, Benefit, Contradiction, Innocence tested, Citable).
 * Each opens what fills it: the evidence rows with their quoted document field, or, when empty, the
 * planner's request that would fill it. Never requests anything itself.
 */
export function VerdictStrip({
  hypothesisId,
  compact = false,
  initialSlot = null,
}: {
  hypothesisId: number;
  compact?: boolean;
  initialSlot?: SlotId | null;
}) {
  const { data: h, isLoading, error } = useHypothesis(hypothesisId);
  const { data: planData } = usePlan(50, Boolean(h && h.status !== "accusable"));
  const [active, setActive] = useState<SlotId | null>(initialSlot);
  const [doc, setDoc] = useState<SourceDocumentTarget | null>(null);

  if (isLoading) {
    return (
      <div className="flex flex-wrap gap-1.5" aria-busy="true">
        {SLOT_IDS.map((s) => (
          <div key={s} className="skeleton-block h-8 w-24" />
        ))}
      </div>
    );
  }
  if (error || !h) {
    return (
      <p role="alert" className="text-[var(--text-xs)] text-bad">
        {error instanceof Error ? error.message : `Case ${hypothesisId} could not be loaded.`}
      </p>
    );
  }

  const accusable = h.status === "accusable";
  const vetoRows = h.evidence.filter((e) => h.veto_evidence.includes(e.id));

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className={`flex items-center gap-1.5 text-[var(--text-xs)] font-medium ${accusable ? "text-ok" : "text-ink-2"}`}>
          {accusable ? (
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          ) : (
            <CircleDashed className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          )}
          <span>{proofHeadline(h)}</span>
        </p>
        {!compact && (
          <span className="measured text-[var(--text-xs)] text-muted">
            Case {h.id} · {h.act}
            {h.party ? ` × ${h.party}` : ""}
          </span>
        )}
      </div>

      <ul className="flex flex-wrap gap-1.5" aria-label="Proof slots">
        {SLOT_IDS.map((s) => {
          const filled = h.slots[s];
          const isActive = active === s;
          return (
            <li key={s}>
              <button
                type="button"
                aria-pressed={isActive}
                onClick={() => setActive(isActive ? null : s)}
                title={`${s} ${SLOT_META[s].label}: ${filled ? "filled" : "empty"}`}
                className={`inline-flex min-h-[2rem] items-center gap-1.5 rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] font-medium transition-colors duration-[var(--dur-micro)] ${
                  filled ? "border-ok bg-ok-soft text-ok" : "border-rule-2 bg-paper-3 text-muted hover:text-ink"
                } ${isActive ? "outline outline-2 outline-offset-1 outline-ink" : ""}`}
              >
                {filled ? (
                  <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                ) : (
                  <CircleDashed className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                )}
                <span className="measured">{s}</span>
                <span>{SLOT_META[s].short}</span>
              </button>
            </li>
          );
        })}
      </ul>

      {vetoRows.length > 0 && (
        <p className="flex items-start gap-1.5 text-[var(--text-xs)] text-ok">
          <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>
            Veto: {vetoRows.map((v) => `${humanKind(v.kind)}${v.note ? ` (${v.note})` : ""}`).join("; ")}
          </span>
        </p>
      )}

      {active && (
        <SlotDetail
          h={h}
          slot={active}
          compact={compact}
          plan={planForSlot(planData?.plan, h.id, active)}
          onOpen={setDoc}
        />
      )}

      <SourceDocumentDialog target={doc} onClose={() => setDoc(null)} />
    </div>
  );
}

export function SlotDetail({
  h,
  slot,
  compact,
  plan,
  onOpen,
}: {
  h: ApiHypothesisDetail;
  slot: SlotId;
  compact: boolean;
  plan: ApiPlanRow | null;
  onOpen: (t: SourceDocumentTarget) => void;
}) {
  const meta = SLOT_META[slot];
  const rows = slotRows(h, slot);
  const filled = h.slots[slot];

  return (
    <div className="console-well space-y-2 p-3">
      <div>
        <p className="text-[var(--text-xs)] font-medium text-ink">
          <span className="measured">{slot}</span> {meta.label}: {filled ? "filled" : "empty"}
        </p>
        {!compact && <p className="mt-0.5 text-[var(--text-xs)] text-muted">{meta.proves}</p>}
      </div>

      {filled && slot === "S4" ? (
        <InnocenceList rows={rows} compact={compact} />
      ) : filled ? (
        <ul className="space-y-1.5">
          {rows.slice(0, compact ? 2 : 6).map((row) => (
            <EvidenceLine key={row.id} row={row} compact={compact} onOpen={onOpen} />
          ))}
          {rows.length > (compact ? 2 : 6) && (
            <li className="text-[var(--text-xs)] text-muted">and {rows.length - (compact ? 2 : 6)} more rows</li>
          )}
        </ul>
      ) : (
        <div className="space-y-1.5 text-[var(--text-xs)]">
          {plan ? (
            <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-2 p-2.5">
              <p className="flex flex-wrap items-center gap-1.5 font-medium text-ink">
                <Send className="h-3.5 w-3.5 shrink-0 text-cool" aria-hidden="true" />
                <span>Request that would fill it:</span>
                <span className="citation-chip cursor-default">
                  <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span>{plan.entry_number}</span>
                </span>
                <span className="text-muted">1 unit</span>
              </p>
              <p className="mt-1 text-ink-2">{plan.reason}</p>
              {plan.kinds_expected.length > 0 && (
                <p className="mt-1 text-muted">Expected documents: {plan.kinds_expected.map(humanKind).join(", ")}</p>
              )}
              <p className="mt-1 text-muted">Nothing is requested from here; queue it on the Request planner.</p>
            </div>
          ) : (
            <p className="text-ink-2">{meta.fillHint}</p>
          )}
        </div>
      )}
    </div>
  );
}

export function InnocenceList({
  rows,
  compact = false,
  large = false,
}: {
  rows: ApiEvidenceRow[];
  compact?: boolean;
  large?: boolean;
}) {
  const row = rows[0];
  const parsed = parseInnocenceNote(row?.note);
  const size = large ? "text-[var(--text-md)]" : "text-[var(--text-xs)]";
  if (!row || parsed.checks.length === 0) {
    return <p className={`${size} text-ink-2`}>{row?.note ?? "Every innocence check ran and none applies."}</p>;
  }
  return (
    <div className={large ? "space-y-3" : "space-y-1.5"}>
      {parsed.tested.length > 0 && (
        <p className={`${large ? "text-[var(--text-sm)]" : "text-[var(--text-xs)]"} text-muted`}>
          Tested against evidence rows {parsed.tested.join(", ")}.
        </p>
      )}
      <ul className={large ? "space-y-2.5" : "space-y-1"}>
        {parsed.checks.map((c) => {
          const clear = c.result.toLowerCase() === "clear";
          return (
            <li key={c.test} className={`flex items-start gap-2 ${size}`}>
              <span
                className={`mt-0.5 inline-flex shrink-0 items-center gap-1 rounded-[var(--radius-chip)] border px-1.5 py-0.5 font-medium ${
                  clear ? "border-ok bg-ok-soft text-ok" : "border-rule-2 bg-paper-3 text-muted"
                }`}
              >
                {clear ? <Check className="h-3 w-3" aria-hidden="true" /> : null}
                {c.result || "?"}
              </span>
              <span className="text-ink-2">
                <span className="text-ink">{c.test.replace(/^./, (x) => x.toUpperCase())}</span>
                {!compact && c.detail ? <span className="text-muted">: {c.detail}</span> : null}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
