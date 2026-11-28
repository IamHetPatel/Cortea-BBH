import { Link } from "react-router-dom";
import { CircleDashed, ShieldCheck, Users } from "lucide-react";
import type { CoActorSummary } from "@/api/types";
import {
  groupRoleRecords,
  isClearedVerdict,
  useHypothesis,
  verdictLabel,
  type PersonOnCase,
} from "@/api/engine";

export function VerdictBadge({ verdict }: { verdict: string | null | undefined }) {
  const cleared = isClearedVerdict(verdict);
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-[var(--radius-chip)] border px-2 py-0.5 text-[var(--text-xs)] font-medium ${
        cleared ? "border-ok bg-ok-soft text-ok" : "border-rule-2 bg-paper-3 text-ink-2"
      }`}
    >
      {cleared ? (
        <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      ) : (
        <CircleDashed className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      )}
      <span>{verdictLabel(verdict)}</span>
    </span>
  );
}

export function PersonOnCaseCard({ p, large = false }: { p: PersonOnCase; large?: boolean }) {
  return (
    <li className="console-well space-y-1.5 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link
          to={`/people/${encodeURIComponent(p.personId)}`}
          className={`${large ? "text-[var(--text-md)]" : "text-[var(--text-sm)]"} font-medium text-ink no-underline hover:text-accent`}
        >
          {p.name ?? p.personId}
        </Link>
        <VerdictBadge verdict={p.verdict} />
      </div>
      <p className="text-[var(--text-xs)] text-muted">
        <span className="measured text-ink-2">{p.personId}</span>
        {p.title ? `, ${p.title}` : ""}
        {p.roles.length > 0 ? ` · on this case as ${p.roles.join(", ")}` : ""}
      </p>
      <ul className="space-y-0.5">
        {p.reasons.slice(0, large ? 4 : 3).map((r) => (
          <li key={r} className={`${large ? "text-[var(--text-sm)]" : "text-[var(--text-xs)]"} text-ink-2`}>
            {r}
          </li>
        ))}
      </ul>
    </li>
  );
}

/**
 * "Why not them?": every other person on one case with the engine's role-record verdict and reason.
 * Ledger neighbours who are not on the case are listed below as context, never as cleared.
 */
export function PeopleOnCase({
  hypothesisId,
  suspectId,
  neighbours = [],
}: {
  hypothesisId: number;
  suspectId?: string | null;
  neighbours?: CoActorSummary[];
}) {
  const { data: h, isLoading, error } = useHypothesis(hypothesisId);

  if (isLoading) {
    return <div className="skeleton-block h-24 w-full" aria-busy="true" />;
  }
  if (error || !h) {
    return (
      <p role="alert" className="text-[var(--text-xs)] text-bad">
        {error instanceof Error ? error.message : "Could not load the people on this case."}
      </p>
    );
  }

  const people = groupRoleRecords(h.role_records, suspectId ?? h.person?.id);
  const onCase = new Set(people.map((p) => p.personId));
  const others = neighbours.filter((n) => !onCase.has(n.personId) && n.personId !== (suspectId ?? h.person?.id));
  const cleared = people.filter((p) => isClearedVerdict(p.verdict)).length;

  return (
    <div className="space-y-3">
      <p className="text-[var(--text-xs)] text-ink-2">
        {people.length === 0
          ? "No other person is named on this case's documents or entries: the engine had nobody else to clear."
          : `${people.length} other ${people.length === 1 ? "person is" : "people are"} on case ${h.id}: ${cleared} did their job, ${people.length - cleared} still open.`}
      </p>
      {people.length > 0 && (
        <ul className="space-y-2">
          {people.map((p) => (
            <PersonOnCaseCard key={p.personId} p={p} />
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <div className="space-y-1.5 border-t border-rule pt-3">
          <p className="flex items-center gap-1.5 text-[var(--text-xs)] font-medium text-muted">
            <Users className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>Ledger neighbours not on this case</span>
          </p>
          <ul className="space-y-1">
            {others.slice(0, 4).map((n) => (
              <li key={n.personId} className="text-[var(--text-xs)] text-ink-2">
                <Link to={`/people/${encodeURIComponent(n.personId)}`} className="font-medium text-ink no-underline hover:text-accent">
                  {n.name}
                </Link>{" "}
                <span className="measured text-muted">{n.personId}</span>
                {n.reasonNotBlamed ? `: ${n.reasonNotBlamed}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
