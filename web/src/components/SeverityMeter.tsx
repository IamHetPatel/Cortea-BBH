import type { SeverityLevel } from "@/api/types";

const LEVELS: Record<SeverityLevel, { segments: number; label: string }> = {
  low: { segments: 1, label: "low" },
  medium: { segments: 2, label: "med" },
  high: { segments: 3, label: "high" },
};

export function SeverityMeter({ level }: { level: SeverityLevel }) {
  const { segments, label } = LEVELS[level];
  return (
    <span
      className="inline-flex items-center gap-1.5 text-[var(--text-xs)] font-medium text-ink-2 whitespace-nowrap"
      aria-label={`Risk: ${label}`}
    >
      <span
        className="inline-flex items-center gap-0.5 rounded-[2px] border border-rule-2 px-1 py-0.5"
        aria-hidden="true"
      >
        {[1, 2, 3].map((step) => (
          <span
            key={step}
            className={`h-2 w-2.5 rounded-[1px] ${
              step <= segments
                ? level === "high"
                  ? "bg-ink"
                  : level === "medium"
                    ? "bg-accent"
                    : "bg-muted"
                : "bg-paper-3"
            }`}
          />
        ))}
      </span>
      <span>{label}</span>
      {level === "high" && (
        <span
          className="h-2 w-2 rounded-full bg-bad"
          aria-hidden="true"
        />
      )}
    </span>
  );
}
