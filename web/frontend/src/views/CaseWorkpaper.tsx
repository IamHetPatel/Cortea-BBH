import { useEffect, useState } from 'react';
import {
  FileText,
  FolderArchive,
  BookOpen,
  AlertTriangle,
  Scale,
  ShieldAlert,
  ShieldCheck,
  Lock,
  Unlock,
  ArrowRight,
  Crosshair,
} from 'lucide-react';
import {
  apiGet,
  apiPost,
  type CaseWorkpaperData,
  type DatasetName,
  type TickmarkCitation,
} from '../api/client';
import { RecordViewer, type ViewerTarget } from '../components/RecordViewer';

interface CaseWorkpaperProps {
  dataset: DatasetName;
  leadId: string | null;
  onProbeTx: (txId: string, leadId: string, rationale: string) => void;
  onOpenAccusationPreview: (caseId: string) => void;
  refreshNonce: number;
}

export function CaseWorkpaper({
  dataset,
  leadId,
  onProbeTx,
  onOpenAccusationPreview,
  refreshNonce,
}: CaseWorkpaperProps) {
  const [data, setData] = useState<CaseWorkpaperData | null>(null);
  const [viewerTarget, setViewerTarget] = useState<ViewerTarget | null>(null);
  const [loading, setLoading] = useState(false);
  const [updatingPerson, setUpdatingPerson] = useState<string | null>(null);

  const loadCase = async () => {
    if (!leadId) return;
    setLoading(true);
    try {
      const wp = await apiGet<CaseWorkpaperData>(`/api/ui/${dataset}/cases/${leadId}`);
      setData(wp);
      // Auto-select first tickmark or first PBC doc for immediate visual context
      if (!viewerTarget && wp.tickmarks.length > 0) {
        jumpToTickmark(wp.tickmarks[0], wp);
      } else if (!viewerTarget && wp.artifact_tree.pbc_vault.length > 0) {
        openPbcDoc(wp.artifact_tree.pbc_vault[0]);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setViewerTarget(null);
    loadCase();
  }, [dataset, leadId, refreshNonce]);

  const openPbcDoc = (
    doc: { document_id: string; filename: string; content_type: string },
    query?: string,
    tick?: string,
  ) => {
    const ct = doc.content_type.toLowerCase();
    const kind: ViewerTarget['kind'] = ct.includes('html')
      ? 'pbc_html'
      : ct.includes('pdf')
        ? 'pbc_pdf'
        : ct.includes('csv')
          ? 'pbc_csv'
          : 'pbc_image';
    setViewerTarget({ kind, id: doc.document_id, label: doc.filename, query, tick });
  };

  const jumpToTickmark = (tm: TickmarkCitation, wp: CaseWorkpaperData) => {
    if (tm.source_kind === 'pbc' && tm.document_id) {
      const doc = wp.artifact_tree.pbc_vault.find((d) => d.document_id === tm.document_id);
      if (doc) {
        openPbcDoc(doc, tm.verbatim_quote, tm.tick);
        return;
      }
    }
    if (tm.source_kind === 'records' && tm.record_path) {
      const rp = tm.record_path;
      const kind: ViewerTarget['kind'] = rp.endsWith('.html')
        ? 'record_html'
        : rp.endsWith('.pdf')
          ? 'record_pdf'
          : 'record_csv';
      setViewerTarget({ kind, id: rp, label: rp, query: tm.verbatim_quote, tick: tm.tick });
      return;
    }
    if (tm.entry_number) {
      const entry = wp.artifact_tree.ledger.find((e) => e.entry_number === tm.entry_number);
      if (entry) {
        setViewerTarget({
          kind: 'ledger',
          id: entry.entry_number,
          label: `${entry.entry_number} (${entry.source})`,
          ledgerEntry: entry,
          tick: tm.tick,
        });
      }
    }
  };

  const setDisposition = async (
    personId: string,
    disposition: 'accused' | 'cleared_with_evidence' | 'pending',
  ) => {
    if (!data) return;
    setUpdatingPerson(personId);
    try {
      await apiPost(`/api/ui/${dataset}/cases/${data.case_id}/disposition`, {
        person_id: personId,
        disposition,
        notes:
          disposition === 'cleared_with_evidence'
            ? 'Auditor-verified routine operational role; not knowingly involved'
            : disposition === 'accused'
              ? 'Primary responsible actor proven by held PBC records'
              : 'Reset to pending',
      });
      await loadCase();
    } finally {
      setUpdatingPerson(null);
    }
  };

  if (!leadId) {
    return (
      <div className="mx-auto max-w-2xl p-12 text-center text-sm text-slate-500">
        Select a lead from <strong>1. Lead Triage</strong> to open its 3-pane Forensic Case Workpaper.
      </div>
    );
  }

  if (loading && !data) {
    return <div className="p-8 text-center text-sm text-slate-500">Loading workpaper...</div>;
  }

  if (!data) return null;

  const canProceedToAccuse = data.all_clerks_resolved && ['A', 'B'].includes(data.evidence_tier);

  return (
    <div className="grid h-[calc(100vh-58px)] grid-cols-12 overflow-hidden">
      {/* LEFT PANE: Provenance Artifact Tree */}
      <aside className="col-span-2 flex flex-col overflow-y-auto border-r border-slate-200 bg-[#FAF9F6] p-3 text-xs">
        <div className="mb-3 rounded-md border border-slate-200 bg-white p-2.5">
          <div className="font-mono text-[10px] font-bold text-slate-500">{data.lead.scheme_family}</div>
          <div className="mt-0.5 font-bold text-slate-900">{data.lead.entity_label}</div>
          <div className="mt-1 flex items-center justify-between font-mono text-[10px] text-slate-500">
            <span>{data.units_spent}u spent</span>
            <button
              onClick={() => onProbeTx(data.lead.first_probe_tx, data.lead.lead_id, data.lead.summaries[0] || '')}
              className="rounded bg-slate-900 px-1.5 py-0.5 font-semibold text-amber-300 hover:bg-slate-800"
            >
              + Probe b=1
            </button>
          </div>
        </div>

        {/* PBC VAULT */}
        <div className="mb-4">
          <div className="mb-1.5 flex items-center gap-1.5 font-bold uppercase tracking-wider text-slate-500">
            <FileText className="h-3.5 w-3.5 text-rose-700" />
            PBC Vault ({data.artifact_tree.pbc_vault.length})
          </div>
          {data.artifact_tree.pbc_vault.length === 0 ? (
            <div className="rounded border border-dashed border-slate-300 p-2 text-[11px] text-slate-500">
              No PBC docs fetched yet. Click <strong>+ Probe b=1</strong>.
            </div>
          ) : (
            <ul className="space-y-1">
              {data.artifact_tree.pbc_vault.map((d) => (
                <li key={d.document_id}>
                  <button
                    onClick={() => openPbcDoc(d)}
                    className={`w-full rounded px-2 py-1.5 text-left transition ${
                      viewerTarget?.id === d.document_id
                        ? 'bg-blue-700 text-white'
                        : 'bg-white text-slate-800 ring-1 ring-slate-200 hover:bg-slate-100'
                    }`}
                  >
                    <div className="truncate font-semibold">{d.filename}</div>
                    <div
                      className={`truncate font-mono text-[10px] ${
                        viewerTarget?.id === d.document_id ? 'text-blue-100' : 'text-slate-500'
                      }`}
                    >
                      {d.document_id} · {d.doc_type_class || d.content_type}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* UNAVAILABLE */}
        {data.artifact_tree.unavailable.length > 0 && (
          <div className="mb-4">
            <div className="mb-1.5 flex items-center gap-1.5 font-bold uppercase tracking-wider text-amber-700">
              <AlertTriangle className="h-3.5 w-3.5" />
              Unavailable ({data.artifact_tree.unavailable.length})
            </div>
            <ul className="space-y-1">
              {data.artifact_tree.unavailable.map((u, idx) => (
                <li key={idx} className="rounded border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-900">
                  <div className="font-semibold">{u.reference}</div>
                  <div className="text-[10px]">{u.reason}</div>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* RECORDS.ZIP */}
        <div className="mb-4">
          <div className="mb-1.5 flex items-center gap-1.5 font-bold uppercase tracking-wider text-slate-500">
            <FolderArchive className="h-3.5 w-3.5 text-blue-700" />
            Records.zip (0u)
          </div>
          <ul className="space-y-1">
            {data.artifact_tree.records.map((r) => (
              <li key={r.path}>
                <button
                  onClick={() =>
                    setViewerTarget({
                      kind: r.kind === 'html' ? 'record_html' : r.kind === 'pdf' ? 'record_pdf' : 'record_csv',
                      id: r.path,
                      label: r.label,
                    })
                  }
                  className={`w-full truncate rounded px-2 py-1 text-left text-[11px] transition ${
                    viewerTarget?.id === r.path
                      ? 'bg-blue-700 font-semibold text-white'
                      : 'text-slate-700 hover:bg-slate-200/70'
                  }`}
                >
                  {r.label}
                </button>
              </li>
            ))}
          </ul>
        </div>

        {/* LEDGER ENTRIES */}
        <div>
          <div className="mb-1.5 flex items-center gap-1.5 font-bold uppercase tracking-wider text-slate-500">
            <BookOpen className="h-3.5 w-3.5 text-slate-600" />
            Ledger ({data.artifact_tree.ledger.length})
          </div>
          <ul className="space-y-1">
            {data.artifact_tree.ledger.slice(0, 15).map((e) => (
              <li key={e.entry_number}>
                <button
                  onClick={() =>
                    setViewerTarget({
                      kind: 'ledger',
                      id: e.entry_number,
                      label: `${e.entry_number} · ${e.source}`,
                      ledgerEntry: e,
                    })
                  }
                  className={`w-full rounded px-2 py-1 text-left font-mono text-[10px] transition ${
                    viewerTarget?.id === e.entry_number
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-700 hover:bg-slate-200/70'
                  }`}
                >
                  <div className="flex justify-between">
                    <span>{e.entry_number}</span>
                    <span>${Number(e.gross_amount).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </div>
      </aside>

      {/* CENTER PANE: Conclusion-to-Source Proof Spine + Prosecutor vs. Defense / Trap Check */}
      <main className="col-span-5 flex flex-col overflow-y-auto border-r border-slate-200 bg-white p-4">
        {/* Conclusion Header */}
        <div className="rounded-lg border border-slate-200 bg-[#FAF9F6] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span
                className={`rounded px-2 py-0.5 font-mono text-xs font-bold ${
                  data.evidence_tier === 'A'
                    ? 'bg-rose-700 text-white'
                    : data.evidence_tier === 'B'
                      ? 'bg-amber-600 text-white'
                      : data.evidence_tier === 'D'
                        ? 'bg-emerald-700 text-white'
                        : 'bg-slate-200 text-slate-700'
                }`}
              >
                TIER {data.evidence_tier}
              </span>
              {data.posterior_prob !== null && (
                <span className="font-mono text-xs font-semibold text-slate-600">
                  P(culprit) = {(data.posterior_prob * 100).toFixed(1)}%
                </span>
              )}
            </div>
            <span className="font-mono text-xs text-slate-500">{data.case_id}</span>
          </div>

          <h1 className="mt-2 text-lg font-bold text-slate-900">
            {data.suspect.name
              ? `Accused Suspect: ${data.suspect.name} (${data.suspect.person_id} / #${data.suspect.employee_no})`
              : `Under Investigation: ${data.lead.entity_label}`}
          </h1>
          <p className="mt-1 text-xs leading-relaxed text-slate-700">
            {data.prosecutor?.scheme_summary || data.lead.summaries[0]}
          </p>
        </div>

        {/* Proof Spine [T1]..[T7] */}
        <section className="mt-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
              <Crosshair className="h-3.5 w-3.5 text-rose-700" />
              Conclusion-to-Source Proof Spine (1-Click Verbatim Jump)
            </h2>
          </div>

          {data.tickmarks.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-4 text-xs text-slate-500">
              No tickmark citations yet. Probe the primary `GJ-*` entry (`b = 1`) and run Prosecutor/Defense adjudication.
            </div>
          ) : (
            <div className="space-y-2">
              {data.tickmarks.map((tm, idx) => (
                <button
                  key={idx}
                  onClick={() => jumpToTickmark(tm, data)}
                  className="group flex w-full items-start gap-3 rounded-lg border border-slate-200 bg-white p-3 text-left transition hover:border-amber-400 hover:bg-amber-50/40"
                >
                  <span className="mt-0.5 shrink-0 rounded bg-rose-700 px-1.5 py-0.5 font-mono text-[11px] font-bold text-white group-hover:bg-rose-800">
                    {tm.tick}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-semibold text-slate-900">{tm.claim}</div>
                    <div className="mt-1 truncate font-mono text-[11px] text-amber-900">
                      &ldquo;{tm.verbatim_quote}&rdquo;
                    </div>
                    <div className="mt-0.5 font-mono text-[10px] text-slate-500">
                      Source: {tm.document_id || tm.record_path || tm.entry_number} ({tm.source_kind})
                    </div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        {/* Side-by-Side Prosecutor vs. Defense */}
        {(data.prosecutor || data.defense) && (
          <section className="mt-4 grid grid-cols-1 gap-3 xl:grid-cols-2">
            <div className="rounded-lg border border-rose-200 bg-rose-50/40 p-3 text-xs">
              <div className="flex items-center gap-1.5 font-bold text-rose-900">
                <ShieldAlert className="h-4 w-4" />
                Prosecutor Brief (Gates 1–3)
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5 font-mono text-[10px]">
                <span className="rounded bg-white px-1.5 py-0.5 ring-1 ring-rose-200">
                  Uncured: {data.prosecutor?.gate1_uncured_misconduct ? 'PASS' : 'FAIL'}
                </span>
                <span className="rounded bg-white px-1.5 py-0.5 ring-1 ring-rose-200">
                  Attribution: {data.prosecutor?.gate2_direct_causal_attribution ? 'PASS' : 'FAIL'}
                </span>
                <span className="rounded bg-white px-1.5 py-0.5 ring-1 ring-rose-200">
                  Scienter: {data.prosecutor?.gate3_knowing_scienter ? 'PASS' : 'FAIL'}
                </span>
              </div>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-slate-700">
                {(data.prosecutor?.key_facts || []).slice(0, 4).map((f: string, i: number) => (
                  <li key={i}>{f}</li>
                ))}
              </ul>
            </div>

            <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 text-xs">
              <div className="flex items-center gap-1.5 font-bold text-emerald-900">
                <Scale className="h-4 w-4" />
                Adversarial Defense (Gate 4)
              </div>
              <p className="mt-2 leading-relaxed text-slate-700">{data.defense?.rebuttal_summary}</p>
              <div className="mt-2 text-[11px] font-semibold text-emerald-900">
                {data.defense?.confidence_rationale}
              </div>
            </div>
          </section>
        )}

        {/* HARD GUARDRAIL: Adjacent Personnel / Clerk-Trap Disposition Table */}
        <section className="mt-4 rounded-lg border border-slate-200 bg-[#FAF9F6] p-3.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-800">
              {data.all_clerks_resolved ? (
                <Unlock className="h-4 w-4 text-emerald-700" />
              ) : (
                <Lock className="h-4 w-4 text-rose-700" />
              )}
              Why Adjacent Personnel Are Not To Blame (Trap-Check Lock)
            </div>
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                data.all_clerks_resolved
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-rose-100 text-rose-800'
              }`}
            >
              {data.all_clerks_resolved ? 'ALL RESOLVED — UNLOCKED' : 'PENDING CLERKS — SUBMIT LOCKED'}
            </span>
          </div>

          <div className="mt-2.5 space-y-2">
            {data.dispositions.map((d) => (
              <div
                key={d.person_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 bg-white p-2.5 text-xs"
              >
                <div className="min-w-0 flex-1">
                  <div className="font-bold text-slate-900">
                    {d.name} <span className="font-mono font-normal text-slate-500">({d.person_id})</span>
                  </div>
                  <div className="text-[11px] text-slate-500">{d.role_on_ledger}</div>
                  {d.notes && <div className="mt-0.5 text-[11px] text-slate-700">{d.notes}</div>}
                </div>
                <div className="flex items-center gap-1">
                  <button
                    disabled={updatingPerson === d.person_id}
                    onClick={() => setDisposition(d.person_id, 'cleared_with_evidence')}
                    className={`rounded px-2 py-1 text-[10px] font-bold transition ${
                      d.disposition === 'cleared_with_evidence'
                        ? 'bg-emerald-700 text-white'
                        : 'bg-slate-100 text-slate-600 hover:bg-emerald-100'
                    }`}
                  >
                    Cleared w/ Evidence
                  </button>
                  <button
                    disabled={updatingPerson === d.person_id}
                    onClick={() => setDisposition(d.person_id, 'accused')}
                    className={`rounded px-2 py-1 text-[10px] font-bold transition ${
                      d.disposition === 'accused'
                        ? 'bg-rose-700 text-white'
                        : 'bg-slate-100 text-slate-600 hover:bg-rose-100'
                    }`}
                  >
                    Accused
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Submit Accusation Lock Button */}
          <div className="mt-3 flex items-center justify-between border-t border-slate-200 pt-3">
            <div className="text-[11px] text-slate-600">
              {canProceedToAccuse
                ? 'All 4 Culpability Gates & adjacent clerk clearances passed.'
                : 'Submit stays locked until Tier A/B is reached AND every co-touching clerk is explicitly cleared or accused.'}
            </div>
            <button
              disabled={!canProceedToAccuse}
              onClick={() => onOpenAccusationPreview(data.case_id)}
              className={`inline-flex items-center gap-1.5 rounded-md px-3.5 py-2 text-xs font-bold text-white transition ${
                canProceedToAccuse
                  ? 'bg-rose-700 hover:bg-rose-800'
                  : 'cursor-not-allowed bg-slate-300 text-slate-500'
              }`}
            >
              {canProceedToAccuse ? <ShieldCheck className="h-4 w-4" /> : <Lock className="h-4 w-4" />}
              Preview &amp; Submit Accusation
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </section>
      </main>

      {/* RIGHT PANE: Universal Original Record Viewer */}
      <section className="col-span-5 h-full overflow-hidden">
        <RecordViewer dataset={dataset} target={viewerTarget} />
      </section>
    </div>
  );
}
