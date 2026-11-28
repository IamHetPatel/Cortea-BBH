import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, FileText, Hash, Link2, ShieldCheck, User } from "lucide-react";
import {
  SLOT_META,
  formatMoney,
  humanKind,
  isClearedVerdict,
  verdictLabel,
  type KgEdge,
  type KgNode,
  type KgSubgraph,
  type SlotId,
} from "@/api/engine";
import type { SourceDocumentTarget } from "@/components/SourceDocument";

const ORG_EDGES = new Set(["delegated_to", "reports_to"]);

const COLUMNS = [
  { key: "people", label: "Staff" },
  { key: "entries", label: "Ledger entries" },
  { key: "documents", label: "Documents" },
  { key: "links", label: "Accounts, addresses, names" },
  { key: "parties", label: "Counterparties" },
] as const;
type ColumnKey = (typeof COLUMNS)[number]["key"];

function columnOf(n: KgNode): ColumnKey {
  if (n.type === "person") return n.attrs?.staff ? "people" : "links";
  if (n.type === "entry") return "entries";
  if (n.type === "document") return "documents";
  if (n.type === "supplier" || n.type === "customer" || n.type === "payee") return "parties";
  return "links";
}

const COL_W = 212;
const NODE_W = 172;
const NODE_H = 40;
const ROW_H = 50;
const TOP = 40;
const PAD_X = 14;

function truncate(text: string, n: number): string {
  return text.length > n ? `${text.slice(0, n - 1)}…` : text;
}

function nodeTitle(n: KgNode): string {
  if (n.type === "document") return humanKind(String(n.attrs?.kind ?? "document"));
  return n.label;
}

function nodeSubtitle(n: KgNode): string {
  const a = n.attrs ?? {};
  if (n.type === "person") {
    if (a.staff) return `${n.id}${a.title ? ` · ${a.title}` : ""}`;
    return "named in a document";
  }
  if (n.type === "entry") return `${a.posting_date ?? ""} · ${formatMoney(Number(a.amount))}`;
  if (n.type === "document") return n.id;
  if (n.type === "account") return "bank account";
  if (n.type === "address") return "address";
  if (n.type === "registry_entity") return "registry record";
  return n.type;
}

function edgeVerb(type: string): string {
  return humanKind(type).toLowerCase();
}

interface EdgeGroup {
  key: string;
  src: string;
  dst: string;
  type: string;
  edges: KgEdge[];
  collision: boolean;
  evidence: boolean;
  inferred: boolean;
}

/**
 * The knowledge graph around a case or person (GET /api/kg): staff, entries, documents, accounts and
 * addresses, counterparties, in five columns. Collision edges (an account, address or name reached both
 * from staff and from a counterparty) are drawn in the contradiction colour. Clicking an edge shows its
 * provenance: the document, field and value it was read from.
 */
export function EntityGraph({
  data,
  onOpenDocument,
  showOrgEdges = false,
  showAll = false,
}: {
  data: KgSubgraph;
  onOpenDocument: (t: SourceDocumentTarget) => void;
  showOrgEdges?: boolean;
  showAll?: boolean;
}) {
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [hoverNode, setHoverNode] = useState<string | null>(null);

  const layout = useMemo(() => {
    const cap = showAll ? 80 : 12;
    const edgesAll = data.edges.filter((e) => showOrgEdges || !ORG_EDGES.has(e.type));
    const byId = new Map(data.nodes.map((n) => [n.id, n]));
    const degree = new Map<string, number>();
    const inCollision = new Set<string>();
    const onEvidence = new Set<string>();
    for (const e of edgesAll) {
      degree.set(e.src, (degree.get(e.src) ?? 0) + 1);
      degree.set(e.dst, (degree.get(e.dst) ?? 0) + 1);
      if (e.collision) {
        inCollision.add(e.src);
        inCollision.add(e.dst);
      }
      if (e.evidence) {
        onEvidence.add(e.src);
        onEvidence.add(e.dst);
      }
    }
    const priority = (n: KgNode) =>
      (n.suspect ? 1000 : 0) +
      (n.seed ? 200 : 0) +
      (inCollision.has(n.id) ? 120 : 0) +
      (onEvidence.has(n.id) ? 60 : 0) +
      (n.verdict ? 40 : 0) +
      (n.slots?.length ? 20 : 0) +
      (n.depth === 1 ? 10 : 0) +
      Math.min(degree.get(n.id) ?? 0, 9);

    // keep nodes with a visible edge, plus the case's own (seed, suspect, people with a verdict)
    const candidates = data.nodes.filter((n) => (degree.get(n.id) ?? 0) > 0 || n.seed || n.suspect || n.verdict);
    const columns: Record<ColumnKey, KgNode[]> = { people: [], entries: [], documents: [], links: [], parties: [] };
    for (const n of candidates) columns[columnOf(n)].push(n);
    const hidden: Record<ColumnKey, number> = { people: 0, entries: 0, documents: 0, links: 0, parties: 0 };
    for (const c of COLUMNS) {
      const list = columns[c.key].sort((a, b) => priority(b) - priority(a) || a.label.localeCompare(b.label));
      hidden[c.key] = Math.max(0, list.length - cap);
      columns[c.key] = list.slice(0, cap);
    }
    const visible = new Set(COLUMNS.flatMap((c) => columns[c.key].map((n) => n.id)));
    const edges = edgesAll.filter((e) => visible.has(e.src) && visible.has(e.dst));

    // barycentre ordering: two sweeps so linked nodes sit level with each other
    const pos = new Map<string, number>();
    const assign = () => {
      for (const c of COLUMNS) columns[c.key].forEach((n, i) => pos.set(n.id, i));
    };
    assign();
    const neighbours = new Map<string, string[]>();
    for (const e of edges) {
      neighbours.set(e.src, [...(neighbours.get(e.src) ?? []), e.dst]);
      neighbours.set(e.dst, [...(neighbours.get(e.dst) ?? []), e.src]);
    }
    for (let sweep = 0; sweep < 3; sweep += 1) {
      for (const c of COLUMNS) {
        const list = columns[c.key];
        const bary = new Map<string, number>();
        for (const n of list) {
          const ns = (neighbours.get(n.id) ?? []).filter((x) => columnOf(byId.get(x) as KgNode) !== c.key);
          bary.set(n.id, ns.length ? ns.reduce((s, x) => s + (pos.get(x) ?? 0), 0) / ns.length : (pos.get(n.id) ?? 0));
        }
        list.sort((a, b) => {
          if (a.suspect !== b.suspect) return a.suspect ? -1 : 1;
          return (bary.get(a.id) ?? 0) - (bary.get(b.id) ?? 0);
        });
        list.forEach((n, i) => pos.set(n.id, i));
      }
    }

    const maxRows = Math.max(1, ...COLUMNS.map((c) => columns[c.key].length));
    const height = TOP + maxRows * ROW_H + 24;
    const xy = new Map<string, { x: number; y: number; col: number }>();
    COLUMNS.forEach((c, ci) => {
      const list = columns[c.key];
      const offset = ((maxRows - list.length) * ROW_H) / 2;
      list.forEach((n, i) => {
        xy.set(n.id, { x: PAD_X + ci * COL_W, y: TOP + offset + i * ROW_H, col: ci });
      });
    });

    const groups = new Map<string, EdgeGroup>();
    for (const e of edges) {
      const key = `${e.src}|${e.dst}|${e.type}`;
      let g = groups.get(key);
      if (!g) {
        g = { key, src: e.src, dst: e.dst, type: e.type, edges: [], collision: false, evidence: false, inferred: false };
        groups.set(key, g);
      }
      g.edges.push(e);
      g.collision ||= e.collision;
      g.evidence ||= Boolean(e.evidence);
      g.inferred ||= e.inferred || e.source === "inferred";
    }

    return { columns, hidden, xy, height, groups: Array.from(groups.values()), byId, inCollision };
  }, [data, showOrgEdges, showAll]);

  const width = PAD_X * 2 + (COLUMNS.length - 1) * COL_W + NODE_W;
  const activeNode = hoverNode ?? selectedNode;
  const selGroup = layout.groups.find((g) => g.key === selectedEdge) ?? null;
  const selNode = selectedNode ? layout.byId.get(selectedNode) ?? null : null;

  function path(g: EdgeGroup): { d: string; mx: number; my: number } {
    const a = layout.xy.get(g.src)!;
    const b = layout.xy.get(g.dst)!;
    const ay = a.y + NODE_H / 2;
    const by = b.y + NODE_H / 2;
    if (a.col === b.col) {
      const x = a.x;
      const bulge = 34 + Math.abs(by - ay) * 0.12;
      return { d: `M ${x} ${ay} C ${x - bulge} ${ay}, ${x - bulge} ${by}, ${x} ${by}`, mx: x - bulge * 0.75, my: (ay + by) / 2 };
    }
    const [l, r, ly, ry] = a.col < b.col ? [a, b, ay, by] : [b, a, by, ay];
    const x1 = l.x + NODE_W;
    const x2 = r.x;
    const dx = Math.max(40, (x2 - x1) * 0.45);
    return { d: `M ${x1} ${ly} C ${x1 + dx} ${ly}, ${x2 - dx} ${ry}, ${x2} ${ry}`, mx: (x1 + x2) / 2, my: (ly + ry) / 2 };
  }

  const ordered = [...layout.groups].sort((a, b) => Number(a.collision) - Number(b.collision) || Number(a.evidence) - Number(b.evidence));

  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <section className="console-panel min-w-0 p-4" aria-label="Entity graph">
        <div className="overflow-x-auto">
          <svg
            viewBox={`0 0 ${width} ${layout.height}`}
            role="img"
            aria-label="Entity graph of the case"
            className="h-auto w-full min-w-[52rem]"
            onClick={() => {
              setSelectedEdge(null);
              setSelectedNode(null);
            }}
          >
            {COLUMNS.map((c, ci) => (
              <text
                key={c.key}
                x={PAD_X + ci * COL_W + NODE_W / 2}
                y={18}
                textAnchor="middle"
                fill="var(--color-muted)"
                fontSize="12"
                fontWeight="500"
                fontFamily="var(--font-body)"
              >
                {c.label}
                {layout.hidden[c.key] > 0 ? ` (+${layout.hidden[c.key]})` : ""}
              </text>
            ))}

            {ordered.map((g) => {
              const { d, mx, my } = path(g);
              const touches = activeNode ? g.src === activeNode || g.dst === activeNode : true;
              const selected = g.key === selectedEdge;
              const stroke = selected
                ? "var(--color-accent)"
                : g.collision
                  ? "var(--color-bad)"
                  : g.evidence
                    ? "var(--color-cool)"
                    : activeNode && touches
                      ? "var(--color-ink-2)"
                      : "var(--color-rule-2)";
              const w = selected ? 3 : g.collision ? 2.5 : g.evidence ? 2 : 1.25;
              return (
                <g key={g.key} opacity={touches || selected ? 1 : 0.18}>
                  <path
                    d={d}
                    fill="none"
                    stroke={stroke}
                    strokeWidth={w}
                    strokeDasharray={g.inferred ? "5 4" : g.type === "documented_by" ? "2 3" : undefined}
                  />
                  <path
                    d={d}
                    fill="none"
                    stroke="transparent"
                    strokeWidth={12}
                    className="cursor-pointer"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedNode(null);
                      setSelectedEdge(g.key);
                    }}
                  >
                    <title>
                      {`${layout.byId.get(g.src)?.label} ${edgeVerb(g.type)} ${layout.byId.get(g.dst)?.label}`}
                    </title>
                  </path>
                  {selected && (
                    <g pointerEvents="none">
                      <rect
                        x={mx - 44}
                        y={my - 9}
                        width={88}
                        height={18}
                        rx={4}
                        fill="var(--color-paper-2)"
                        stroke={stroke}
                        strokeWidth={1}
                      />
                      <text x={mx} y={my + 4} textAnchor="middle" fontSize="10.5" fill={stroke} fontFamily="var(--font-body)">
                        {truncate(edgeVerb(g.type), 16)}
                        {g.edges.length > 1 ? ` ×${g.edges.length}` : ""}
                      </text>
                    </g>
                  )}
                </g>
              );
            })}

            {COLUMNS.flatMap((c) =>
              layout.columns[c.key].map((n) => {
                const p = layout.xy.get(n.id)!;
                const collide = layout.inCollision.has(n.id) && n.type !== "person" && n.type !== "entry";
                const cleared = isClearedVerdict(n.verdict?.verdict);
                const fill = n.suspect
                  ? "var(--color-accent-soft)"
                  : collide
                    ? "var(--color-bad-soft)"
                    : n.type === "entry"
                      ? "var(--color-cool-soft)"
                      : n.type === "document"
                        ? "var(--color-paper-3)"
                        : "var(--color-paper-2)";
                const stroke = n.id === selectedNode
                  ? "var(--color-accent)"
                  : n.suspect
                    ? "var(--color-accent)"
                    : collide
                      ? "var(--color-bad)"
                      : cleared
                        ? "var(--color-ok)"
                        : n.type === "entry" || n.type === "document"
                          ? "var(--color-cool)"
                          : "var(--color-rule-2)";
                const dim = activeNode && activeNode !== n.id && !layout.groups.some((g) => (g.src === activeNode && g.dst === n.id) || (g.dst === activeNode && g.src === n.id));
                return (
                  <g
                    key={n.id}
                    className="cursor-pointer"
                    opacity={dim ? 0.35 : 1}
                    onMouseEnter={() => setHoverNode(n.id)}
                    onMouseLeave={() => setHoverNode(null)}
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedEdge(null);
                      setSelectedNode(n.id);
                    }}
                  >
                    <rect
                      x={p.x}
                      y={p.y}
                      width={NODE_W}
                      height={NODE_H}
                      rx={6}
                      fill={fill}
                      stroke={stroke}
                      strokeWidth={n.suspect || n.id === selectedNode || collide ? 1.75 : 1}
                    />
                    <text x={p.x + 9} y={p.y + 16} fontSize="12" fontWeight="500" fill="var(--color-ink)" fontFamily="var(--font-body)">
                      {truncate(nodeTitle(n), 23)}
                    </text>
                    <text x={p.x + 9} y={p.y + 31} fontSize="10" fill="var(--color-muted)" fontFamily="var(--font-mono)">
                      {truncate(n.suspect ? `suspect · ${n.id}` : n.verdict ? `${verdictLabel(n.verdict.verdict).toLowerCase()} · ${n.id}` : nodeSubtitle(n), 27)}
                    </text>
                    {n.slots && n.slots.length > 0 && (
                      <g pointerEvents="none">
                        <rect
                          x={p.x + NODE_W - 8 - n.slots.length * 19}
                          y={p.y - 7}
                          width={n.slots.length * 19 + 4}
                          height={13}
                          rx={3}
                          fill="var(--color-ok-soft)"
                          stroke="var(--color-ok)"
                          strokeWidth={0.75}
                        />
                        <text
                          x={p.x + NODE_W - 6 - (n.slots.length * 19) / 2}
                          y={p.y + 3}
                          textAnchor="middle"
                          fontSize="9"
                          fill="var(--color-ok)"
                          fontFamily="var(--font-mono)"
                        >
                          {n.slots.join(" ")}
                        </text>
                      </g>
                    )}
                    <title>{`${n.label} (${n.type})`}</title>
                  </g>
                );
              }),
            )}
          </svg>
        </div>
        <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-[var(--text-xs)] text-ink-2" aria-label="Legend">
          <li className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-6 bg-bad" aria-hidden="true" />
            <AlertTriangle className="h-3.5 w-3.5 text-bad" aria-hidden="true" /> Collision: staff and counterparty meet here
          </li>
          <li className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-6 bg-cool" aria-hidden="true" /> Cited by the case's evidence
          </li>
          <li className="flex items-center gap-1.5">
            <span className="inline-block h-0 w-6 border-t border-dashed border-rule-2" aria-hidden="true" /> Inferred or document link
          </li>
          <li className="flex items-center gap-1.5">
            <span className="inline-block h-3 w-4 rounded-[2px] border border-accent bg-accent-soft" aria-hidden="true" /> Suspect
          </li>
          <li className="flex items-center gap-1.5">
            <span className="inline-block h-3 w-4 rounded-[2px] border border-ok" aria-hidden="true" /> Did their job
          </li>
        </ul>
      </section>

      <section className="console-panel space-y-3 self-start p-5 xl:sticky xl:top-28" aria-label="Provenance" aria-live="polite">
        {selGroup ? (
          <EdgePanel group={selGroup} nodes={layout.byId} onOpenDocument={onOpenDocument} />
        ) : selNode ? (
          <NodePanel
            node={selNode}
            groups={layout.groups.filter((g) => g.src === selNode.id || g.dst === selNode.id)}
            nodes={layout.byId}
            onSelectEdge={(k) => {
              setSelectedNode(null);
              setSelectedEdge(k);
            }}
            onOpenDocument={onOpenDocument}
          />
        ) : (
          <div className="space-y-2 text-[var(--text-xs)] text-ink-2">
            <h2 className="text-[var(--text-md)]">Provenance</h2>
            <p>
              Click an edge to see where it was read: the document, the field and the value. Click a node for its record. Red edges are
              collisions; they are leads, never proof on their own.
            </p>
            <p className="text-muted">
              {layout.groups.length} links drawn, {layout.groups.filter((g) => g.collision).length} in a collision,{" "}
              {layout.groups.filter((g) => g.evidence).length} cited by the case.
            </p>
          </div>
        )}
      </section>
    </div>
  );
}

function SourceBadge({ source }: { source: string }) {
  const label = source === "doc" ? "Read from a document" : source === "free" ? "Ledger or records table" : "Inferred (lead only)";
  return (
    <span className="inline-flex items-center rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-1.5 py-0.5 text-[var(--text-xs)] text-ink-2">
      {label}
    </span>
  );
}

function EdgePanel({
  group,
  nodes,
  onOpenDocument,
}: {
  group: EdgeGroup;
  nodes: Map<string, KgNode>;
  onOpenDocument: (t: SourceDocumentTarget) => void;
}) {
  const src = nodes.get(group.src);
  const dst = nodes.get(group.dst);
  return (
    <div className="space-y-3">
      <div>
        <h2 className="text-[var(--text-md)]">
          {src?.label} <span className="text-muted">{edgeVerb(group.type)}</span> {dst?.label}
        </h2>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {group.collision && (
            <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-bad bg-bad-soft px-1.5 py-0.5 text-[var(--text-xs)] font-medium text-bad">
              <AlertTriangle className="h-3 w-3" aria-hidden="true" /> Collision
            </span>
          )}
          {group.evidence && (
            <span className="inline-flex items-center gap-1 rounded-[var(--radius-chip)] border border-cool bg-cool-soft px-1.5 py-0.5 text-[var(--text-xs)] font-medium text-cool">
              <Link2 className="h-3 w-3" aria-hidden="true" /> Cited by the case
            </span>
          )}
          {group.inferred && (
            <span className="inline-flex items-center rounded-[var(--radius-chip)] border border-rule-2 bg-paper-3 px-1.5 py-0.5 text-[var(--text-xs)] text-muted">
              Inferred
            </span>
          )}
        </div>
      </div>
      <p className="text-[var(--text-xs)] text-muted">
        Read {group.edges.length} {group.edges.length === 1 ? "time" : "times"}:
      </p>
      <ul className="space-y-2">
        {group.edges.slice(0, 8).map((e) => (
          <li key={e.id} className="console-well space-y-1.5 p-3 text-[var(--text-xs)]">
            <SourceBadge source={e.source} />
            {e.field_label && (
              <p className="text-ink-2">
                <span className="text-muted">{e.field_label}:</span>{" "}
                <span className="measured font-medium text-ink">{e.field_value || "(blank)"}</span>
              </p>
            )}
            <div className="flex flex-wrap items-center gap-1.5">
              {e.document_id && (
                <button
                  type="button"
                  className="citation-chip"
                  onClick={() =>
                    onOpenDocument({
                      documentId: e.document_id as string,
                      highlight: { label: e.field_label, value: e.field_value },
                      entryNumber: e.entry_number,
                      context: `${src?.label} ${edgeVerb(e.type)} ${dst?.label}`,
                    })
                  }
                >
                  <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span>{e.document_id}</span>
                </button>
              )}
              {e.entry_number && (
                <Link to={`/evidence?entry=${encodeURIComponent(e.entry_number)}`} className="citation-chip no-underline">
                  <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                  <span>{e.entry_number}</span>
                </Link>
              )}
            </div>
          </li>
        ))}
        {group.edges.length > 8 && <li className="text-[var(--text-xs)] text-muted">and {group.edges.length - 8} more</li>}
      </ul>
    </div>
  );
}

function NodePanel({
  node,
  groups,
  nodes,
  onSelectEdge,
  onOpenDocument,
}: {
  node: KgNode;
  groups: EdgeGroup[];
  nodes: Map<string, KgNode>;
  onSelectEdge: (key: string) => void;
  onOpenDocument: (t: SourceDocumentTarget) => void;
}) {
  const a = node.attrs ?? {};
  const facts: [string, string][] = [];
  for (const k of ["title", "department", "employee_no", "posting_date", "memo", "document_number", "kind", "filename", "category", "city"]) {
    if (a[k] != null && a[k] !== "") facts.push([humanKind(k), String(a[k])]);
  }
  if (a.amount != null) facts.push(["Amount", formatMoney(Number(a.amount))]);
  return (
    <div className="space-y-3">
      <div>
        <h2 className="flex items-center gap-1.5 text-[var(--text-md)]">
          {node.type === "person" && <User className="h-4 w-4 text-accent" aria-hidden="true" />}
          {node.type === "document" && <FileText className="h-4 w-4 text-cool" aria-hidden="true" />}
          {node.type === "entry" && <Hash className="h-4 w-4 text-cool" aria-hidden="true" />}
          <span>{nodeTitle(node)}</span>
        </h2>
        <p className="measured mt-0.5 text-[var(--text-xs)] text-muted">
          {node.id} · {node.type}
        </p>
      </div>
      {node.verdict && (
        <p className={`flex items-start gap-1.5 text-[var(--text-xs)] ${isClearedVerdict(node.verdict.verdict) ? "text-ok" : "text-ink-2"}`}>
          <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>
            {verdictLabel(node.verdict.verdict)} as {node.verdict.role}
            {node.verdict.reason ? `: ${node.verdict.reason}` : ""}
          </span>
        </p>
      )}
      {node.slots && node.slots.length > 0 && (
        <p className="text-[var(--text-xs)] text-ink-2">
          Fills {node.slots.map((s) => `${s} ${SLOT_META[s as SlotId]?.short ?? ""}`).join(", ")}
        </p>
      )}
      {facts.length > 0 && (
        <dl className="divide-y divide-rule rounded-[var(--radius-pill)] border border-rule text-[var(--text-xs)]">
          {facts.map(([k, v]) => (
            <div key={k} className="grid grid-cols-[7rem_minmax(0,1fr)] gap-2 px-3 py-1.5">
              <dt className="text-muted">{k}</dt>
              <dd className="break-words text-ink">{v}</dd>
            </div>
          ))}
        </dl>
      )}
      <div className="flex flex-wrap gap-2">
        {node.type === "person" && node.attrs?.staff ? (
          <Link to={`/people/${encodeURIComponent(node.id)}`} className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] no-underline">
            Open dossier
          </Link>
        ) : null}
        {node.type === "entry" && (
          <Link to={`/evidence?entry=${encodeURIComponent(node.id)}`} className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] no-underline">
            Open entry
          </Link>
        )}
        {node.type === "document" && (
          <button
            type="button"
            className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
            onClick={() => onOpenDocument({ documentId: node.id, context: nodeTitle(node) })}
          >
            Open document
          </button>
        )}
      </div>
      {groups.length > 0 && (
        <div className="space-y-1">
          <p className="text-[var(--text-xs)] font-medium text-muted">Links ({groups.length})</p>
          <ul className="space-y-1">
            {groups.slice(0, 12).map((g) => {
              const other = nodes.get(g.src === node.id ? g.dst : g.src);
              return (
                <li key={g.key}>
                  <button
                    type="button"
                    onClick={() => onSelectEdge(g.key)}
                    className={`w-full rounded-[var(--radius-chip)] px-2 py-1 text-left text-[var(--text-xs)] hover:bg-paper-3 ${g.collision ? "text-bad" : "text-ink-2"}`}
                  >
                    {g.src === node.id ? edgeVerb(g.type) : `${edgeVerb(g.type)} (from)`} {other ? nodeTitle(other) : ""}
                    {g.edges.length > 1 ? ` ×${g.edges.length}` : ""}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
