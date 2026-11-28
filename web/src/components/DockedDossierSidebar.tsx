import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Printer, ShieldCheck, X } from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, Person } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { useWorkspaceStore } from "@/store/workspaceStore";

export function DockedDossierSidebar({
  personId,
  onClose,
  onSelectPerson,
  onOpenEvidence,
  onPrepareAccusation,
}: {
  personId: string;
  onClose: () => void;
  onSelectPerson: (id: string) => void;
  onOpenEvidence: (entryNumber: string, showFixtureDoc?: boolean) => void;
  onPrepareAccusation: (person: Person, entries: string[], docs: Doc[]) => void;
}) {
  const { mode, includeSampleFixture } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [tab, setTab] = useState<"chain" | "graph">("chain");

  const { data, isLoading } = useQuery({
    queryKey: ["person-dossier", mode, dataset, personId, includeSampleFixture],
    queryFn: () =>
      adapter.getPersonDossier(dataset, personId, { includeSampleFixture }),
  });

  if (isLoading || !data) {
    return (
      <aside className="border-l border-rule bg-paper-2 p-6 space-y-4">
        <div className="skeleton-block h-6 w-40" />
        <div className="skeleton-block h-32 w-full" />
      </aside>
    );
  }

  const { person, signals, documents, whyNotThem } = data;
  const citedEntries =
    person.citedEntries.length > 0
      ? person.citedEntries
      : (person.sampleEntries ?? []).slice(0, 3);
  const topColleague = whyNotThem[0];

  return (
    <aside
      aria-label="Case Dossier sidebar"
      className="flex flex-col justify-between border-t border-rule bg-paper-2 lg:min-h-[calc(100vh-6rem)] lg:border-l lg:border-t-0"
    >
      <div>
        {/* Header */}
        <div className="flex items-start justify-between gap-2 px-6 pt-5 pb-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-[var(--text-lg)] text-ink">
                {person.staffMatched ? person.name : "ID only"}
              </h2>
              {person.isFixture && <FixtureTag />}
            </div>
            <p className="measured mt-0.5 text-[var(--text-xs)] text-muted">
              {person.id}
              {person.employeeId ? ` / ${person.employeeId}` : ""}
            </p>
          </div>
          <div className="flex items-center gap-1">
            <Link
              to={`/people/${encodeURIComponent(person.id)}`}
              className="btn min-h-[2rem] px-2 text-[var(--text-xs)] no-underline"
              title="Open full printable case file"
            >
              <Printer className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
            <button
              type="button"
              onClick={onClose}
              className="btn min-h-[2rem] px-2"
              aria-label="Close dossier sidebar"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* 2 clean underline tabs matching mockup */}
        <div className="flex items-center gap-5 border-b border-rule px-6">
          <button
            type="button"
            onClick={() => setTab("chain")}
            className={`relative min-h-[2.5rem] whitespace-nowrap py-2 text-[var(--text-xs)] font-medium ${
              tab === "chain" ? "text-ink" : "text-muted hover:text-ink"
            }`}
          >
            Evidence Chain
            {tab === "chain" && (
              <span className="absolute inset-x-0 bottom-0 h-0.5 bg-ink" />
            )}
          </button>
          <button
            type="button"
            onClick={() => setTab("graph")}
            className={`relative min-h-[2.5rem] whitespace-nowrap py-2 text-[var(--text-xs)] font-medium ${
              tab === "graph" ? "text-ink" : "text-muted hover:text-ink"
            }`}
          >
            Connections ({whyNotThem.length})
            {tab === "graph" && (
              <span className="absolute inset-x-0 bottom-0 h-0.5 bg-ink" />
            )}
          </button>
        </div>

        {/* Tab content */}
        <div className="px-6 py-5 space-y-5">
          {tab === "chain" ? (
            <>
              <p className="text-[var(--text-sm)] font-medium text-ink">
                Evidence Chain
              </p>

              {/* Vertical hairline spine matching mockup */}
              <div className="relative space-y-4 pl-5 before:absolute before:left-[5px] before:top-2 before:bottom-2 before:w-px before:bg-rule-2">
                {/* Node 1: Signal */}
                <div className="relative">
                  <span
                    className="absolute -left-5 top-1.5 h-2.5 w-2.5 rounded-full bg-ink"
                    aria-hidden="true"
                  />
                  <p className="text-[var(--text-xs)] font-medium text-ink">
                    {signals[0]
                      ? `Signal: ${signals[0].label}`
                      : `Ledger activity: ${(person.entriesPrepared ?? 0).toLocaleString()} prepared, ${(person.entriesApproved ?? 0).toLocaleString()} approved`}
                  </p>
                  <p className="mt-0.5 text-[var(--text-xs)] text-muted">
                    {signals[0]
                      ? signals[0].explanation
                      : `${person.role}, ${person.department}. No engine signal scored yet.`}
                  </p>
                </div>

                {/* Node 2: Ledger entry */}
                <div className="relative">
                  <ArrowRight
                    className="absolute -left-[22px] top-1 h-3.5 w-3.5 bg-paper-2 text-ink"
                    aria-hidden="true"
                  />
                  <p className="text-[var(--text-xs)] text-muted">Ledger</p>
                  {citedEntries.length === 0 ? (
                    <p className="text-[var(--text-xs)] text-muted">No entries</p>
                  ) : (
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {citedEntries.slice(0, 2).map((entryId) => (
                        <button
                          key={entryId}
                          type="button"
                          onClick={() => onOpenEvidence(entryId, false)}
                          className="citation-chip"
                        >
                          <span>{entryId}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>

                {/* Node 3: Evidence document */}
                <div className="relative">
                  <span
                    className={`absolute -left-5 top-1.5 h-2.5 w-2.5 rounded-full ${
                      documents.length > 0 ? "bg-bad" : "bg-rule-2"
                    }`}
                    aria-hidden="true"
                  />
                  <p className="text-[var(--text-xs)] text-muted">Evidence</p>
                  {documents.length > 0 ? (
                    <button
                      type="button"
                      onClick={() =>
                        onOpenEvidence(
                          citedEntries[0] ?? documents[0].entryNumber,
                          true,
                        )
                      }
                      className="measured mt-0.5 text-left text-[var(--text-xs)] font-medium text-ink underline decoration-rule-2 underline-offset-2 hover:text-accent"
                    >
                      {documents[0].id}
                    </button>
                  ) : (
                    <p className="mt-0.5 text-[var(--text-xs)] text-muted">
                      Unverified (1 unit needed)
                    </p>
                  )}
                </div>
              </div>

              {/* Concise "Why not [Colleague]?" paragraph */}
              {topColleague && (
                <div className="border-t border-rule pt-4 space-y-1">
                  <p className="flex items-center gap-1.5 text-[var(--text-xs)] font-medium text-ok">
                    <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>Why not {topColleague.name}?</span>
                  </p>
                  <p className="text-[var(--text-xs)] leading-relaxed text-ink-2">
                    {topColleague.reasonNotBlamed}
                  </p>
                </div>
              )}
            </>
          ) : (
            <div className="space-y-3">
              <p className="text-[var(--text-xs)] text-muted">
                Colleagues sharing ledger entries with {person.staffMatched ? person.name : person.id}.
              </p>
              {whyNotThem.length === 0 ? (
                <p className="text-[var(--text-xs)] text-muted">
                  No shared ledger connections found.
                </p>
              ) : (
                <ul className="divide-y divide-rule">
                  {whyNotThem.map((co) => (
                    <li key={co.personId} className="py-2.5 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => onSelectPerson(co.personId)}
                          className="min-h-[2rem] text-left text-[var(--text-xs)] font-medium text-ink hover:text-accent"
                        >
                          {co.name}
                        </button>
                        <span className="num text-[var(--text-xs)] text-cool">
                          {co.sharedEntries} shared
                        </span>
                      </div>
                      <p className="text-[var(--text-xs)] text-muted">
                        <span className="measured">{co.personId}</span>, {co.role}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Bottom pinned primary action */}
      <div className="border-t border-rule px-6 py-4 space-y-2">
        <button
          type="button"
          onClick={() => onPrepareAccusation(person, citedEntries, documents)}
          className="btn btn-primary w-full whitespace-nowrap"
        >
          Prepare Accusation
        </button>
        <p className="text-center text-[var(--text-xs)] text-muted">
          {mode === "fixture" ? "0 PBC units used (0 duplicates)" : "Cache verified (0 duplicates)"}
        </p>
      </div>
    </aside>
  );
}
