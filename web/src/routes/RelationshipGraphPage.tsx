import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Presentation } from "lucide-react";
import { getAdapter } from "@/api/client";
import { engineApi, useEngineHealth, useHypotheses } from "@/api/engine";
import { EntityGraph } from "@/components/EntityGraph";
import { SourceDocumentDialog, type SourceDocumentTarget } from "@/components/SourceDocument";
import { useWorkspaceStore } from "@/store/workspaceStore";

export function RelationshipGraphPage() {
  const { isSuccess, isLoading } = useEngineHealth();
  if (isLoading) {
    return (
      <div className="console-panel p-6" aria-busy="true">
        <div className="skeleton-block h-72 w-full" />
      </div>
    );
  }
  return isSuccess ? <KnowledgeGraphView /> : <LedgerCoOccurrenceView />;
}

/** Live engine: the knowledge graph around one case or person (GET /api/kg). */
function KnowledgeGraphView() {
  const [params, setParams] = useSearchParams();
  const caseParam = params.get("case");
  const personParam = params.get("person") ?? "";
  const hops = Math.min(3, Math.max(1, Number(params.get("hops") ?? 2) || 2));
  const [showOrg, setShowOrg] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [doc, setDoc] = useState<SourceDocumentTarget | null>(null);

  const { data: list } = useHypotheses(undefined, 200);
  const cases = useMemo(() => {
    const rows = (list?.hypotheses ?? []).filter((h) => h.person?.name);
    const weight = (s: string) => (s === "accusable" ? 0 : s === "accused" ? 1 : s === "open" ? 2 : 3);
    return rows.sort((a, b) => weight(a.status) - weight(b.status) || (a.rank ?? 0) - (b.rank ?? 0)).slice(0, 60);
  }, [list]);

  const caseId = caseParam ? Number(caseParam) : personParam ? null : (cases[0]?.id ?? null);
  const current = cases.find((c) => c.id === caseId) ?? null;

  const { data, isLoading, error } = useQuery({
    queryKey: ["api", "kg", caseId, personParam, hops],
    queryFn: () => engineApi.kg(caseId != null ? { hypothesis: caseId, hops } : { person: personParam, hops }),
    enabled: caseId != null || Boolean(personParam),
  });
  const suspect = data?.hypothesis?.person_id ?? (personParam || null);
  const { data: collisions } = useQuery({
    queryKey: ["api", "kg-collisions", suspect],
    queryFn: () => engineApi.collisions(suspect ?? undefined, 5),
    enabled: Boolean(suspect),
  });

  function setParam(next: Record<string, string | null>) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v == null || v === "") p.delete(k);
      else p.set(k, v);
    }
    setParams(p, { replace: true });
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-4">
        <div className="min-w-0 max-w-[44rem]">
          <h1>Entity graph</h1>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            People, ledger entries, documents, accounts, addresses and counterparties around one case, from the engine's knowledge graph.
            Every edge carries the document, field and value it was read from.
          </p>
        </div>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <label htmlFor="kg-case" className="visually-hidden">
            Case
          </label>
          <select
            id="kg-case"
            value={caseId ?? ""}
            onChange={(e) => setParam({ case: e.target.value, person: null })}
            className="console-input w-full sm:w-80"
          >
            {caseId == null && <option value="">Person {personParam}</option>}
            {cases.map((c) => (
              <option key={c.id} value={c.id}>
                Case {c.id}: {c.person?.name}
                {c.party ? ` × ${c.party}` : ` (${c.act})`} · {c.status}
              </option>
            ))}
          </select>
          <label htmlFor="kg-hops" className="visually-hidden">
            Hops
          </label>
          <select id="kg-hops" value={hops} onChange={(e) => setParam({ hops: e.target.value })} className="console-input w-28">
            <option value={1}>1 hop</option>
            <option value={2}>2 hops</option>
            <option value={3}>3 hops</option>
          </select>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-4 text-[var(--text-xs)] text-ink-2">
          <label className="flex cursor-pointer items-center gap-2">
            <input type="checkbox" checked={showOrg} onChange={(e) => setShowOrg(e.target.checked)} className="h-4 w-4" />
            <span>Show org chart links (reports to, delegated to)</span>
          </label>
          <label className="flex cursor-pointer items-center gap-2">
            <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} className="h-4 w-4" />
            <span>Show every node (default: the 12 most relevant per column)</span>
          </label>
        </div>
        {current && (
          <Link to={`/present?case=${current.id}`} className="btn min-h-[2rem] px-3 text-[var(--text-xs)] no-underline">
            <Presentation className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Present case {current.id}</span>
          </Link>
        )}
      </div>

      {(collisions?.collisions?.length ?? 0) > 0 && (
        <div className="console-well space-y-1.5 p-3.5 text-[var(--text-xs)]">
          <p className="flex items-center gap-1.5 font-medium text-bad">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              {collisions!.count} {collisions!.count === 1 ? "collision" : "collisions"} for this person
            </span>
          </p>
          {collisions!.collisions.slice(0, 3).map((c) => (
            <p key={`${c.key.id}-${c.kind}`} className="text-ink-2">
              <span className="measured font-medium text-ink">{c.key.label}</span> ({c.key.type}, from {c.strength === "doc" ? "documents" : "inferred links"}):{" "}
              {c.summary}
            </p>
          ))}
        </div>
      )}

      {isLoading && <div className="skeleton-block h-96 w-full" aria-busy="true" />}
      {error instanceof Error && (
        <p role="alert" className="console-panel border-bad p-4 text-[var(--text-sm)] text-bad">
          {error.message}
        </p>
      )}
      {data && <EntityGraph data={data} onOpenDocument={setDoc} showOrgEdges={showOrg} showAll={showAll} />}
      {data?.truncated && (
        <p className="text-[var(--text-xs)] text-muted">The engine capped this neighbourhood at {data.max_nodes} nodes; lower the hops to see it whole.</p>
      )}

      <SourceDocumentDialog target={doc} onClose={() => setDoc(null)} />
    </div>
  );
}

/** Fixture mode, or no engine: preparer-to-approver co-occurrence from the downloaded practice ledger. */
function LedgerCoOccurrenceView() {
  const navigate = useNavigate();
  const { mode } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [focusId, setFocusId] = useState("p-00262");

  const { data, isLoading } = useQuery({
    queryKey: ["people-graph", mode, dataset],
    queryFn: () => adapter.getPeopleDirectory(dataset, { includeSampleFixture: false }),
  });

  const activePeople = useMemo(
    () =>
      (data?.people ?? []).filter(
        (p) => (p.coActors?.length ?? 0) > 0,
      ),
    [data],
  );

  const centerPerson = useMemo(() => {
    if (!activePeople.length) return null;
    return activePeople.find((p) => p.id === focusId) ?? activePeople[0];
  }, [activePeople, focusId]);

  if (isLoading || !centerPerson) {
    return (
      <div className="console-panel p-6" aria-busy="true">
        <div className="skeleton-block h-72 w-full" />
      </div>
    );
  }

  const neighbours = (centerPerson.coActors ?? []).slice(0, 6);
  const cx = 360;
  const cy = 200;
  const radius = 140;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-4">
        <div className="min-w-0">
          <h1>Relationship Graph</h1>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            Real preparer-to-approver co-occurrence subgraph from the downloaded practice ledger. Click any edge to open its shared ledger entry.
          </p>
        </div>

        <div className="w-full sm:w-72">
          <label htmlFor="graph-person-select" className="visually-hidden">
            Focus person subgraph
          </label>
          <select
            id="graph-person-select"
            value={centerPerson.id}
            onChange={(e) => setFocusId(e.target.value)}
            className="console-input"
          >
            {activePeople.slice(0, 40).map((p) => (
              <option key={p.id} value={p.id}>
                {p.staffMatched ? p.name : "ID only"} ({p.id})
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* SVG Subgraph */}
        <section
          className="console-panel p-5 xl:col-span-8"
          aria-label="Person relationship subgraph"
        >
          <div className="overflow-x-auto">
            <svg
              viewBox="0 0 720 400"
              role="img"
              aria-label={`Co-occurrence graph centred on ${centerPerson.name}`}
              className="h-auto w-full min-w-[32rem]"
            >
              {neighbours.map((nb, idx) => {
                const angle = (idx / Math.max(1, neighbours.length)) * Math.PI * 2 - Math.PI / 2;
                const nx = cx + Math.cos(angle) * radius * 1.45;
                const ny = cy + Math.sin(angle) * radius;
                const mx = (cx + nx) / 2;
                const my = (cy + ny) / 2;

                return (
                  <g key={nb.personId}>
                    <line
                      x1={cx}
                      y1={cy}
                      x2={nx}
                      y2={ny}
                      stroke="var(--color-rule-2)"
                      strokeWidth="2"
                      className="cursor-pointer"
                      onClick={() => {
                        if (nb.sampleEntry) {
                          navigate(`/evidence?entry=${encodeURIComponent(nb.sampleEntry)}`);
                        }
                      }}
                    />
                    <g
                      className="cursor-pointer"
                      onClick={() => {
                        if (nb.sampleEntry) {
                          navigate(`/evidence?entry=${encodeURIComponent(nb.sampleEntry)}`);
                        }
                      }}
                    >
                      <rect
                        x={mx - 44}
                        y={my - 12}
                        width="88"
                        height="24"
                        rx="4"
                        fill="var(--color-cool-soft)"
                        stroke="var(--color-cool)"
                        strokeWidth="1"
                      />
                      <text
                        x={mx}
                        y={my + 4}
                        textAnchor="middle"
                        fill="var(--color-cool)"
                        fontSize="11"
                        fontFamily="var(--font-mono)"
                      >
                        {nb.sharedEntries} shared
                      </text>
                    </g>

                    <g
                      className="cursor-pointer"
                      onClick={() => setFocusId(nb.personId)}
                    >
                      <rect
                        x={nx - 76}
                        y={ny - 24}
                        width="152"
                        height="48"
                        rx="6"
                        fill="var(--color-paper-3)"
                        stroke="var(--color-rule-2)"
                        strokeWidth="1"
                      />
                      <text
                        x={nx}
                        y={ny - 4}
                        textAnchor="middle"
                        fill="var(--color-ink)"
                        fontSize="12"
                        fontWeight="500"
                        fontFamily="var(--font-body)"
                      >
                        {nb.name.length > 18 ? `${nb.name.slice(0, 17)}…` : nb.name}
                      </text>
                      <text
                        x={nx}
                        y={ny + 14}
                        textAnchor="middle"
                        fill="var(--color-muted)"
                        fontSize="11"
                        fontFamily="var(--font-mono)"
                      >
                        {nb.personId}
                      </text>
                    </g>
                  </g>
                );
              })}

              {/* Center node */}
              <g>
                <rect
                  x={cx - 88}
                  y={cy - 28}
                  width="176"
                  height="56"
                  rx="8"
                  fill="var(--color-accent-soft)"
                  stroke="var(--color-accent)"
                  strokeWidth="1.5"
                />
                <text
                  x={cx}
                  y={cy - 5}
                  textAnchor="middle"
                  fill="var(--color-ink)"
                  fontSize="13"
                  fontWeight="500"
                  fontFamily="var(--font-body)"
                >
                  {centerPerson.staffMatched ? centerPerson.name : "ID only"}
                </text>
                <text
                  x={cx}
                  y={cy + 15}
                  textAnchor="middle"
                  fill="var(--color-accent)"
                  fontSize="11"
                  fontFamily="var(--font-mono)"
                >
                  {centerPerson.id}
                </text>
              </g>
            </svg>
          </div>
        </section>

        {/* Edge inspector list */}
        <section className="console-panel p-5 space-y-3 xl:col-span-4" aria-label="Connected edges">
          <h2>Connected edges</h2>
          <p className="text-[var(--text-xs)] text-muted">
            Select a link to inspect the cited ledger entry or open the colleague’s dossier.
          </p>
          <ul className="space-y-2">
            {neighbours.map((nb) => (
              <li key={nb.personId} className="console-well p-3 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <Link
                    to={`/people/${encodeURIComponent(nb.personId)}`}
                    className="text-[var(--text-sm)] font-medium text-ink no-underline hover:text-accent"
                  >
                    {nb.name}
                  </Link>
                  <span className="num text-[var(--text-xs)] text-cool">
                    {nb.sharedEntries} entries
                  </span>
                </div>
                <p className="text-[var(--text-xs)] text-muted">
                  {nb.role}, {nb.department}
                </p>
                {nb.sampleEntry && (
                  <Link
                    to={`/evidence?entry=${encodeURIComponent(nb.sampleEntry)}`}
                    className="citation-chip no-underline"
                  >
                    <span>{nb.sampleEntry}</span>
                  </Link>
                )}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
