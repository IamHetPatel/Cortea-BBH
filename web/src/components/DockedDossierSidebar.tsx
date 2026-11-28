import { useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ChevronDown, ChevronRight, Presentation, Printer, ShieldCheck, X } from "lucide-react";
import { getAdapter } from "@/api/client";
import type { Doc, Person } from "@/api/types";
import { FixtureTag } from "@/components/FixtureTag";
import { PeopleOnCase } from "@/components/PeopleOnCase";
import { VerdictStrip } from "@/components/VerdictStrip";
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
  const { mode, includeSampleFixture, reasoningDrafts, setReasoningDraft } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [tab, setTab] = useState<"chain" | "graph">("chain");
  const [whyOpen, setWhyOpen] = useState(true);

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
  const leadCase = data.cases?.[0];
  const caseId = data.engineConnected ? (data.accusableHypothesisId ?? leadCase?.hypothesisId ?? null) : null;

  return (
    <aside
      key={person.id}
      aria-label="Case Dossier sidebar"
      className="ac-sidebar-enter flex flex-col justify-between border-t border-rule bg-paper-2 lg:min-h-[calc(100vh-6rem)] lg:border-l lg:border-t-0"
    >
      <div>
        {/* Header with View Transition shared-element name */}
        <div className="flex items-start justify-between gap-2 px-6 pt-5 pb-3">
          <div className="min-w-0" style={{ viewTransitionName: "active-lead-name" }}>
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

        {/* 2 clean underline tabs */}
        <div className="flex items-center gap-5 border-b border-rule px-6">
          <button
            type="button"
            onClick={() => setTab("chain")}
            className={`relative min-h-[2.5rem] whitespace-nowrap py-2 text-[var(--text-xs)] font-medium ${
              tab === "chain" ? "text-ink" : "text-muted hover:text-ink"
            }`}
          >
            Evidence chain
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
              {caseId != null && (
                <div className="space-y-2 border-b border-rule pb-4">
                  <p className="text-[var(--text-sm)] font-medium text-ink">Proof</p>
                  <VerdictStrip key={caseId} hypothesisId={caseId} compact />
                </div>
              )}
              <p className="text-[var(--text-sm)] font-medium text-ink">
                Evidence chain
              </p>

              {/* Animated vertical hairline spine drawing top to bottom */}
              <div className="relative space-y-4 pl-5">
                <span
                  className="ac-spine-line absolute left-[5px] top-2 bottom-2 w-px bg-rule-2"
                  aria-hidden="true"
                />

                {/* Node 1: Signal */}
                <div className="relative">
                  <span
                    className="ac-chain-node absolute -left-5 top-1.5 h-2.5 w-2.5 rounded-full bg-ink"
                    style={{ "--node-idx": 0 } as CSSProperties}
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
                    className="ac-chain-node absolute -left-[22px] top-1 h-3.5 w-3.5 bg-paper-2 text-ink"
                    style={{ "--node-idx": 1 } as CSSProperties}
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
                    className={`ac-chain-node absolute -left-5 top-1.5 h-2.5 w-2.5 rounded-full ${
                      documents.length > 0 ? "bg-bad" : "bg-rule-2"
                    }`}
                    style={{ "--node-idx": 2 } as CSSProperties}
                    aria-hidden="true"
                  />
                  <p className="text-[var(--text-xs)] text-muted">Evidence</p>
                  {documents.length > 0 ? (
                    <button
                      type="button"
                      onClick={() =>
                        data.engineConnected
                          ? onOpenEvidence(documents[0].entryNumber || citedEntries[0], false)
                          : onOpenEvidence(citedEntries[0] ?? documents[0].entryNumber, true)
                      }
                      className="measured mt-0.5 min-h-[2rem] text-left text-[var(--text-xs)] font-medium text-ink underline decoration-rule-2 underline-offset-2 hover:text-accent"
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

              {/* Smooth grid-template-rows 0fr->1fr expandable "Why not [colleague]?" */}
              {topColleague && (
                <div className="border-t border-rule pt-3">
                  <button
                    type="button"
                    onClick={() => setWhyOpen(!whyOpen)}
                    aria-expanded={whyOpen}
                    className="flex min-h-[2rem] w-full items-center justify-between gap-2 text-left text-[var(--text-xs)] font-medium text-ok"
                  >
                    <span className="flex items-center gap-1.5">
                      <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>Why not {topColleague.name}?</span>
                    </span>
                    {whyOpen ? (
                      <ChevronDown className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
                    )}
                  </button>
                  <div className="ac-disclosure" data-open={whyOpen ? "true" : "false"}>
                    <div className="ac-disclosure__inner">
                      <p className="ac-disclosure__content pt-1.5 text-[var(--text-xs)] leading-relaxed text-ink-2">
                        {topColleague.reasonNotBlamed}
                      </p>
                    </div>
                  </div>
                </div>
              )}
            </>
          ) : caseId != null ? (
            <PeopleOnCase key={caseId} hypothesisId={caseId} suspectId={person.id} neighbours={whyNotThem} />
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

      {/* Pinned footer: ONE near-black primary button + cost note */}
      <div className="border-t border-rule px-6 py-4 space-y-2">
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => {
              if (data.engineConnected && data.reasoningDraft && !reasoningDrafts[person.id]) {
                setReasoningDraft(person.id, data.reasoningDraft);
              }
              onPrepareAccusation(
                caseId != null ? { ...person, hypothesisId: caseId } : person,
                citedEntries,
                documents,
              );
            }}
            className="btn btn-primary min-w-0 flex-1 whitespace-nowrap"
          >
            Prepare accusation
          </button>
          {caseId != null && (
            <Link
              to={`/present?case=${caseId}`}
              className="btn shrink-0 px-2.5 no-underline"
              title="Present this case from conclusion to source"
              aria-label="Present this case"
            >
              <Presentation className="h-4 w-4" aria-hidden="true" />
            </Link>
          )}
        </div>
        <p className="text-center text-[var(--text-xs)] text-muted">
          {leadCase
            ? `Proof ${leadCase.proofSlotsFilled}/5${leadCase.nextEmptySlot ? `, next ${leadCase.nextEmptySlot}` : ""}, exposure ${leadCase.exposure.amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} over ${leadCase.exposure.entryCount} entries`
            : data.engineConnected
              ? "No engine case for this person"
              : "0 units used, 0 duplicates"}
        </p>
      </div>
    </aside>
  );
}
