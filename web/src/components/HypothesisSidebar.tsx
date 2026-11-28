import { useState, type CSSProperties } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ChevronDown, ChevronRight, FileText, ShieldCheck, X } from "lucide-react";
import { engineApi } from "@/api/engine";
import { ProofSlots } from "@/components/ProofSlots";
import { useUiStore } from "@/store/uiStore";

export function HypothesisSidebar({
  hypothesisId,
  onClose,
}: {
  hypothesisId: number;
  onClose: () => void;
}) {
  const { openEntry, openAccusation } = useUiStore();
  const [tab, setTab] = useState<"evidence" | "graph">("evidence");
  const [peopleOpen, setPeopleOpen] = useState(true);

  const { data: hyp, isLoading, isError, error } = useQuery({
    queryKey: ["hypothesis-detail", hypothesisId],
    queryFn: () => engineApi.getHypothesis(hypothesisId),
  });

  const { data: graph } = useQuery({
    queryKey: ["hypothesis-graph", hypothesisId],
    queryFn: () => engineApi.getGraph(hypothesisId),
    enabled: tab === "graph",
  });

  const { data: kgData } = useQuery({
    queryKey: ["hypothesis-kg", hypothesisId],
    queryFn: () => engineApi.getKg(hypothesisId),
    enabled: tab === "graph",
  });

  if (isLoading) {
    return (
      <aside className="border-t border-rule bg-paper-2 p-6 space-y-4 lg:border-l lg:border-t-0">
        <div className="skeleton-block h-7 w-48" />
        <div className="skeleton-block h-40 w-full" />
      </aside>
    );
  }

  if (isError || !hyp) {
    return (
      <aside className="border-t border-rule bg-paper-2 p-6 space-y-3 lg:border-l lg:border-t-0">
        <div className="flex items-center justify-between">
          <p className="text-[var(--text-sm)] font-medium text-bad">Could not load case</p>
          <button type="button" onClick={onClose} className="btn min-h-[2rem] px-2" aria-label="Close sidebar">
            <X className="h-4 w-4" />
          </button>
        </div>
        <p className="text-[var(--text-xs)] text-ink-2">
          {error instanceof Error ? error.message : "Unknown error."}
        </p>
      </aside>
    );
  }

  const displayName = hyp.person?.name || hyp.party || `Hypothesis #${hyp.id}`;
  const displayId = hyp.person?.id || `H-${hyp.id}`;

  return (
    <aside
      key={hyp.id}
      aria-label="Case Dossier sidebar"
      className="ac-sidebar-enter flex flex-col justify-between border-t border-rule bg-paper-2 lg:min-h-[calc(100vh-6rem)] lg:border-l lg:border-t-0"
    >
      <div>
        {/* Header */}
        <div className="flex items-start justify-between gap-2 px-6 pt-5 pb-3">
          <div className="min-w-0">
            <h2 className="text-[var(--text-lg)] font-medium text-ink truncate">
              {displayName}
            </h2>
            <p className="measured mt-0.5 text-[var(--text-xs)] text-muted">
              {displayId}
              {hyp.person?.title ? ` / ${hyp.person.title}` : ""}
            </p>
            <div className="mt-2.5 flex flex-wrap items-center gap-3">
              <ProofSlots slots={hyp.slots} vetoes={hyp.vetoes} />
              <span className="measured text-[var(--text-xs)] text-muted">
                {hyp.score_db.toFixed(1)} dB ({Math.round(hyp.probability * 100)}%)
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="btn min-h-[2rem] px-2 shrink-0"
            aria-label="Close dossier sidebar"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="flex items-center gap-5 border-b border-rule px-6">
          <button
            type="button"
            onClick={() => setTab("evidence")}
            className={`relative min-h-[2.5rem] whitespace-nowrap py-2 text-[var(--text-xs)] font-medium ${
              tab === "evidence" ? "text-ink" : "text-muted hover:text-ink"
            }`}
          >
            Evidence ({hyp.evidence.length})
            {tab === "evidence" && (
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
            Case graph
            {tab === "graph" && (
              <span className="absolute inset-x-0 bottom-0 h-0.5 bg-ink" />
            )}
          </button>
        </div>

        {/* Tab body */}
        <div className="px-6 py-5 space-y-5">
          {tab === "evidence" ? (
            <>
              <div className="flex items-center justify-between text-[var(--text-xs)]">
                <span className="font-medium text-ink">
                  {hyp.act}{hyp.party ? ` / ${hyp.party}` : ""}
                </span>
                <span className="measured text-muted">
                  Next: {hyp.next_empty_slot ?? "ready"}
                </span>
              </div>

              {/* Vertical evidence spine */}
              <div className="relative space-y-4 pl-5">
                <span
                  className="ac-spine-line absolute left-[5px] top-2 bottom-2 w-px bg-rule-2"
                  aria-hidden="true"
                />

                {hyp.evidence.map((row, idx) => {
                  const hasCitation = Boolean(row.entry_number || row.document_id);
                  return (
                    <div key={row.id} className="relative space-y-1">
                      <span
                        className={`ac-chain-node absolute -left-5 top-1.5 h-2.5 w-2.5 rounded-full ${
                          row.fills_slot ? "bg-ok" : "bg-ink"
                        }`}
                        style={{ "--node-idx": Math.min(idx, 6) } as CSSProperties}
                        aria-hidden="true"
                      />
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[var(--text-xs)] font-medium text-ink">
                          {row.kind.replace(/_/g, " ")}
                        </span>
                        <span className="measured text-[var(--text-xs)] text-muted">
                          {row.fills_slot ?? row.slot} ({row.counted_db > 0 ? `+${row.counted_db}` : row.counted_db} dB)
                        </span>
                      </div>
                      {(row.note || row.field_label) && (
                        <p className="text-[var(--text-xs)] text-ink-2 leading-relaxed">
                          {row.field_label
                            ? `${row.field_label}: ${row.field_value ?? ""}`
                            : row.note}
                        </p>
                      )}
                      <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                        {row.entry_number && (
                          <button
                            type="button"
                            onClick={() => openEntry(row.entry_number!, row.document_id)}
                            className="citation-chip"
                          >
                            <span>{row.entry_number}</span>
                          </button>
                        )}
                        {row.document_id && (
                          <button
                            type="button"
                            onClick={() => openEntry(row.entry_number ?? "", row.document_id)}
                            className="inline-flex min-h-[2rem] items-center gap-1 rounded-[var(--radius-chip)] border border-rule bg-paper px-2 py-0.5 text-[var(--text-xs)] text-cool hover:border-cool"
                          >
                            <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                            <span className="measured">{row.document_id.slice(0, 14)}…</span>
                          </button>
                        )}
                        {!hasCitation && (
                          <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] bg-bad-soft px-2 py-0.5 text-[var(--text-xs)] text-bad">
                            <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
                            <span>No citation</span>
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* People around them ("Why not them?") */}
              <div className="border-t border-rule pt-4">
                <button
                  type="button"
                  onClick={() => setPeopleOpen(!peopleOpen)}
                  aria-expanded={peopleOpen}
                  className="flex min-h-[2rem] w-full items-center justify-between gap-2 text-left text-[var(--text-xs)] font-medium text-ok"
                >
                  <span className="inline-flex items-center gap-1.5">
                    <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>People around them ({hyp.role_records.length})</span>
                  </span>
                  {peopleOpen ? (
                    <ChevronDown className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
                  )}
                </button>
                <div className="ac-disclosure" data-open={peopleOpen}>
                  <div className="ac-disclosure__inner">
                    <div className="ac-disclosure__content pt-2 space-y-2">
                      {hyp.role_records.length === 0 ? (
                        <p className="text-[var(--text-xs)] text-muted">
                          No cleared colleagues recorded yet. Role records populate once supporting documents are parsed.
                        </p>
                      ) : (
                        hyp.role_records.map((rr, idx) => (
                          <div
                            key={`${rr.person?.id ?? idx}-${rr.role_on_case}`}
                            className="rounded-[var(--radius-chip)] border border-rule bg-paper p-2.5 text-[var(--text-xs)]"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium text-ink">
                                {rr.person?.name ?? rr.person?.id ?? "Unknown"}
                              </span>
                              <span className="measured text-ok">
                                {rr.verdict.replace(/_/g, " ")}
                              </span>
                            </div>
                            <p className="mt-0.5 text-ink-2">
                              {rr.reason || rr.role_on_case}
                            </p>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </>
          ) : (
            <div className="space-y-3">
              {kgData?.collisions && kgData.collisions.length > 0 && (
                <div className="rounded-[var(--radius-chip)] border border-bad/40 bg-bad-soft p-3 space-y-1.5 text-[var(--text-xs)]">
                  <p className="font-medium text-bad">
                    Knowledge graph collision ({kgData.collisions.length})
                  </p>
                  {kgData.collisions.map((c, idx) => (
                    <p key={idx} className="text-ink leading-relaxed">
                      {c.summary}
                    </p>
                  ))}
                </div>
              )}
              {!graph || graph.nodes.length === 0 ? (
                <p className="text-[var(--text-xs)] text-muted">
                  No graph nodes available for this hypothesis yet.
                </p>
              ) : (
                <div className="space-y-2.5">
                  <p className="text-[var(--text-xs)] text-muted">
                    {graph.nodes.length} nodes, {graph.edges.length} edges
                  </p>
                  <div className="space-y-1.5">
                    {graph.nodes.map((node) => (
                      <div
                        key={node.id}
                        className="flex items-center justify-between gap-2 rounded-[var(--radius-chip)] border border-rule bg-paper px-3 py-2 text-[var(--text-xs)]"
                      >
                        <div className="min-w-0">
                          <p className="truncate font-medium text-ink">{node.label}</p>
                          <p className="measured text-muted">{node.type}</p>
                        </div>
                        {node.suspect && (
                          <span className="rounded-[var(--radius-chip)] bg-accent-soft px-2 py-0.5 font-medium text-accent">
                            Focus
                          </span>
                        )}
                        {node.verdict && (
                          <span className="rounded-[var(--radius-chip)] bg-ok-soft px-2 py-0.5 font-medium text-ok">
                            {node.verdict.replace(/_/g, " ")}
                          </span>
                        )}
                        {node.type === "entry" && (
                          <button
                            type="button"
                            onClick={() => openEntry(node.ref)}
                            className="citation-chip"
                          >
                            <span>Open</span>
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Pinned footer */}
      <div className="border-t border-rule bg-paper-2 px-6 py-4 space-y-2">
        <button
          type="button"
          onClick={() => openAccusation(hyp.id)}
          className="btn btn-primary w-full whitespace-nowrap"
        >
          <span>Prepare accusation</span>
        </button>
        <p className="text-center text-[var(--text-xs)] text-muted">
          Status: {hyp.status} {hyp.next_empty_slot ? `(needs ${hyp.next_empty_slot})` : "(all 5 slots filled)"}
        </p>
      </div>
    </aside>
  );
}
