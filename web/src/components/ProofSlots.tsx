const SLOT_KEYS = ["S1", "S2", "S3", "S4", "S5"] as const;

export function ProofSlots({
  slots,
  vetoes,
}: {
  slots: { S1: boolean; S2: boolean; S3: boolean; S4: boolean; S5: boolean };
  vetoes: number;
}) {
  const filled = SLOT_KEYS.filter((k) => slots[k]).length;

  return (
    <div
      className="inline-flex items-center gap-2 whitespace-nowrap"
      title={`Proof slots filled: ${filled} of 5${vetoes > 0 ? ` (${vetoes} veto)` : ""}`}
    >
      <span className="inline-flex items-center gap-0.5 rounded-[3px] border border-rule-2 bg-paper px-1 py-0.5">
        {SLOT_KEYS.map((key) => {
          const on = slots[key];
          return (
            <span
              key={key}
              className={`h-2 w-2.5 rounded-[1px] ${
                vetoes > 0
                  ? "bg-rule"
                  : on
                    ? filled === 5
                      ? "bg-ok"
                      : "bg-ink"
                    : "bg-paper-3"
              }`}
            />
          );
        })}
      </span>
      <span className="measured text-[var(--text-xs)] text-ink-2">
        {vetoes > 0 ? "vetoed" : `${filled}/5`}
      </span>
      {filled === 5 && vetoes === 0 && (
        <span className="h-2 w-2 rounded-full bg-bad" aria-label="Ready to accuse" />
      )}
    </div>
  );
}
