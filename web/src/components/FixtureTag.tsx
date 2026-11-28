import { FlaskConical } from "lucide-react";

export function FixtureTag() {
  return (
    <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-2 py-1 text-[var(--text-xs)] font-medium text-muted whitespace-nowrap">
      <FlaskConical className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>Sample fixture</span>
    </span>
  );
}
