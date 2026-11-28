import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Database,
  FileSpreadsheet,
  FlaskConical,
  RefreshCw,
  Send,
  ShieldCheck,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import type { ActivityEvent, PersonStatus } from "@/api/types";
import { CitationChip } from "@/components/CitationChip";
import { FixtureTag } from "@/components/FixtureTag";
import { MonthlyVolumeChart } from "@/components/MonthlyVolumeChart";
import { SeverityMeter } from "@/components/SeverityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

function formatTimestamp(iso: string): string {
  try {
    return new Date(iso).toISOString().replace("T", " ").slice(0, 19) + " UTC";
  } catch {
    return iso;
  }
}

export function CommandCenterPage() {
  const { mode, includeSampleFixture, setIncludeSampleFixture, setMode } =
    useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [selectedCitation, setSelectedCitation] = useState<{
    kind: string;
    value: string;
  } | null>(null);
  const [requestFeedback, setRequestFeedback] = useState<string | null>(null);
  const [requestPending, setRequestPending] = useState(false);
  const [localEvents, setLocalEvents] = useState<ActivityEvent[]>([]);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["command-center", mode, dataset, includeSampleFixture],
    queryFn: () =>
      adapter.getCommandCenter(dataset, { includeSampleFixture }),
  });

  if (isLoading) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading Command Center">
        <div className="skeleton-block h-10 w-64" />
        <div className="console-panel p-6">
          <div className="skeleton-block h-40 w-full" />
        </div>
        <div className="console-seam-grid grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="p-4">
              <div className="skeleton-block h-3.5 w-24" />
              <div className="skeleton-block mt-3 h-7 w-28" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (isError || !data) {
    return (
      <div className="console-panel border-bad p-6" role="alert">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" aria-hidden="true" />
          <div className="min-w-0">
            <h2>Could not load Command Center</h2>
            <p className="mt-1.5 text-[var(--text-sm)] text-ink-2">
              {error instanceof Error ? error.message : "Unknown error loading workspace snapshot."}
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" onClick={() => refetch()} className="btn btn-primary">
                <RefreshCw className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Retry</span>
              </button>
              {mode !== "fixture" && (
                <button
                  type="button"
                  onClick={() => setMode("fixture")}
                  className="btn"
                >
                  Switch to Fixture mode
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const { ledgerSummary, usage, people, nextBestRequest, activity } = data;
  const combinedActivity = [...localEvents, ...activity];

  const statusCounts: Record<PersonStatus, number> = {
    unproven: people.filter((p) => p.status === "unproven").length,
    ready: people.filter((p) => p.status === "ready").length,
    accused: people.filter((p) => p.status === "accused").length,
    cleared: people.filter((p) => p.status === "cleared").length,
  };

  async function handleExecuteNextRequest() {
    if (!nextBestRequest) return;
    setRequestPending(true);
    setRequestFeedback(null);
    try {
      const uncached = nextBestRequest.candidateEntryNumbers.filter(
        (id) => !nextBestRequest.cachedEntryNumbers.includes(id),
      );
      const batch = uncached.slice(0, 3);
      const key = `pbc-${nextBestRequest.id}-${Date.now()}`;
      const result = await adapter.requestPbcBatch(dataset, batch, key);
      const msg = result.dryRun
        ? `Fixture dry-run completed for ${result.requested.join(", ")} (0 metered units spent, nothing sent to Cortea).`
        : `Requested ${result.requested.length} entries (${result.unitsSpent} metered units spent).`;
      setRequestFeedback(msg);
      setLocalEvents((prev) => [
        {
          id: `act-local-${Date.now()}`,
          timestamp: new Date().toISOString(),
          kind: "pbc_requested",
          actor: result.dryRun ? "Fixture dry-run" : "Auditor",
          summary: msg,
          entryNumbers: result.requested,
          unitsDelta: result.unitsSpent,
          isFixture: result.dryRun,
        },
        ...prev,
      ]);
    } catch (err) {
      setRequestFeedback(
        err instanceof Error ? err.message : "Failed to submit PBC batch.",
      );
    } finally {
      setRequestPending(false);
    }
  }

  const unitsNotRequestedPct =
    usage.naiveBaselineUnits > 0
      ? Math.max(
          0,
          ((usage.naiveBaselineUnits - usage.meteredUnits) /
            usage.naiveBaselineUnits) *
            100,
        )
      : 0;

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-4">
        <div className="min-w-0">
          <h1>Command Center</h1>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            {ledgerSummary.companyName} ({dataset === "final" ? "Final dataset" : "Practice dataset, FY2025"})
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div
            className="inline-flex min-h-[2rem] max-w-full flex-wrap items-center gap-x-2 gap-y-1 rounded-[var(--radius-chip)] border border-rule bg-paper-2 px-3 py-1 text-[var(--text-xs)] font-medium text-ink-2"
            title={`Source: ${ledgerSummary.sourceFile}`}
          >
            <FileSpreadsheet className="h-3.5 w-3.5 shrink-0 text-cool" aria-hidden="true" />
            <span>Practice ledger</span>
            <span className="h-3 w-px bg-rule" aria-hidden="true" />
            <span>FY2025</span>
            <span className="h-3 w-px bg-rule" aria-hidden="true" />
            <span className="tabular-nums text-ink">
              {ledgerSummary.entryCount.toLocaleString()} entries
            </span>
          </div>

          {mode === "fixture" && includeSampleFixture && (
            <button
              type="button"
              onClick={() => setIncludeSampleFixture(false)}
              className="btn min-h-[2rem] text-[var(--text-xs)]"
            >
              Clear sample fixture
            </button>
          )}
        </div>
      </div>

      {/* Inline citation inspector when any chip is clicked */}
      {selectedCitation && (
        <div
          role="status"
          className="console-well flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-[var(--text-xs)]"
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-cool">{selectedCitation.kind}</span>
            <span className="measured text-ink">{selectedCitation.value}</span>
          </div>
          <button
            type="button"
            onClick={() => setSelectedCitation(null)}
            className="btn min-h-[2rem] px-2.5 py-0.5 text-[var(--text-xs)]"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Hero visual: primary focal figure + 13-month posting volume bar chart */}
      <section className="console-panel p-5" aria-labelledby="ledger-hero-heading">
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12 xl:items-end">
          <div className="space-y-2 xl:col-span-4">
            <h2 id="ledger-hero-heading" className="text-[var(--text-sm)] font-medium text-muted">
              General ledger entries under review
            </h2>
            <p className="hero-figure text-ink">
              {ledgerSummary.entryCount.toLocaleString()}
            </p>
            <p className="text-[var(--text-sm)] text-ink-2">
              Distinct Entry numbers across{" "}
              <span className="num font-medium text-ink">
                {ledgerSummary.lineCount.toLocaleString()}
              </span>{" "}
              posted lines.
            </p>
            <p className="pt-1 text-[var(--text-xs)] text-muted">
              Export spans 13 posting months ({ledgerSummary.dateRange.start} to{" "}
              {ledgerSummary.dateRange.end}), including January 2026 post-year-end entries.
            </p>
          </div>

          <div className="xl:col-span-8">
            <MonthlyVolumeChart
              data={ledgerSummary.monthlyEntries ?? []}
              dateStart={ledgerSummary.dateRange.start}
              dateEnd={ledgerSummary.dateRange.end}
            />
          </div>
        </div>

        {/* Balanced 4-tile scope strip (2x2 on phone/tablet, 4x1 on desktop — zero empty cells) */}
        <div className="console-seam-grid mt-5 grid-cols-2 lg:grid-cols-4">
          <div className="p-3.5">
            <p className="text-[var(--text-xs)] font-medium text-muted">
              Ledger lines
            </p>
            <p className="num mt-1 text-[var(--text-lg)] font-medium text-ink">
              {ledgerSummary.lineCount.toLocaleString()}
            </p>
          </div>

          <div className="p-3.5">
            <p className="text-[var(--text-xs)] font-medium text-muted">
              Posting date range
            </p>
            <p className="num mt-1 text-[var(--text-sm)] font-medium text-ink">
              {ledgerSummary.dateRange.start} to {ledgerSummary.dateRange.end}
            </p>
          </div>

          <div className="p-3.5">
            <p className="text-[var(--text-xs)] font-medium text-muted">
              Distinct preparers
            </p>
            <p className="num mt-1 text-[var(--text-lg)] font-medium text-ink">
              {ledgerSummary.distinctPreparers.toLocaleString()}
            </p>
          </div>

          <div className="p-3.5">
            <p className="text-[var(--text-xs)] font-medium text-muted">
              Distinct approvers
            </p>
            <p className="num mt-1 text-[var(--text-lg)] font-medium text-ink">
              {ledgerSummary.distinctApprovers.toLocaleString()}
            </p>
          </div>
        </div>
      </section>

      {/* What the ledger shows: descriptive facts only, never findings */}
      {ledgerSummary.descriptiveFacts && ledgerSummary.descriptiveFacts.length > 0 && (
        <section aria-labelledby="ledger-facts-heading" className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 id="ledger-facts-heading">What the ledger shows</h2>
              <span className="inline-flex items-center rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-2 py-1 text-[var(--text-xs)] font-medium text-muted">
                Descriptive, not findings
              </span>
            </div>
            <span className="text-[var(--text-xs)] text-muted">
              No ranking or accusation is inferred from these counts
            </span>
          </div>

          <div className="console-seam-grid grid-cols-1 md:grid-cols-2">
            {ledgerSummary.descriptiveFacts.map((fact) => (
              <div key={fact.id} className="flex flex-col justify-between gap-3 p-4">
                <div>
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="text-[var(--text-sm)] font-medium text-ink">
                      {fact.label}
                    </p>
                    <span className="num text-[var(--text-sm)] font-medium text-cool">
                      {fact.value}
                    </span>
                  </div>
                  <p className="mt-1 text-[var(--text-xs)] text-ink-2">
                    {fact.detail}
                  </p>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-rule pt-2.5">
                  <CitationChip
                    value={fact.citation}
                    kind={fact.citationKind}
                    onClick={() =>
                      setSelectedCitation({
                        kind: "Descriptive ledger citation",
                        value: `${fact.citation} (${fact.label})`,
                      })
                    }
                  />
                  <Link
                    to={
                      fact.ledgerFilter === "top-preparers"
                        ? "/people?sort=entriesPrepared&dir=desc"
                        : `/evidence?filter=${encodeURIComponent(fact.ledgerFilter)}`
                    }
                    className="inline-flex min-h-[2rem] items-center gap-1.5 text-[var(--text-xs)] font-medium text-ink-2 hover:text-accent"
                  >
                    <span>{fact.filterLabel}</span>
                    <ArrowRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  </Link>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Metered Efficiency + People Status */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-12" aria-label="Investigation metrics">
        <div className="console-panel p-5 lg:col-span-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2>Metered units vs naive baseline</h2>
            <span className="text-[var(--text-xs)] font-medium text-cool">
              {mode === "fixture" ? "Fixture mode (0 spent)" : "Live GET /usage"}
            </span>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="console-well p-3.5">
              <p className="text-[var(--text-xs)] font-medium text-muted">
                Metered units used
              </p>
              <p className="stat-figure mt-1.5 text-ink">
                {usage.meteredUnits.toLocaleString()}
              </p>
              <p className="mt-1 text-[var(--text-xs)] text-muted">
                1 unit per Entry number requested
              </p>
            </div>

            <div className="console-well p-3.5">
              <p className="text-[var(--text-xs)] font-medium text-muted">
                Naive baseline
              </p>
              <p className="stat-figure mt-1.5 text-ink-2">
                {usage.naiveBaselineUnits.toLocaleString()}
              </p>
              <p className="mt-1 text-[var(--text-xs)] text-muted">
                entry count × 1 unit
              </p>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-rule pt-3 text-[var(--text-xs)] text-ink-2">
            {usage.meteredUnits > 0 ? (
              <span>
                Units not requested vs requesting every entry:{" "}
                <strong className="num font-medium text-ink">
                  {unitsNotRequestedPct.toFixed(2)}%
                </strong>
              </span>
            ) : (
              <span className="text-muted">
                No metered document requests made yet.
              </span>
            )}
            <span className="text-muted">
              Team batch cap: max 3 IDs per request
            </span>
          </div>
        </div>

        <div className="console-panel p-5 lg:col-span-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2>People by investigation status</h2>
            {data.isFixtureData && <FixtureTag />}
          </div>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            Cleared colleagues are tracked alongside suspects to prevent false accusations.
          </p>

          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {(
              [
                { key: "unproven", label: "Unproven" },
                { key: "ready", label: "Ready to accuse" },
                { key: "accused", label: "Accused" },
                { key: "cleared", label: "Cleared" },
              ] as const
            ).map((bucket) => (
              <div
                key={bucket.key}
                className="console-well flex items-center justify-between gap-2 px-3.5 py-2.5"
              >
                <StatusBadge status={bucket.key} />
                <span className="num text-[var(--text-lg)] font-medium text-ink">
                  {statusCounts[bucket.key]}
                </span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Main work grid: Ranked Suspects + Next Best Request */}
      <section className="grid grid-cols-1 gap-4 xl:grid-cols-12" aria-label="Suspects and request planner">
        {/* Ranked suspects */}
        <div className="console-panel p-5 xl:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2>Ranked people and leads</h2>
              <p className="mt-0.5 text-[var(--text-xs)] text-muted">
                Ordered by posterior confidence. Every row carries a ledger or document citation.
              </p>
            </div>
            {data.isFixtureData && <FixtureTag />}
          </div>

          {people.length === 0 ? (
            <div className="console-well mt-4 p-6">
              <div className="flex items-start gap-3">
                <Database className="mt-0.5 h-5 w-5 shrink-0 text-cool" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <h3>No engine output connected yet</h3>
                  <p className="mt-1.5 max-w-[58ch] break-words text-[var(--text-sm)] text-ink-2">
                    Real practice ledger statistics are loaded above, but the Python detection engine has not published suspect scores yet. No findings are invented.
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setIncludeSampleFixture(true)}
                      className="btn btn-primary"
                    >
                      <FlaskConical className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span>Load sample fixture</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <>
              {/* Desktop & tablet table (>= 768px) */}
              <div className="mt-4 hidden overflow-x-auto md:block">
                <table className="w-full border-collapse text-left text-[var(--text-sm)]">
                  <thead>
                    <tr className="border-b border-rule text-[var(--text-xs)] font-medium text-muted">
                      <th className="min-w-[220px] py-2.5 pr-3 font-medium">Person</th>
                      <th className="py-2.5 pr-3 font-medium">Status</th>
                      <th className="py-2.5 pr-3 font-medium">Severity</th>
                      <th className="py-2.5 pr-3 text-right font-medium">Confidence</th>
                      <th className="py-2.5 font-medium">Citations</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-rule">
                    {people.map((person) => (
                      <tr key={person.id} className="align-top">
                        <td className="min-w-[220px] py-3 pr-3">
                          <div className="flex flex-wrap items-baseline gap-2">
                            <span className="font-medium text-ink">{person.name}</span>
                            <span className="measured text-[var(--text-xs)] text-muted">
                              {person.id}
                            </span>
                          </div>
                          <p className="mt-0.5 text-[var(--text-xs)] text-muted">
                            {person.role}, {person.department}
                          </p>
                        </td>
                        <td className="py-3 pr-3">
                          <StatusBadge status={person.status} />
                        </td>
                        <td className="py-3 pr-3">
                          {person.severity ? (
                            <SeverityMeter level={person.severity} />
                          ) : (
                            <span className="text-[var(--text-xs)] text-muted">None</span>
                          )}
                        </td>
                        <td className="num py-3 pr-3 text-right font-medium text-ink">
                          {person.suspicion !== null
                            ? `${Math.round(person.suspicion * 100)}%`
                            : "None"}
                        </td>
                        <td className="py-3">
                          <div className="flex flex-wrap gap-1.5">
                            {person.citedEntries.map((entry) => (
                              <CitationChip
                                key={entry}
                                value={entry}
                                kind="entry"
                                onClick={() =>
                                  setSelectedCitation({
                                    kind: "Synthetic fixture entry",
                                    value: `${entry} (Sample fixture placeholder for ${person.name})`,
                                  })
                                }
                              />
                            ))}
                            {person.citedDocuments.map((docId) => (
                              <CitationChip
                                key={docId}
                                value={docId}
                                kind="document"
                                onClick={() =>
                                  setSelectedCitation({
                                    kind: "Synthetic fixture document",
                                    value: `${docId} (Sample fixture placeholder for ${person.name})`,
                                  })
                                }
                              />
                            ))}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Phone stacked cards (< 768px) */}
              <div className="mt-4 space-y-3 md:hidden">
                {people.map((person) => (
                  <div key={person.id} className="console-well p-3.5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-baseline gap-2">
                          <span className="font-medium text-ink">{person.name}</span>
                          <span className="measured text-[var(--text-xs)] text-muted">
                            {person.id}
                          </span>
                        </div>
                        <p className="text-[var(--text-xs)] text-muted">
                          {person.role}, {person.department}
                        </p>
                      </div>
                      <StatusBadge status={person.status} />
                    </div>
                    <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-rule pt-2.5">
                      {person.severity ? (
                        <SeverityMeter level={person.severity} />
                      ) : (
                        <span className="text-[var(--text-xs)] text-muted">No severity</span>
                      )}
                      <span className="num text-[var(--text-sm)] font-medium text-ink">
                        {person.suspicion !== null
                          ? `${Math.round(person.suspicion * 100)}% confidence`
                          : "No engine score"}
                      </span>
                    </div>
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {person.citedEntries.map((entry) => (
                        <CitationChip
                          key={entry}
                          value={entry}
                          kind="entry"
                          onClick={() =>
                            setSelectedCitation({
                              kind: "Synthetic fixture entry",
                              value: `${entry} (Sample fixture placeholder for ${person.name})`,
                            })
                          }
                        />
                      ))}
                      {person.citedDocuments.map((docId) => (
                        <CitationChip
                          key={docId}
                          value={docId}
                          kind="document"
                          onClick={() =>
                            setSelectedCitation({
                              kind: "Synthetic fixture document",
                              value: `${docId} (Sample fixture placeholder for ${person.name})`,
                            })
                          }
                        />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>

        {/* Next Best Request */}
        <div className="console-panel p-5 xl:col-span-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2>Next best request</h2>
            {nextBestRequest?.isFixture && <FixtureTag />}
          </div>
          <p className="mt-0.5 text-[var(--text-xs)] text-muted">
            Highest expected information gain per metered unit (max 3 IDs per batch).
          </p>

          {!nextBestRequest ? (
            <div className="console-well mt-4 p-4">
              <p className="text-[var(--text-sm)] font-medium text-ink">
                No queued PBC candidates
              </p>
              <p className="mt-1 text-[var(--text-xs)] text-ink-2">
                Connect the Python request planner or load the sample fixture to preview cost-checked batches.
              </p>
              <button
                type="button"
                onClick={() => setIncludeSampleFixture(true)}
                className="btn mt-3 w-full"
              >
                <FlaskConical className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Load sample fixture</span>
              </button>
            </div>
          ) : (
            <div className="mt-4 space-y-4">
              <div className="console-well p-3.5">
                <p className="text-[var(--text-xs)] font-medium text-muted">
                  Target person
                </p>
                <p className="mt-1 text-[var(--text-sm)] font-medium text-ink">
                  {nextBestRequest.personName ?? "Unassigned lead"}
                </p>
                <p className="mt-1.5 text-[var(--text-xs)] text-ink-2">
                  {nextBestRequest.rationale}
                </p>
              </div>

              <div>
                <p className="text-[var(--text-xs)] font-medium text-muted">
                  Candidate Entry numbers (max 3)
                </p>
                <ul className="mt-2 space-y-1.5">
                  {nextBestRequest.candidateEntryNumbers.slice(0, 3).map((entryId) => {
                    const isCached = nextBestRequest.cachedEntryNumbers.includes(entryId);
                    return (
                      <li
                        key={entryId}
                        className="flex items-center justify-between gap-2 rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1.5"
                      >
                        <span className="measured text-[var(--text-xs)] text-ink">
                          {entryId}
                        </span>
                        {isCached ? (
                          <span className="inline-flex items-center gap-1 text-[var(--text-xs)] text-ok">
                            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Cached, free</span>
                          </span>
                        ) : (
                          <span className="text-[var(--text-xs)] font-medium text-accent">
                            1 unit
                          </span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>

              <div className="rounded-[var(--radius-pill)] border border-accent bg-accent-soft px-3 py-2 text-[var(--text-xs)] font-medium text-accent">
                Spends {nextBestRequest.estimatedUnits} units.{" "}
                {nextBestRequest.cachedEntryNumbers.length} already cached, free.
              </div>

              <button
                type="button"
                onClick={handleExecuteNextRequest}
                disabled={requestPending}
                className="btn btn-primary w-full"
              >
                <Send className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>
                  {mode === "fixture"
                    ? "Simulate batch (Fixture, 0 units)"
                    : `Request batch (${nextBestRequest.estimatedUnits} units)`}
                </span>
                <ArrowRight className="h-4 w-4 shrink-0" aria-hidden="true" />
              </button>

              {requestFeedback && (
                <div
                  role="status"
                  className="console-well flex items-start gap-2 p-3 text-[var(--text-xs)] text-ink-2"
                >
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ok" aria-hidden="true" />
                  <span>{requestFeedback}</span>
                </div>
              )}
            </div>
          )}
        </div>
      </section>

      {/* Activity Log */}
      <section className="console-panel p-5" aria-labelledby="activity-log-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="activity-log-heading">Audit activity log</h2>
          <span className="text-[var(--text-xs)] text-muted">
            Chronological record of ledger ingestion, cached lookups, and API actions
          </span>
        </div>

        <ol className="audit-spine mt-4 space-y-4">
          {combinedActivity.map((event) => (
            <li key={event.id} className="space-y-1">
              <div className="flex flex-wrap items-center gap-2.5 text-[var(--text-xs)]">
                <span className="measured text-cool">
                  {formatTimestamp(event.timestamp)}
                </span>
                <span className="font-medium text-accent">{event.actor}</span>
                {typeof event.unitsDelta === "number" && (
                  <span className="text-muted">
                    {event.unitsDelta === 0
                      ? "0 units"
                      : `+${event.unitsDelta} units`}
                  </span>
                )}
                {event.isFixture && <FixtureTag />}
              </div>
              <p className="text-[var(--text-sm)] text-ink">{event.summary}</p>
              {(event.entryNumbers?.length || event.documentIds?.length) && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {event.entryNumbers?.map((entryId) => (
                    <CitationChip
                      key={entryId}
                      value={entryId}
                      kind="entry"
                      onClick={() =>
                        setSelectedCitation({
                          kind: "Ledger entry",
                          value: `${entryId} (from activity log)`,
                        })
                      }
                    />
                  ))}
                  {event.documentIds?.map((docId) => (
                    <CitationChip
                      key={docId}
                      value={docId}
                      kind="document"
                      onClick={() =>
                        setSelectedCitation({
                          kind: "Document",
                          value: `${docId} (from activity log)`,
                        })
                      }
                    />
                  ))}
                </div>
              )}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
