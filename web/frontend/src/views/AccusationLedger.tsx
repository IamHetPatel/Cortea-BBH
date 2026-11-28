import { useEffect, useState } from 'react';
import { CheckCircle2, XCircle, Send, Trash2, AlertTriangle, ShieldCheck } from 'lucide-react';
import { apiDelete, apiGet, apiPost, type DatasetName } from '../api/client';

interface AccusationLedgerProps {
  dataset: DatasetName;
  previewCaseId: string | null;
  onRefreshAll: () => void;
}

export function AccusationLedger({ dataset, previewCaseId, onRefreshAll }: AccusationLedgerProps) {
  const [accusations, setAccusations] = useState<Array<Record<string, any>>>([]);
  const [auditLog, setAuditLog] = useState<Array<Record<string, any>>>([]);
  const [preview, setPreview] = useState<any>(null);
  const [reasoning, setReasoning] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const loadData = async () => {
    const res = await apiGet<{ accusations: any[]; audit_log: any[] }>(`/api/ui/${dataset}/accusations`);
    setAccusations(res.accusations);
    setAuditLog(res.audit_log);
    if (previewCaseId) {
      try {
        const pv = await apiGet<any>(`/api/ui/${dataset}/accusations/preview/${previewCaseId}`);
        setPreview(pv);
        setReasoning(pv.payload?.reasoning || '');
      } catch {
        setPreview(null);
      }
    }
  };

  useEffect(() => {
    loadData();
  }, [dataset, previewCaseId]);

  const handleSubmit = async () => {
    if (!preview?.lint_report?.passed || !previewCaseId) return;
    setSubmitting(true);
    setStatusMsg(null);
    try {
      const res = await apiPost<any>(`/api/ui/${dataset}/accusations/submit/${previewCaseId}`, {
        ...preview.payload,
        reasoning,
      });
      setStatusMsg(`Submitted! Server response: ${JSON.stringify(res.server_response)}`);
      await loadData();
      onRefreshAll();
    } catch (e: any) {
      setStatusMsg(`Error: ${e.message}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleWithdraw = async (accId: string) => {
    await apiDelete(`/api/ui/final/accusations/${accId}`);
    await loadData();
    onRefreshAll();
  };

  return (
    <div className="mx-auto max-w-[1680px] space-y-5 p-4 text-xs">
      {/* OpenAPI Pre-Submit Linter & Payload Preview */}
      {preview && (
        <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-2xs">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
            <div>
              <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                OpenAPI Exact Payload Preview (`additionalProperties: false`)
              </div>
              <h2 className="text-base font-bold text-slate-900">
                {preview.payload.name} ({preview.payload.employee_id}) — {preview.case_id}
              </h2>
            </div>
            <div className="flex items-center gap-2">
              {preview.lint_report.passed ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-3 py-1 font-bold text-emerald-800">
                  <ShieldCheck className="h-4 w-4" />
                  PRE-ACCUSE LINTER: PASSED
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-3 py-1 font-bold text-rose-800">
                  <XCircle className="h-4 w-4" />
                  BLOCKED BY LINTER
                </span>
              )}
              <button
                disabled={!preview.lint_report.passed || submitting}
                onClick={handleSubmit}
                className={`inline-flex items-center gap-1.5 rounded-md px-4 py-2 font-bold text-white transition ${
                  preview.lint_report.passed && !submitting
                    ? 'bg-rose-700 hover:bg-rose-800'
                    : 'cursor-not-allowed bg-slate-300 text-slate-500'
                }`}
              >
                <Send className="h-3.5 w-3.5" />
                {submitting ? 'Submitting...' : `Submit POST /api/${dataset}/accuse`}
              </button>
            </div>
          </div>

          {preview.lint_report.errors?.length > 0 && (
            <div className="mt-3 rounded border border-rose-300 bg-rose-50 p-3 text-rose-900">
              {preview.lint_report.errors.map((e: string, i: number) => (
                <div key={i} className="flex items-center gap-1.5 font-semibold">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  {e}
                </div>
              ))}
            </div>
          )}

          <div className="mt-3 grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div>
              <div className="mb-1 flex justify-between font-semibold text-slate-600">
                <span>Judge-Ready Plain-Text Reasoning (50–4000 chars)</span>
                <span className="font-mono">{reasoning.length} / 4000</span>
              </div>
              <textarea
                rows={12}
                value={reasoning}
                onChange={(e) => setReasoning(e.target.value)}
                className="w-full rounded-md border border-slate-300 bg-[#FAF9F6] p-3 font-mono text-[11px] leading-relaxed text-slate-900 focus:border-blue-600 focus:outline-none"
              />
            </div>

            <div>
              <div className="mb-1 font-semibold text-slate-600">Exact JSON Body</div>
              <pre className="h-[260px] overflow-auto rounded-md border border-slate-200 bg-slate-950 p-3 font-mono text-[11px] text-emerald-300">
                {JSON.stringify(
                  {
                    name: preview.payload.name,
                    employee_id: preview.payload.employee_id,
                    transaction_ids: preview.payload.transaction_ids,
                    document_ids: preview.payload.document_ids,
                    reasoning,
                  },
                  null,
                  2,
                )}
              </pre>
            </div>
          </div>

          {statusMsg && (
            <div className="mt-3 rounded border border-blue-200 bg-blue-50 p-2.5 font-mono text-[11px] text-blue-900">
              {statusMsg}
            </div>
          )}
        </div>
      )}

      {/* Standing Accusations Table */}
      <div className="rounded-lg border border-slate-200 bg-white shadow-2xs">
        <div className="border-b border-slate-200 bg-[#FAF9F6] px-4 py-3 font-bold text-slate-900">
          Standing Accusations — {dataset.toUpperCase()} ({accusations.length})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead className="border-b border-slate-200 bg-slate-50 text-[11px] uppercase text-slate-500">
              <tr>
                <th className="px-4 py-2">Accused Person</th>
                <th className="px-4 py-2">Verdict</th>
                <th className="px-4 py-2 text-right">Entries Matched</th>
                <th className="px-4 py-2 text-right">PBC Docs</th>
                <th className="px-4 py-2">Reasoning Excerpt</th>
                <th className="px-4 py-2 text-right">Submitted</th>
                {dataset === 'final' && <th className="px-4 py-2 text-right">Action</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {accusations.map((a) => (
                <tr key={a.local_id} className="hover:bg-slate-50">
                  <td className="px-4 py-2.5">
                    <div className="font-bold text-slate-900">{a.name}</div>
                    <div className="font-mono text-[10px] text-slate-500">{a.employee_id}</div>
                  </td>
                  <td className="px-4 py-2.5">
                    {a.correct === 1 ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 font-bold text-emerald-800">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        CORRECT
                      </span>
                    ) : a.correct === 0 ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 font-bold text-rose-800">
                        <XCircle className="h-3.5 w-3.5" />
                        WRONG
                      </span>
                    ) : (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 font-semibold text-slate-700">
                        BLIND ({a.status})
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono font-semibold">
                    {a.entries_matched != null
                      ? `${a.entries_matched} / ${a.entries_cited}`
                      : `${(a.transaction_ids || []).length} cited`}
                  </td>
                  <td className="px-4 py-2.5 text-right font-mono">{(a.document_ids || []).length}</td>
                  <td className="max-w-md truncate px-4 py-2.5 text-slate-600">{a.reasoning}</td>
                  <td className="px-4 py-2.5 text-right font-mono text-[11px] text-slate-500">
                    {a.submitted_at || '—'}
                  </td>
                  {dataset === 'final' && (
                    <td className="px-4 py-2.5 text-right">
                      {a.accusation_id && a.status === 'submitted' && (
                        <button
                          onClick={() => handleWithdraw(a.accusation_id)}
                          className="inline-flex items-center gap-1 rounded border border-rose-300 bg-rose-50 px-2 py-1 text-[11px] font-semibold text-rose-800 hover:bg-rose-100"
                        >
                          <Trash2 className="h-3 w-3" />
                          Withdraw
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
              {accusations.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                    No accusations submitted yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Immutable API Call & Unit Ledger */}
      <div className="rounded-lg border border-slate-200 bg-white shadow-2xs">
        <div className="border-b border-slate-200 bg-[#FAF9F6] px-4 py-3 font-bold text-slate-900">
          Immutable API Audit Log &amp; Metering Ledger ({auditLog.length} events)
        </div>
        <div className="max-h-96 overflow-auto">
          <table className="w-full border-collapse text-left font-mono text-[11px]">
            <thead className="sticky top-0 border-b border-slate-200 bg-slate-50 text-[10px] uppercase text-slate-500">
              <tr>
                <th className="px-3 py-2">Timestamp</th>
                <th className="px-3 py-2">Method / Path</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2 text-right">Units</th>
                <th className="px-3 py-2">Cache</th>
                <th className="px-3 py-2 text-right">Latency</th>
                <th className="px-3 py-2">Note / Idempotency-Key</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {auditLog.map((row) => (
                <tr key={row.id} className="hover:bg-slate-50">
                  <td className="px-3 py-1.5 text-slate-500">{row.ts}</td>
                  <td className="px-3 py-1.5 font-semibold text-slate-900">
                    {row.method} {row.path}
                  </td>
                  <td className="px-3 py-1.5">{row.http_status}</td>
                  <td className="px-3 py-1.5 text-right font-bold">
                    {row.metered_delta > 0 ? (
                      <span className="text-amber-700">+{row.metered_delta}u</span>
                    ) : (
                      <span className="text-emerald-700">0u</span>
                    )}
                  </td>
                  <td className="px-3 py-1.5">
                    {row.cache_hit ? (
                      <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800">
                        HIT
                      </span>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td className="px-3 py-1.5 text-right text-slate-500">{row.latency_ms}ms</td>
                  <td className="max-w-sm truncate px-3 py-1.5 text-slate-600">
                    {row.note} {row.idempotency_key ? `· ${row.idempotency_key}` : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
