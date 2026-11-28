import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FileText,
  FlaskConical,
  Gavel,
  Hash,
  Printer,
  RefreshCw,
  ShieldCheck,
  User,
  Users,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import { CitationChip } from "@/components/CitationChip";
import { FixtureTag } from "@/components/FixtureTag";
import { SeverityMeter } from "@/components/SeverityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

const MIN_REASONING = 50;
const MAX_REASONING = 4000;

export function PersonDossierPage() {
  const { personId = "" } = useParams();
  const decodedId = decodeURIComponent(personId);
  const {
    mode,
    includeSampleFixture,
    setIncludeSampleFixture,
    reasoningDrafts,
    setReasoningDraft,
    sessionAccusations,
    recordSessionAccusation,
    withdrawSessionAccusation,
    setMode,
  } = useWorkspaceStore();

  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [signOffOpen, setSignOffOpen] = useState(false);
  const [consideredInnocent, setConsideredInnocent] = useState(false);
  const [submitPending, setSubmitPending] = useState(false);
  const [submitMessage, setSubmitMessage] = useState<string | null>(null);
  const [selectedCitation, setSelectedCitation] = useState<string | null>(null);
  const [expandedNodes, setExpandedNodes] = useState<Record<string, boolean>>({
    person: true,
    entries: true,
  });

  function toggleNode(id: string) {
    setExpandedNodes((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["person-dossier", mode, dataset, decodedId, includeSampleFixture],
    queryFn: () =>
      adapter.getPersonDossier(dataset, decodedId, { includeSampleFixture }),
    enabled: Boolean(decodedId),
  });

  // Live engine: start the reasoning memo from the engine's evidence-built text (offline template).
  useEffect(() => {
    if (data?.engineConnected && data.reasoningDraft && !reasoningDrafts[data.person.id]) {
      setReasoningDraft(data.person.id, data.reasoningDraft);
    }
  }, [data, reasoningDrafts, setReasoningDraft]);

  if (isLoading) {
    return (
      <div className="space-y-5" aria-busy="true" aria-label="Loading Case Dossier">
        <div className="skeleton-block h-10 w-64" />
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="console-panel p-5 lg:col-span-7">
            <div className="skeleton-block h-40 w-full" />
          </div>
          <div className="console-panel p-5 lg:col-span-5">
            <div className="skeleton-block h-40 w-full" />
          </div>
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
            <h2>Could not load Case Dossier</h2>
            <p className="mt-1.5 text-[var(--text-sm)] text-ink-2">
              {error instanceof Error ? error.message : "Unknown error loading dossier."}
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <button type="button" onClick={() => refetch()} className="btn btn-primary">
                <RefreshCw className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Retry</span>
              </button>
              <Link to="/people" className="btn no-underline">
                <ArrowLeft className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Back to People</span>
              </Link>
              {mode !== "fixture" && (
                <button type="button" onClick={() => setMode("fixture")} className="btn">
                  Switch to Fixture mode
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  const { person, signals, documents, whyNotThem } = data;
  const standingAccusation =
    sessionAccusations[person.id]?.status === "standing"
      ? sessionAccusations[person.id]
      : data.standingAccusation;

  const effectiveStatus =
    standingAccusation?.status === "standing" ? "accused" : person.status;

  const draft = reasoningDrafts[person.id] ?? "";
  const charCount = draft.length;
  const reasoningValid = charCount >= MIN_REASONING && charCount <= MAX_REASONING;

  const citedEntries = person.citedEntries.length > 0
    ? person.citedEntries
    : (person.sampleEntries ?? []).slice(0, 3);
  const citedDocs = documents.map((d) => d.id);

  const leadCase = data.cases?.[0];
  const engineGate = !data.engineConnected || person.status === "ready";
  const checklist = {
    engineGate,
    personIdentified: Boolean(person.id && (person.staffMatched ? person.name : person.id)),
    hasEntry: citedEntries.length >= 1,
    hasDocument: citedDocs.length >= 1,
    reasoningValid,
    consideredInnocent,
  };

  const canConfirm =
    checklist.engineGate &&
    checklist.personIdentified &&
    checklist.hasEntry &&
    checklist.hasDocument &&
    checklist.reasoningValid &&
    checklist.consideredInnocent;

  async function handleConfirmSignOff() {
    if (!canConfirm) return;
    setSubmitPending(true);
    setSubmitMessage(null);
    try {
      const result = await adapter.submitAccusation(dataset, {
        name: person.staffMatched ? person.name : person.id,
        employeeId: person.employeeId || person.id,
        personId: person.id,
        transactionIds: citedEntries,
        documentIds: citedDocs,
        reasoning: draft,
        hypothesisId: data?.accusableHypothesisId ?? person.hypothesisId ?? null,
      });
      recordSessionAccusation(result.accusation);
      setSubmitMessage(
        result.dryRun
          ? "Fixture dry-run recorded locally. Nothing was sent to the Cortea API."
          : mode === "final-live"
            ? "Final accusation submitted. It stands on the Final leaderboard until withdrawn."
            : "Practice accusation submitted.",
      );
      setSignOffOpen(false);
    } catch (err) {
      setSubmitMessage(
        err instanceof Error ? err.message : "Failed to submit accusation.",
      );
    } finally {
      setSubmitPending(false);
    }
  }

  async function handleWithdraw() {
    if (!standingAccusation) return;
    setSubmitPending(true);
    try {
      const res = await adapter.withdrawAccusation(dataset, standingAccusation.id);
      withdrawSessionAccusation(person.id);
      setSubmitMessage(
        res.dryRun
          ? "Local Fixture dry-run accusation cleared."
          : "Standing Final accusation withdrawn.",
      );
    } catch (err) {
      setSubmitMessage(
        err instanceof Error ? err.message : "Failed to withdraw accusation.",
      );
    } finally {
      setSubmitPending(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* Breadcrumb + actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/people"
          className="inline-flex min-h-[2rem] items-center gap-1.5 text-[var(--text-sm)] font-medium text-ink-2 no-underline hover:text-accent"
        >
          <ArrowLeft className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>People and Case Dossiers</span>
        </Link>

        <div className="no-print flex flex-wrap items-center gap-2">
          {!data.engineConnected && (
            <button
              type="button"
              onClick={() => setIncludeSampleFixture(!includeSampleFixture)}
              className="btn min-h-[2rem] text-[var(--text-xs)]"
            >
              <FlaskConical className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>
                {includeSampleFixture ? "Clear sample fixture" : "Preview sample fixture"}
              </span>
            </button>
          )}
          <button
            type="button"
            onClick={() => window.print()}
            className="btn whitespace-nowrap"
          >
            <Printer className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Export case file</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setConsideredInnocent(false);
              setSignOffOpen(true);
            }}
            className="btn btn-primary whitespace-nowrap"
          >
            <Gavel className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Review and sign off</span>
          </button>
        </div>
      </div>

      {/* Standing accusation banner */}
      {standingAccusation && standingAccusation.status === "standing" && (
        <div
          role="status"
          className="console-panel border-cool bg-cool-soft p-4 flex flex-wrap items-center justify-between gap-3"
        >
          <div className="flex items-start gap-2.5">
            <Gavel className="mt-0.5 h-4 w-4 shrink-0 text-cool" aria-hidden="true" />
            <div className="text-[var(--text-sm)]">
              <p className="font-medium text-ink">
                {standingAccusation.isFixture
                  ? "Local Fixture dry-run accusation recorded (nothing sent to Cortea)"
                  : mode === "final-live"
                    ? "Standing Final accusation: remains active until withdrawn"
                    : "Practice accusation recorded"}
              </p>
              <p className="measured mt-0.5 text-[var(--text-xs)] text-ink-2">
                {standingAccusation.entryNumbers.length} entries,{" "}
                {standingAccusation.documentIds.length} documents cited
              </p>
            </div>
          </div>
          {(mode === "final-live" || standingAccusation.isFixture) && (
            <button
              type="button"
              onClick={handleWithdraw}
              disabled={submitPending}
              className="btn btn-destructive whitespace-nowrap"
            >
              Withdraw accusation
            </button>
          )}
        </div>
      )}

      {submitMessage && (
        <div
          role="status"
          className="console-well flex items-center justify-between gap-3 px-4 py-2.5 text-[var(--text-xs)] text-ink-2"
        >
          <span className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-ok" aria-hidden="true" />
            <span>{submitMessage}</span>
          </span>
          <button
            type="button"
            onClick={() => setSubmitMessage(null)}
            className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
          >
            Dismiss
          </button>
        </div>
      )}

      {selectedCitation && (
        <div
          role="status"
          className="console-well flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-[var(--text-xs)]"
        >
          <span className="measured text-ink">{selectedCitation}</span>
          <button
            type="button"
            onClick={() => setSelectedCitation(null)}
            className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Person identity header */}
      <section className="console-panel p-5" aria-label="Person profile">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1>{person.staffMatched ? person.name : "ID only"}</h1>
              <StatusBadge status={effectiveStatus} />
              {person.isFixture && <FixtureTag />}
            </div>
            <p className="mt-1.5 text-[var(--text-sm)] text-ink-2">
              <span className="measured text-ink">{person.id}</span>
              {person.employeeId && (
                <span className="measured text-muted"> / Employee {person.employeeId}</span>
              )}
              <span>
                , {person.role}, {person.department}
              </span>
              {person.site ? ` (${person.site})` : ""}
            </p>
            {person.managerId && (
              <p className="mt-1 text-[var(--text-xs)] text-muted">
                Reports to{" "}
                <Link
                  to={`/people/${encodeURIComponent(person.managerId)}`}
                  className="measured text-cool hover:text-accent"
                >
                  {person.managerId}
                </Link>
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <div className="console-well px-3.5 py-2">
              <p className="text-[var(--text-xs)] text-muted">Entries prepared</p>
              <p className="num text-[var(--text-lg)] font-medium text-ink">
                {(person.entriesPrepared ?? 0).toLocaleString()}
              </p>
            </div>
            <div className="console-well px-3.5 py-2">
              <p className="text-[var(--text-xs)] text-muted">Entries approved</p>
              <p className="num text-[var(--text-lg)] font-medium text-ink">
                {(person.entriesApproved ?? 0).toLocaleString()}
              </p>
            </div>
            {person.severity && (
              <div className="console-well px-3.5 py-2">
                <p className="text-[var(--text-xs)] text-muted">Severity</p>
                <div className="mt-1">
                  <SeverityMeter level={person.severity} />
                </div>
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Main 2-column Dossier grid */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* Left column: Evidence Chain */}
        <section
          aria-labelledby="evidence-chain-heading"
          className="console-panel p-5 xl:col-span-7"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 id="evidence-chain-heading">Evidence chain</h2>
              <p className="mt-0.5 text-[var(--text-xs)] text-muted">
                Unbroken path from person to signal to ledger entry to source document.
              </p>
            </div>
            {data.isFixtureData && <FixtureTag />}
          </div>

          <div className="audit-spine mt-5 space-y-4">
            {/* Node 1: Person (expandable in place) */}
            <div className="rounded-[var(--radius-pill)] border border-rule border-l-2 border-l-accent bg-paper-3 p-3.5">
              <button
                type="button"
                onClick={() => toggleNode("person")}
                aria-expanded={Boolean(expandedNodes.person)}
                className="flex w-full items-center justify-between gap-2 text-left"
              >
                <span className="flex items-center gap-2 text-[var(--text-sm)] font-medium text-ink">
                  {expandedNodes.person ? (
                    <ChevronDown className="h-4 w-4 text-muted" aria-hidden="true" />
                  ) : (
                    <ChevronRight className="h-4 w-4 text-muted" aria-hidden="true" />
                  )}
                  <User className="h-4 w-4 text-accent" aria-hidden="true" />
                  <span>{person.staffMatched ? person.name : "ID only"}</span>
                </span>
                <span className="measured text-[var(--text-xs)] text-muted">
                  {person.id}
                </span>
              </button>
              {expandedNodes.person && (
                <p className="mt-2 pl-6 text-[var(--text-xs)] text-ink-2">
                  {person.summary ??
                    `${(person.entriesPrepared ?? 0).toLocaleString()} ledger entries prepared and ${(person.entriesApproved ?? 0).toLocaleString()} approved in the downloaded practice ledger.`}
                </p>
              )}
              {expandedNodes.person && leadCase && (
                <div className="mt-2.5 space-y-1.5 pl-6">
                  <p className="text-[var(--text-xs)] text-muted">
                    Hypothesis {leadCase.hypothesisId}: {leadCase.act}
                    {leadCase.party ? ` x ${leadCase.party}` : ""}, {leadCase.status}, posterior{" "}
                    {Math.round(leadCase.probability * 100)}%, exposure{" "}
                    {leadCase.exposure.amount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}{" "}
                    over {leadCase.exposure.entryCount} entries
                    {(data.cases?.length ?? 0) > 1 ? ` (${(data.cases?.length ?? 1) - 1} more cases below)` : ""}
                  </p>
                  <ul className="flex flex-wrap gap-1.5" aria-label="Proof slots">
                    {leadCase.slots.map((slot) => (
                      <li
                        key={slot.slot}
                        title={`${slot.label}${slot.filled ? `: evidence ${slot.evidenceIds.join(", ")}` : ": empty"}`}
                        className={`inline-flex items-center gap-1 rounded-[var(--radius-chip)] border px-2 py-0.5 text-[var(--text-xs)] font-medium ${
                          slot.filled ? "border-ok bg-ok-soft text-ok" : "border-rule-2 bg-paper-3 text-muted"
                        }`}
                      >
                        {slot.filled && <Check className="h-3 w-3" aria-hidden="true" />}
                        <span>
                          {slot.slot} {slot.label}
                        </span>
                      </li>
                    ))}
                  </ul>
                  {leadCase.vetoes.length > 0 && (
                    <p className="text-[var(--text-xs)] text-ok">
                      Vetoed: {leadCase.vetoes.map((v) => `${v.kind ?? "veto"}${v.note ? ` (${v.note})` : ""}`).join("; ")}
                    </p>
                  )}
                </div>
              )}
            </div>

            {/* Node 2: Signals */}
            {signals.length === 0 ? (
              <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-3.5">
                <div className="flex items-start gap-2.5">
                  <Database className="mt-0.5 h-4 w-4 shrink-0 text-cool" aria-hidden="true" />
                  <div>
                    <p className="text-[var(--text-sm)] font-medium text-ink">
                      No engine signals connected
                    </p>
                    <p className="mt-1 text-[var(--text-xs)] text-ink-2">
                      Ledger activity below is real, but no fraud hypotheses have been scored for this person yet.
                    </p>
                  </div>
                </div>
              </div>
            ) : (
              signals.map((sig) => {
                const open = expandedNodes[sig.id] ?? true;
                return (
                  <div
                    key={sig.id}
                    className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-3.5"
                  >
                    <button
                      type="button"
                      onClick={() => toggleNode(sig.id)}
                      aria-expanded={open}
                      className="flex w-full flex-wrap items-center justify-between gap-2 text-left"
                    >
                      <span className="flex items-center gap-2 text-[var(--text-sm)] font-medium text-ink">
                        {open ? (
                          <ChevronDown className="h-4 w-4 text-muted" aria-hidden="true" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-muted" aria-hidden="true" />
                        )}
                        <span>{sig.label}</span>
                      </span>
                      <span className="flex items-center gap-2">
                        {sig.isFixture && <FixtureTag />}
                        <span className="measured text-[var(--text-xs)] text-ink-2">
                          LR {sig.weight}x
                        </span>
                      </span>
                    </button>
                    {open && (
                      <p className="mt-2 pl-6 text-[var(--text-xs)] text-ink-2">
                        {sig.explanation}
                      </p>
                    )}
                  </div>
                );
              })
            )}

            {/* Node 3: Ledger entries */}
            <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-3.5">
              <button
                type="button"
                onClick={() => toggleNode("entries")}
                aria-expanded={Boolean(expandedNodes.entries)}
                className="flex w-full items-center justify-between gap-2 text-left whitespace-nowrap"
              >
                <span className="flex items-center gap-2 text-[var(--text-sm)] font-medium text-ink">
                  {expandedNodes.entries ? (
                    <ChevronDown className="h-4 w-4 text-muted" aria-hidden="true" />
                  ) : (
                    <ChevronRight className="h-4 w-4 text-muted" aria-hidden="true" />
                  )}
                  <Hash className="h-4 w-4 text-cool" aria-hidden="true" />
                  <span>Entries</span>
                </span>
                <span className="measured text-[var(--text-xs)] text-muted">
                  {citedEntries.length}
                </span>
              </button>
              {expandedNodes.entries &&
                (citedEntries.length === 0 ? (
                  <p className="mt-2 pl-6 text-[var(--text-xs)] text-muted">
                    No ledger entries prepared or approved directly by this person.
                  </p>
                ) : (
                  <div className="mt-2.5 flex flex-wrap gap-2 pl-6">
                    {citedEntries.map((entryId) => (
                      <Link
                        key={entryId}
                        to={`/evidence?entry=${encodeURIComponent(entryId)}`}
                        className="citation-chip no-underline"
                      >
                        <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                        <span>{entryId}</span>
                      </Link>
                    ))}
                  </div>
                ))}
            </div>

            {/* Node 4: Documents */}
            {documents.length === 0 ? (
              <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-3.5">
                <div className="flex items-center gap-2 text-[var(--text-sm)] font-medium text-ink">
                  <FileText className="h-4 w-4 text-muted" aria-hidden="true" />
                  <span>No received PBC documents yet</span>
                </div>
                <p className="mt-1 text-[var(--text-xs)] text-muted">
                  Accusation sign-off requires at least one received document ID. Request documents via the Request Planner.
                </p>
              </div>
            ) : (
              documents.map((doc) => {
                const hasContradiction = doc.facts.some(
                  (f) => f.relation === "contradiction",
                );
                const open = expandedNodes[doc.id] ?? true;
                return (
                  <div
                    key={doc.id}
                    className={`rounded-[var(--radius-pill)] border p-3.5 ${
                      hasContradiction
                        ? "border-bad bg-bad-soft"
                        : "border-rule bg-paper-3"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => toggleNode(doc.id)}
                        aria-expanded={open}
                        className="inline-flex items-center gap-1.5 text-left"
                      >
                        {open ? (
                          <ChevronDown className="h-4 w-4 text-muted" aria-hidden="true" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-muted" aria-hidden="true" />
                        )}
                        <span className="measured text-[var(--text-xs)] font-medium text-ink">
                          {doc.id} ({doc.kind.toUpperCase()})
                        </span>
                      </button>
                      <div className="flex items-center gap-2">
                        {doc.isFixture && <FixtureTag />}
                        <span
                          className={`text-[var(--text-xs)] font-medium ${
                            hasContradiction ? "text-bad" : "text-cool"
                          }`}
                        >
                          {hasContradiction ? "Cited as evidence" : "Held record"}
                        </span>
                      </div>
                    </div>
                    {open && (
                      <div className="mt-2 space-y-2 pl-6">
                        <p className="measured break-all text-[var(--text-xs)] text-muted">
                          sha256:{doc.sha256}
                        </p>
                        <Link
                          to={`/evidence?entry=${encodeURIComponent(doc.entryNumber)}&doc=${encodeURIComponent(doc.id)}`}
                          className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] no-underline"
                        >
                          <FileText className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                          <span>Open in Evidence Viewer</span>
                        </Link>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </section>

        {/* Right column: Why not them? + Editable Reasoning Draft */}
        <div className="space-y-5 xl:col-span-5">
          {/* Why not them? */}
          <section className="console-panel p-5" aria-labelledby="why-not-them-heading">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 text-ok" aria-hidden="true" />
                <h2 id="why-not-them-heading">Why not them?</h2>
              </div>
              <span className="text-[var(--text-xs)] text-muted">
                Neighbouring colleagues on shared entries
              </span>
            </div>

            {whyNotThem.length === 0 ? (
              <p className="mt-3 text-[var(--text-xs)] text-muted">
                No co-appearing preparers or approvers recorded on this person’s ledger entries.
              </p>
            ) : (
              <ul className="mt-3.5 space-y-2.5">
                {whyNotThem.map((colleague) => (
                  <li
                    key={colleague.personId}
                    className="console-well p-3 space-y-1.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Link
                        to={`/people/${encodeURIComponent(colleague.personId)}`}
                        className="text-[var(--text-sm)] font-medium text-ink no-underline hover:text-accent"
                      >
                        {colleague.name}
                      </Link>
                      <span className="inline-flex items-center gap-1 text-[var(--text-xs)] text-ok">
                        <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        <span className="num">
                          {colleague.sharedEntries.toLocaleString()} shared
                        </span>
                      </span>
                    </div>
                    <p className="text-[var(--text-xs)] text-muted">
                      <span className="measured text-ink-2">{colleague.personId}</span>{" "}
                      {colleague.role}, {colleague.department}
                    </p>
                    {colleague.reasonNotBlamed && (
                      <p className="text-[var(--text-xs)] text-ink-2">
                        {colleague.reasonNotBlamed}
                      </p>
                    )}
                    {colleague.sampleEntry && (
                      <div className="pt-1">
                        <CitationChip
                          value={colleague.sampleEntry}
                          kind="entry"
                          onClick={() =>
                            setSelectedCitation(
                              `Shared entry ${colleague.sampleEntry} involving ${person.id} and ${colleague.personId}`,
                            )
                          }
                        />
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Editable Reasoning Draft */}
          <section className="console-panel p-5" aria-labelledby="reasoning-heading">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="reasoning-heading">Accusation reasoning draft</h2>
              <span
                className={`measured text-[var(--text-xs)] font-medium ${
                  charCount > MAX_REASONING
                    ? "text-bad"
                    : reasoningValid
                      ? "text-ok"
                      : "text-muted"
                }`}
              >
                {charCount.toLocaleString()} / {MAX_REASONING.toLocaleString()} chars
              </span>
            </div>
            <p className="mt-1 text-[var(--text-xs)] text-muted">
              Plain text (50 to 4,000 characters). Cite ledger Entry numbers, received document IDs, and why neighbouring colleagues are not blamed.
            </p>

            <label htmlFor="reasoning-textarea" className="visually-hidden">
              Accusation reasoning draft
            </label>
            <textarea
              id="reasoning-textarea"
              rows={6}
              value={draft}
              onChange={(e) => setReasoningDraft(person.id, e.target.value)}
              placeholder="State who is responsible, cite the supporting Entry numbers and received document IDs, explain why neighbouring preparers/approvers are cleared, and note alternative explanations checked..."
              className="console-input mt-3 min-h-[9rem] resize-y leading-relaxed"
            />

            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[var(--text-xs)]">
              <span
                className={
                  charCount > MAX_REASONING
                    ? "text-bad"
                    : reasoningValid
                      ? "text-ok"
                      : "text-muted"
                }
              >
                {charCount < MIN_REASONING
                  ? `Add ${MIN_REASONING - charCount} more characters to meet the 50-character minimum.`
                  : charCount > MAX_REASONING
                    ? `Exceeds maximum by ${charCount - MAX_REASONING} characters.`
                    : "Length requirement met (50 to 4,000 characters)."}
              </span>
              <button
                type="button"
                onClick={() => {
                  setConsideredInnocent(false);
                  setSignOffOpen(true);
                }}
                className="btn min-h-[2rem] px-3 text-[var(--text-xs)] whitespace-nowrap"
              >
                Open sign-off checklist
              </button>
            </div>
          </section>
        </div>
      </div>

      {/* Sign-off Dialog */}
      {signOffOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="signoff-dialog-title"
          className="fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
          style={{ background: "var(--color-scrim)" }}
        >
          <div className="overlay-surface w-full max-w-lg p-5">
            <h2 id="signoff-dialog-title" className="text-[var(--text-lg)] text-ink">
              Accusation sign-off checklist
            </h2>
            <p className="mt-1 text-[var(--text-xs)] text-muted">
              Every gate condition must pass before submitting an accusation.
            </p>

            {/* Evidence summary */}
            <div className="console-well mt-4 grid grid-cols-3 gap-3 p-3 text-[var(--text-xs)]">
              <div>
                <p className="text-muted">Person</p>
                <p className="mt-0.5 font-medium text-ink">
                  {person.staffMatched ? person.name : "ID only"}
                </p>
              </div>
              <div>
                <p className="text-muted">Cited entries</p>
                <p className="num mt-0.5 font-medium text-ink">{citedEntries.length}</p>
              </div>
              <div>
                <p className="text-muted">Held docs</p>
                <p className="num mt-0.5 font-medium text-ink">{citedDocs.length}</p>
              </div>
            </div>

            {/* Checklist items */}
            <ul className="mt-4 space-y-2 text-[var(--text-sm)]">
              {[
                ...(data.engineConnected
                  ? [
                      {
                        ok: checklist.engineGate,
                        label: `Engine proof gate: all five slots filled, no veto (proof ${person.proofSlotsFilled ?? 0}/5${person.nextEmptySlot ? `, next ${person.nextEmptySlot}` : ""})`,
                      },
                    ]
                  : []),
                {
                  ok: checklist.personIdentified,
                  label: `Person identified (${person.id})`,
                },
                {
                  ok: checklist.hasEntry,
                  label: "At least 1 ledger Entry number cited (1 to 100)",
                },
                {
                  ok: checklist.hasDocument,
                  label: "At least 1 received document ID cited (1 to 20)",
                },
                {
                  ok: checklist.reasoningValid,
                  label: `Reasoning between 50 and 4,000 characters (currently ${charCount})`,
                },
              ].map((item) => (
                <li
                  key={item.label}
                  className="flex items-center gap-2.5 text-[var(--text-sm)]"
                >
                  <span
                    className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-[var(--radius-chip)] border ${
                      item.ok
                        ? "border-ok bg-ok-soft text-ok"
                        : "border-rule-2 bg-paper-3 text-muted"
                    }`}
                    aria-hidden="true"
                  >
                    {item.ok && <Check className="h-3.5 w-3.5" />}
                  </span>
                  <span className={item.ok ? "text-ink" : "text-muted"}>
                    {item.label}
                  </span>
                </li>
              ))}
            </ul>

            {/* Innocent explanations deliberate check */}
            <label className="console-well mt-4 flex cursor-pointer items-start gap-2.5 p-3 text-[var(--text-sm)] text-ink">
              <input
                type="checkbox"
                checked={consideredInnocent}
                onChange={(e) => setConsideredInnocent(e.target.checked)}
                className="mt-1 h-4 w-4 shrink-0"
              />
              <span>
                I considered innocent explanations (honest mistakes, reversals, role duties) and verified neighbouring colleagues are not blamed.
              </span>
            </label>

            {/* Mode-accurate warning */}
            <div
              className={`mt-4 rounded-[var(--radius-pill)] border px-3 py-2 text-[var(--text-xs)] font-medium ${
                mode === "final-live"
                  ? "border-bad bg-bad-soft text-bad"
                  : mode === "practice-live"
                    ? "border-accent bg-accent-soft text-accent"
                    : "border-rule-2 bg-paper-3 text-ink-2"
              }`}
            >
              {mode === "fixture"
                ? "Fixture mode: confirming records a local dry-run only. Nothing is sent to the Cortea API."
                : mode === "final-live"
                  ? "Final-live mode: this accusation stands on the Final leaderboard until withdrawn. Wrong accusations cost points."
                  : "Practice-live mode: submits to the practice endpoint for instant feedback (does not count toward Final)."}
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setSignOffOpen(false)}
                className="btn"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={!canConfirm || submitPending}
                onClick={handleConfirmSignOff}
                className={`btn whitespace-nowrap ${
                  mode === "final-live" ? "btn-destructive" : "btn-primary"
                }`}
              >
                {mode === "fixture"
                  ? "Confirm dry-run (nothing sent)"
                  : mode === "final-live"
                    ? "Submit Final accusation"
                    : "Submit Practice accusation"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
