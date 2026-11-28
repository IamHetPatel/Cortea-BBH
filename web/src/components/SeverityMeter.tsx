import type { SeverityLevel } from "@/api/types";

const LEVELS: Record<SeverityLevel, { segments: number; label: string }> = {
  low: { segments: 1, label: "Low" },
  medium: { segments: 2, label: "Medium" },
  high: { segments: 3, label: "High" },
};

export function SeverityMeter({ level }: { level: SeverityLevel }) {
  const { segments, label } = LEVELS[level];
  return (
    <span
      className="inline-flex items-center gap-2 text-[var(--text-xs)] font-medium text-ink-2"
      aria-label={`Severity: ${label}`}
    >
      <span className="inline-flex items-center gap-1" aria-hidden="true">
        {[1, 2, 3].map((step) => (
          <span
            key={step}
            className={`h-2.5 w-1.5 rounded-[1px] ${
              step <= segments ? "bg-ink-2" : "bg-rule"
            }`}
          />
        ))}
      </span>
      <span>{label}</span>
    </span>
  );
}
