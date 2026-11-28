import { useCallback, useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Check,
  CircleDashed,
  FileText,
  Gavel,
  Hash,
  Quote,
  ShieldCheck,
  X,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import {
  SLOT_IDS,
  SLOT_META,
  citedOf,
  engineApi,
  formatMoney,
  groupRoleRecords,
  humanKind,
  isClearedVerdict,
  slotRows,
  useEngineHealth,
  useHypotheses,
  useHypothesis,
  type ApiEvidenceRow,
  type ApiHypothesisDetail,
  type KgCollision,
  type SlotId,
} from "@/api/engine";
import { PersonOnCaseCard, VerdictBadge } from "@/components/PeopleOnCase";
import {
  SourceDocumentDialog,
  SourceDocumentView,
  type FieldHighlight,
  type SourceDocumentTarget,
} from "@/components/SourceDocument";
import { InnocenceList } from "@/components/VerdictStrip";

type Step =
  | { kind: "conclusion"; label: string }
  | { kind: "slot"; slot: SlotId; label: string }
  | { kind: "people"; label: string }
  | { kind: "accusation"; label: string };

const STEPS: Step[] = [
  { kind: "conclusion", label: "Conclusion" },
  ...SLOT_IDS.map((slot) => ({ kind: "slot" as const, slot, label: SLOT_META[slot].short })),
  { kind: "people", label: "Who else" },
  { kind: "accusation", label: "Accusation" },
];

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

/**
 * Guided conclusion-to-source walkthrough of one accusable case: the person and the exposure, then each
 * proof slot with its quoted document field beside the original document, then who else was checked.
 * Keyboard: right / left (or space, page down / page up), Home, End, 1 to 8, Esc to leave. Read-only.
 */
export function PresentationPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { data: health, error: healthError, isLoading: healthLoading } = useEngineHealth();
  const { data: accusable } = useHypotheses("accusable", 50);

  const caseParam = params.get("case");
  const caseId = caseParam ? Number(caseParam) : (accusable?.hypotheses[0]?.id ?? null);
  const step = Math.min(STEPS.length - 1, Math.max(0, Number(params.get("step") ?? 0) || 0));

  const { data: h, isLoading: caseLoading, error: caseError } = useHypothesis(caseId);
  const dataset = health?.dataset ?? "practice";
  const personId = h?.person?.id ?? null;
  const { data: dossier } = useQuery({
    queryKey: ["present-dossier", dataset, personId],
    queryFn: () => getAdapter(dataset === "final" ? "final-live" : "practice-live").getPersonDossier(dataset, personId as string),
    enabled: Boolean(personId && h?.person?.name),
  });

  const go = useCallback(
    (next: number, nextCase?: number) => {
      const p = new URLSearchParams(params);
      p.set("step", String(Math.min(STEPS.length - 1, Math.max(0, next))));
      if (nextCase != null) p.set("case", String(nextCase));
      else if (caseId != null) p.set("case", String(caseId));
      setParams(p, { replace: true });
    },
    [params, setParams, caseId],
  );

  const exit = useCallback(() => {
    navigate(personId ? `/people/${encodeURIComponent(personId)}` : "/");
  }, [navigate, personId]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (isTyping(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.querySelector('[role="dialog"]')) return; // a document is open over the slide: it owns the keys
      if (e.key === "ArrowRight" || e.key === "PageDown" || e.key === " " || e.key === "j") {
        e.preventDefault();
        go(step + 1);
      } else if (e.key === "ArrowLeft" || e.key === "PageUp" || e.key === "k") {
        e.preventDefault();
        go(step - 1);
      } else if (e.key === "Home") {
        e.preventDefault();
        go(0);
      } else if (e.key === "End") {
        e.preventDefault();
        go(STEPS.length - 1);
      } else if (e.key === "Escape") {
        exit();
      } else if (/^[1-9]$/.test(e.key) && Number(e.key) <= STEPS.length) {
        go(Number(e.key) - 1);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, step, exit]);

  const leadCase = dossier?.cases?.find((c) => c.hypothesisId === caseId) ?? null;
  const cited = useMemo(() => (h ? citedOf(h) : null), [h]);
  const entries = leadCase?.citedEntries ?? cited?.entries ?? [];
  const documents = leadCase?.citedDocuments ?? cited?.documents ?? [];
  const current = STEPS[step];

  return (
    <div className="audit-canvas flex min-h-screen flex-col text-ink">
      <header className="sticky top-0 z-[var(--z-sticky-nav)] border-b border-rule bg-paper-2">
        <div className="mx-auto flex max-w-[110rem] flex-wrap items-center justify-between gap-3 px-6 py-3">
          <div className="flex min-w-0 items-center gap-4">
            <Link to="/" className="editorial-serif shrink-0 text-[1.35rem] leading-none text-ink no-underline">
              Audit Clue
            </Link>
            <span className="hidden text-[var(--text-sm)] text-muted md:inline">Conclusion to source</span>
          </div>
          <nav aria-label="Walkthrough steps" className="order-3 w-full overflow-x-auto lg:order-none lg:w-auto">
            <ol className="flex items-center gap-1">
              {STEPS.map((s, i) => {
                const filled = s.kind === "slot" && h ? h.slots[s.slot] : null;
                return (
                  <li key={s.label}>
                    <button
                      type="button"
                      onClick={() => go(i)}
                      aria-current={i === step ? "step" : undefined}
                      className={`inline-flex min-h-[2rem] items-center gap-1.5 whitespace-nowrap rounded-[var(--radius-chip)] px-2.5 py-1 text-[var(--text-xs)] font-medium ${
                        i === step ? "bg-ink text-paper-2" : i < step ? "text-ink hover:bg-paper-3" : "text-muted hover:bg-paper-3 hover:text-ink"
                      }`}
                    >
                      <span className="measured">{i + 1}</span>
                      {filled === true && <Check className="h-3 w-3" aria-hidden="true" />}
                      {filled === false && <CircleDashed className="h-3 w-3" aria-hidden="true" />}
                      <span>{s.label}</span>
                    </button>
                  </li>
                );
              })}
            </ol>
          </nav>
          <div className="flex items-center gap-2">
            {(accusable?.hypotheses.length ?? 0) > 0 && (
              <>
                <label htmlFor="present-case" className="visually-hidden">
                  Case to present
                </label>
                <select
                  id="present-case"
                  value={caseId ?? ""}
                  onChange={(e) => go(0, Number(e.target.value))}
                  className="console-input min-h-[2rem] w-60 py-1 text-[var(--text-xs)]"
                >
                  {caseId != null && !accusable?.hypotheses.some((x) => x.id === caseId) && (
                    <option value={caseId}>Case {caseId}</option>
                  )}
                  {accusable?.hypotheses.map((x) => (
                    <option key={x.id} value={x.id}>
                      Case {x.id}: {x.person?.name}
                      {x.party ? ` × ${x.party}` : ` (${x.act})`}
                    </option>
                  ))}
                </select>
              </>
            )}
            <button type="button" onClick={exit} className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]" aria-label="Leave presentation (Esc)">
              <X className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Esc</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[110rem] flex-1 px-6 py-8">
        {healthLoading || (caseLoading && caseId != null) ? (
          <div className="space-y-4" aria-busy="true">
            <div className="skeleton-block h-12 w-96" />
            <div className="skeleton-block h-[60vh] w-full" />
          </div>
        ) : healthError ? (
          <Notice title="The engine is not running">
            Start it read-only with <span className="measured">python3 -m engine.api practice --port 8800</span>, then reload. This page reads
            the engine only; it never requests documents or files accusations.
          </Notice>
        ) : caseId == null ? (
          <Notice title="No accusable case yet">
            The engine has no case with all five proof slots filled and no veto. Open a case from People with{" "}
            <span className="measured">/present?case=ID</span> to walk through its evidence anyway.
          </Notice>
        ) : caseError || !h ? (
          <Notice title={`Case ${caseId} could not be loaded`}>{caseError instanceof Error ? caseError.message : ""}</Notice>
        ) : (
          <div key={`${caseId}-${step}`} className="ac-row-enter" style={{ "--row-idx": 0 } as CSSProperties}>
            {current.kind === "conclusion" && (
              <ConclusionStep h={h} exposure={leadCase?.exposure ?? null} entries={entries} documents={documents} onJump={go} />
            )}
            {current.kind === "slot" && <SlotStep h={h} slot={current.slot} />}
            {current.kind === "people" && <PeopleStep h={h} neighbours={dossier?.whyNotThem ?? []} />}
            {current.kind === "accusation" && (
              <AccusationStep
                h={h}
                employeeNo={dossier?.person.employeeId ?? null}
                entries={entries}
                documents={documents}
                reasoning={dossier?.reasoningDraft ?? null}
              />
            )}
          </div>
        )}
      </main>

      <footer className="sticky bottom-0 border-t border-rule bg-paper-2">
        <div className="mx-auto flex max-w-[110rem] items-center justify-between gap-3 px-6 py-3">
          <button type="button" onClick={() => go(step - 1)} disabled={step === 0} className="btn min-h-[2.25rem]">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            <span>{step > 0 ? STEPS[step - 1].label : "Back"}</span>
          </button>
          <p className="text-center text-[var(--text-xs)] text-muted">
            <span className="measured text-ink">
              {step + 1} / {STEPS.length}
            </span>{" "}
            · arrow keys or space to move · Esc to leave
          </p>
          <button type="button" onClick={() => go(step + 1)} disabled={step === STEPS.length - 1} className="btn btn-primary min-h-[2.25rem]">
            <span>{step < STEPS.length - 1 ? STEPS[step + 1].label : "End"}</span>
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </footer>
    </div>
  );
}

function Notice({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="console-panel mx-auto max-w-2xl space-y-2 p-6" role="status">
      <h1 className="flex items-center gap-2 text-[var(--text-xl)]">
        <AlertTriangle className="h-5 w-5 text-muted" aria-hidden="true" />
        <span>{title}</span>
      </h1>
      <p className="text-[var(--text-sm)] text-ink-2">{children}</p>
    </div>
  );
}

function StepHeading({ meta, title, lead }: { meta: ReactNode; title: ReactNode; lead?: ReactNode }) {
  return (
    <div className="mb-6 max-w-[64rem] space-y-1.5">
      <h1 className="text-[var(--text-3xl)] leading-tight">{title}</h1>
      <div className="text-[var(--text-sm)] font-medium text-muted">{meta}</div>
      {lead && <p className="text-[var(--text-md)] text-ink-2">{lead}</p>}
    </div>
  );
}

function actPhrase(h: ApiHypothesisDetail): string {
  const act = humanKind(h.act).toLowerCase();
  return h.party ? `${act} payments to ${h.party}` : `${act} entries`;
}

function ConclusionStep({
  h,
  exposure,
  entries,
  documents,
  onJump,
}: {
  h: ApiHypothesisDetail;
  exposure: { amount: number; entryCount: number } | null;
  entries: string[];
  documents: string[];
  onJump: (step: number) => void;
}) {
  const filled = SLOT_IDS.filter((s) => h.slots[s]).length;
  const people = groupRoleRecords(h.role_records, h.person?.id);
  const cleared = people.filter((p) => isClearedVerdict(p.verdict)).length;
  return (
    <div className="grid grid-cols-1 gap-8 xl:grid-cols-12">
      <div className="space-y-6 xl:col-span-7">
        <div className="space-y-2">
          <h1 className="text-[var(--text-3xl)] leading-tight text-ink">{h.person?.name ?? h.person?.id}</h1>
          <p className="text-[var(--text-lg)] text-ink-2">
            {h.person?.title ? `${h.person.title}, ` : ""}
            <span className="measured">{h.person?.id}</span>
            <span className="text-muted"> · case {h.id}</span>
          </p>
        </div>
        <p className="max-w-[48rem] text-[var(--text-xl)] leading-snug text-ink">
          is responsible for irregular {actPhrase(h)}
          {h.status === "accusable" ? ": every proof slot is filled from documents we hold and no innocent explanation applies." : "."}
        </p>
        <div className="flex flex-wrap gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-sm)] font-medium ${
              h.status === "accusable" ? "border-accent bg-accent-soft text-accent" : "border-rule-2 bg-paper-3 text-ink-2"
            }`}
          >
            <Gavel className="h-4 w-4" aria-hidden="true" />
            {h.status === "accusable" ? "Accusable" : humanKind(h.status)}
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-chip)] border border-ok bg-ok-soft px-2.5 py-1 text-[var(--text-sm)] font-medium text-ok">
            <Check className="h-4 w-4" aria-hidden="true" /> {filled}/5 proof slots
          </span>
          <span
            className={`inline-flex items-center gap-1.5 rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-sm)] font-medium ${
              h.vetoes === 0 ? "border-ok bg-ok-soft text-ok" : "border-rule-2 bg-paper-3 text-ink-2"
            }`}
          >
            <ShieldCheck className="h-4 w-4" aria-hidden="true" /> {h.vetoes === 0 ? "No veto" : `${h.vetoes} veto`}
          </span>
        </div>
        <ol className="grid grid-cols-1 gap-2 sm:grid-cols-5" aria-label="The five proof slots">
          {SLOT_IDS.map((s, i) => (
            <li key={s}>
              <button
                type="button"
                onClick={() => onJump(i + 1)}
                className={`flex h-full w-full flex-col items-start gap-1 rounded-[var(--radius-pill)] border p-3 text-left ${
                  h.slots[s] ? "border-ok bg-ok-soft" : "border-rule-2 bg-paper-3"
                }`}
              >
                <span className={`flex items-center gap-1 text-[var(--text-xs)] font-medium ${h.slots[s] ? "text-ok" : "text-muted"}`}>
                  {h.slots[s] ? <Check className="h-3.5 w-3.5" aria-hidden="true" /> : <CircleDashed className="h-3.5 w-3.5" aria-hidden="true" />}
                  <span className="measured">{s}</span>
                </span>
                <span className="text-[var(--text-sm)] font-medium text-ink">{SLOT_META[s].short}</span>
              </button>
            </li>
          ))}
        </ol>
      </div>
      <div className="space-y-4 xl:col-span-5">
        <div className="console-panel p-6">
          <p className="text-[var(--text-sm)] text-muted">Exposure</p>
          <p className="hero-figure mt-1 text-ink">{exposure ? formatMoney(exposure.amount) : "-"}</p>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            over {exposure?.entryCount ?? entries.length} cited ledger {(exposure?.entryCount ?? entries.length) === 1 ? "entry" : "entries"}
          </p>
        </div>
        <div className="console-seam-grid grid-cols-3">
          <div className="p-4">
            <p className="text-[var(--text-xs)] text-muted">Entries cited</p>
            <p className="stat-figure text-ink">{entries.length}</p>
          </div>
          <div className="p-4">
            <p className="text-[var(--text-xs)] text-muted">Documents cited</p>
            <p className="stat-figure text-ink">{documents.length}</p>
          </div>
          <div className="p-4">
            <p className="text-[var(--text-xs)] text-muted">Others on the case cleared</p>
            {people.length === 0 ? (
              <p className="pt-2 text-[var(--text-sm)] text-ink-2">nobody else named</p>
            ) : (
              <p className="stat-figure text-ink">
                {cleared}
                <span className="text-[var(--text-md)] text-muted">/{people.length}</span>
              </p>
            )}
          </div>
        </div>
        <p className="text-[var(--text-xs)] text-muted">
          Engine score {h.score_db > 0 ? "+" : ""}
          {h.score_db.toFixed(1)} dB (posterior {Math.round(h.probability * 100)}%). The score ranks cases; only the five slots and the
          veto decide an accusation.
        </p>
      </div>
    </div>
  );
}

function EvidenceButton({ row, active, onClick }: { row: ApiEvidenceRow; active: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`w-full rounded-[var(--radius-pill)] border p-3.5 text-left transition-colors duration-[var(--dur-micro)] ${
        active ? "border-accent bg-accent-soft" : "border-rule bg-paper-2 hover:border-rule-2"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[var(--text-sm)] font-medium text-ink">{humanKind(row.kind)}</span>
        <span className="flex flex-wrap gap-1.5">
          {row.entry_number && (
            <span className="citation-chip cursor-default">
              <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
              <span>{row.entry_number}</span>
            </span>
          )}
        </span>
      </div>
      {row.field_label && (
        <p className="mt-2 flex items-start gap-1.5 text-[var(--text-sm)]">
          <Quote className="mt-0.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
          <span>
            <span className="text-muted">{row.field_label}:</span>{" "}
            <span className="measured font-medium text-ink">{row.field_value || "(blank)"}</span>
          </span>
        </p>
      )}
      {row.note && <p className="mt-1.5 text-[var(--text-xs)] text-ink-2">{row.note}</p>}
      {row.document_id && (
        <p className="measured mt-1.5 flex items-center gap-1 text-[var(--text-xs)] text-cool">
          <FileText className="h-3 w-3" aria-hidden="true" /> {row.document_id}
        </p>
      )}
    </button>
  );
}

function SlotStep({ h, slot }: { h: ApiHypothesisDetail; slot: SlotId }) {
  const meta = SLOT_META[slot];
  const rows = slotRows(h, slot);
  const docRows = slot === "S5" ? rows.filter((r) => r.document_id) : rows;
  const [activeId, setActiveId] = useState<number | null>(docRows.find((r) => r.document_id)?.id ?? docRows[0]?.id ?? null);
  const active = docRows.find((r) => r.id === activeId) ?? null;
  // a document opened from the knowledge-graph card replaces the evidence row's document on the right
  const [graphDoc, setGraphDoc] = useState<{ key: string; documentId: string; highlight: FieldHighlight } | null>(null);
  const filled = h.slots[slot];
  const suspect = h.person?.name ? h.person.id : null;
  const { data: collisions } = useQuery({
    queryKey: ["api", "kg-collisions", suspect],
    queryFn: () => engineApi.collisions(suspect ?? undefined, 5),
    enabled: slot === "S2" && Boolean(suspect),
  });
  const shownDoc = graphDoc
    ? { id: graphDoc.documentId, highlight: graphDoc.highlight, key: graphDoc.key }
    : active?.document_id
      ? {
          id: active.document_id,
          highlight: active.field_label ? { label: active.field_label, value: active.field_value } : undefined,
          key: `${active.id}`,
        }
      : null;

  const heading = (
    <StepHeading
      meta={
        <span className="flex items-center gap-2">
          <span className="measured">{slot}</span>
          <span>{meta.label}</span>
          <span
            className={`inline-flex items-center gap-1 rounded-[var(--radius-chip)] border px-1.5 py-0.5 text-[var(--text-xs)] ${
              filled ? "border-ok bg-ok-soft text-ok" : "border-rule-2 bg-paper-3 text-muted"
            }`}
          >
            {filled ? <Check className="h-3 w-3" aria-hidden="true" /> : <CircleDashed className="h-3 w-3" aria-hidden="true" />}
            {filled ? "filled" : "empty"}
          </span>
        </span>
      }
      title={meta.short}
      lead={meta.proves}
    />
  );

  if (!filled) {
    return (
      <div>
        {heading}
        <Notice title="This slot is empty">{meta.fillHint}</Notice>
      </div>
    );
  }

  if (slot === "S4") {
    const tested = rows[0]?.note ? (/tested against evidence\s+([\d,\s]+)/.exec(rows[0].note)?.[1] ?? "") : "";
    const testedIds = tested.split(",").map((x) => Number(x.trim())).filter(Boolean);
    const testedRows = h.evidence.filter((e) => testedIds.includes(e.id));
    return (
      <div>
        {heading}
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          <div className="console-panel p-6 xl:col-span-7">
            <h2 className="mb-3 text-[var(--text-lg)]">Innocent explanations the engine tested</h2>
            <InnocenceList rows={rows} large />
          </div>
          <div className="space-y-2 xl:col-span-5">
            <p className="text-[var(--text-sm)] font-medium text-muted">Against these findings</p>
            {testedRows.map((r) => (
              <div key={r.id} className="console-well p-3 text-[var(--text-xs)]">
                <p className="font-medium text-ink">
                  {humanKind(r.kind)} <span className="measured text-muted">(row {r.id}{r.fills_slot ? `, ${r.fills_slot}` : ""})</span>
                </p>
                {r.field_label && (
                  <p className="mt-1 text-ink-2">
                    {r.field_label}: <span className="measured text-ink">{r.field_value}</span>
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div>
      {heading}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="max-h-[66vh] space-y-2 overflow-y-auto pr-1 xl:col-span-5">
          {slot === "S5" && <p className="text-[var(--text-sm)] text-ink-2">The documents the accusation cites, all held and parsed:</p>}
          {docRows.map((row) => (
            <EvidenceButton
              key={row.id}
              row={row}
              active={!graphDoc && row.id === activeId}
              onClick={() => {
                setGraphDoc(null);
                setActiveId(row.id);
              }}
            />
          ))}
          {slot === "S2" &&
            (collisions?.collisions ?? []).slice(0, 2).map((c) => (
              <CollisionCard key={`${c.key.id}-${c.kind}`} c={c} activeKey={graphDoc?.key ?? null} onOpen={setGraphDoc} />
            ))}
        </div>
        <div className="console-panel p-5 xl:col-span-7">
          {shownDoc ? (
            <SourceDocumentView
              key={shownDoc.key}
              documentId={shownDoc.id}
              highlight={shownDoc.highlight}
              compact
              showFields={false}
              heightClass="h-[52vh]"
            />
          ) : (
            <p className="text-[var(--text-sm)] text-ink-2">
              {active?.note ?? "This evidence comes from the ledger and records tables, not from a single document."}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function nodeName(id: string, c: KgCollision): string {
  const known = [c.key, ...c.staff.map((x) => x.node), ...c.counterparties.map((x) => x.node)].find((n) => n.id === id);
  if (known) return known.label;
  return id.replace(/^(payee|address|entity|name):/, "");
}

/** The knowledge graph's view of the benefit link: one account, address or name reached from both sides. */
function CollisionCard({
  c,
  activeKey,
  onOpen,
}: {
  c: KgCollision;
  activeKey: string | null;
  onOpen: (d: { key: string; documentId: string; highlight: FieldHighlight }) => void;
}) {
  const sides: [string, KgCollision["staff"]][] = [
    ["Staff side", c.staff],
    ["Counterparty side", c.counterparties],
  ];
  return (
    <div className="space-y-2.5 rounded-[var(--radius-pill)] border border-bad bg-paper-2 p-3.5">
      <p className="flex items-center gap-1.5 text-[var(--text-sm)] font-medium text-bad">
        <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
        <span>
          Knowledge graph: {c.key.type} <span className="measured">{c.key.label}</span> meets both sides
        </span>
      </p>
      {sides.map(([title, list]) => (
        <div key={title} className="space-y-1">
          <p className="text-[var(--text-xs)] font-medium text-muted">{title}</p>
          {list.slice(0, 2).map((side, i) => (
            <div key={`${side.node.id}-${i}`} className="space-y-1">
              {(i === 0 || list[i - 1].node.id !== side.node.id) && (
                <p className="text-[var(--text-xs)] font-medium text-ink">{side.node.label}</p>
              )}
              <ul className="space-y-1">
                {side.via.slice(0, 3).map((e) => {
                  const key = `kg-${e.id}`;
                  return (
                    <li key={e.id} className="flex flex-wrap items-center gap-1.5 text-[var(--text-xs)] text-ink-2">
                      <span>
                        <span className="measured">{nodeName(e.src, c)}</span> {humanKind(e.type).toLowerCase()}{" "}
                        <span className="measured">{nodeName(e.dst, c)}</span>
                        {e.field_label ? (
                          <span className="text-muted">
                            {" "}
                            ({e.field_label}: <span className="measured">{e.field_value}</span>)
                          </span>
                        ) : null}
                      </span>
                      {e.document_id && (
                        <button
                          type="button"
                          onClick={() => onOpen({ key, documentId: e.document_id as string, highlight: { label: e.field_label, value: e.field_value } })}
                          className={`citation-chip ${activeKey === key ? "outline outline-2 outline-accent" : ""}`}
                        >
                          <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                          <span>{e.document_id}</span>
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

function PeopleStep({ h, neighbours }: { h: ApiHypothesisDetail; neighbours: { personId: string; name: string; role: string; reasonNotBlamed?: string; verdict?: string | null }[] }) {
  const people = groupRoleRecords(h.role_records, h.person?.id);
  const onCase = new Set(people.map((p) => p.personId));
  const others = neighbours.filter((n) => !onCase.has(n.personId) && n.personId !== h.person?.id).slice(0, 4);
  const cleared = people.filter((p) => isClearedVerdict(p.verdict)).length;
  return (
    <div>
      <StepHeading
        meta="Why not them?"
        title="Who else was checked"
        lead={
          people.length === 0
            ? "No other person is named on this case's documents or entries, so there was nobody else to clear."
            : `${people.length} other ${people.length === 1 ? "person is" : "people are"} on this case. ${cleared} did their job by the engine's role records; ${people.length - cleared} ${people.length - cleared === 1 ? "is" : "are"} still open and not accused here.`
        }
      />
      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-12">
        <ul className="grid grid-cols-1 items-start gap-3 md:grid-cols-2 xl:col-span-8">
          {people.map((p) => (
            <PersonOnCaseCard key={p.personId} p={p} large />
          ))}
          {people.length === 0 && (
            <li className="console-well p-4 text-[var(--text-sm)] text-ink-2">The engine found no other actor on the cited entries and documents.</li>
          )}
        </ul>
        {others.length > 0 && (
          <div className="space-y-2 xl:col-span-4">
            <p className="text-[var(--text-sm)] font-medium text-muted">Ledger neighbours, not on this case</p>
            {others.map((n) => (
              <div key={n.personId} className="console-well space-y-1 p-3 text-[var(--text-xs)]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-ink">{n.name}</span>
                  <VerdictBadge verdict={n.verdict} />
                </div>
                <p className="text-muted">
                  <span className="measured">{n.personId}</span>, {n.role}
                </p>
                {n.reasonNotBlamed && <p className="text-ink-2">{n.reasonNotBlamed}</p>}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function AccusationStep({
  h,
  employeeNo,
  entries,
  documents,
  reasoning,
}: {
  h: ApiHypothesisDetail;
  employeeNo: string | null;
  entries: string[];
  documents: string[];
  reasoning: string | null;
}) {
  const [doc, setDoc] = useState<SourceDocumentTarget | null>(null);
  return (
    <div>
      <StepHeading
        meta="What we would file"
        title={`Accuse ${h.person?.name ?? h.person?.id}`}
        lead="Name, employee number, the cited entries and held documents, and a reasoning text written from the evidence rows. Filing happens in the dossier with a press-and-hold; this page sends nothing."
      />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        <div className="space-y-4 xl:col-span-5">
          <div className="console-panel space-y-3 p-5">
            <p className="text-[var(--text-sm)]">
              <span className="text-muted">Person:</span> <span className="font-medium text-ink">{h.person?.name}</span>{" "}
              <span className="measured text-muted">
                {h.person?.id}
                {employeeNo ? ` / ${employeeNo}` : ""}
              </span>
            </p>
            <div>
              <p className="text-[var(--text-xs)] text-muted">Entries ({entries.length})</p>
              <div className="mt-1 flex flex-wrap gap-1.5">
                {entries.map((e) => (
                  <Link key={e} to={`/evidence?entry=${encodeURIComponent(e)}`} className="citation-chip no-underline">
                    <Hash className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span>{e}</span>
                  </Link>
                ))}
              </div>
            </div>
            <div>
              <p className="text-[var(--text-xs)] text-muted">Documents ({documents.length})</p>
              <div className="mt-1 flex flex-wrap gap-1.5">
                {documents.map((d) => (
                  <button
                    key={d}
                    type="button"
                    className="citation-chip"
                    onClick={() => setDoc({ documentId: d, context: `Cited in the accusation of ${h.person?.name ?? h.person?.id}` })}
                  >
                    <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span>{d}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
          {h.person?.id && (
            <Link to={`/people/${encodeURIComponent(h.person.id)}`} className="btn btn-primary no-underline">
              <Gavel className="h-4 w-4" aria-hidden="true" />
              <span>Open the dossier to sign off</span>
            </Link>
          )}
        </div>
        <div className="xl:col-span-7">
          <p className="mb-1.5 text-[var(--text-xs)] font-medium text-muted">Reasoning, built offline from the evidence rows</p>
          <pre className="console-well measured max-h-[56vh] overflow-auto whitespace-pre-wrap p-4 text-[var(--text-xs)] leading-relaxed text-ink">
            {reasoning ?? "The reasoning draft appears once the engine dossier loads."}
          </pre>
        </div>
      </div>
      <SourceDocumentDialog target={doc} onClose={() => setDoc(null)} />
    </div>
  );
}
