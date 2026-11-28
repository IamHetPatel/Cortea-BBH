import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { getAdapter } from "@/api/client";
import { useWorkspaceStore } from "@/store/workspaceStore";

export function RelationshipGraphPage() {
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
