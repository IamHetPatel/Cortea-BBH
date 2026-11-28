import { CircleDashed, FileCheck2, Gavel, ShieldCheck } from "lucide-react";
import type { PersonStatus } from "@/api/types";

const STATUS_META: Record<
  PersonStatus,
  {
    label: string;
    icon: typeof CircleDashed;
    className: string;
  }
> = {
  unproven: {
    label: "Unproven",
    icon: CircleDashed,
    className: "bg-paper-3 border-rule-2 text-ink-2",
  },
  ready: {
    label: "Ready to accuse",
    icon: FileCheck2,
    className: "bg-accent-soft border-accent text-accent",
  },
  accused: {
    label: "Accused",
    icon: Gavel,
    className: "bg-cool-soft border-cool text-cool",
  },
  cleared: {
    label: "Cleared",
    icon: ShieldCheck,
    className: "bg-ok-soft border-ok text-ok",
  },
};

export function StatusBadge({ status }: { status: PersonStatus }) {
  const { label, icon: Icon, className } = STATUS_META[status];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-[var(--radius-chip)] border px-2 py-1 text-[var(--text-xs)] font-medium leading-tight whitespace-nowrap ${className}`}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
