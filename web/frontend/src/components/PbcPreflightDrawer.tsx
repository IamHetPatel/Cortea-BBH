import { useEffect, useState } from 'react';
import { X, ShieldAlert, CheckCircle2, Loader2, Database, KeyRound, AlertTriangle } from 'lucide-react';
import { apiPost, type DatasetName, type PbcPreflightData } from '../api/client';

interface PbcPreflightDrawerProps {
  open: boolean;
  onClose: () => void;
  dataset: DatasetName;
  initialTx: string;
  leadId: string | null;
  initialRationale: string;
  onCompleted: () => void;
}

export function PbcPreflightDrawer({
  open,
  onClose,
  dataset,
  initialTx,
  leadId,
  initialRationale,
  onCompleted,
}: PbcPreflightDrawerProps) {
  const [txId, setTxId] = useState(initialTx);
  const [rationale, setRationale] = useState(initialRationale);
  const [preflight, setPreflight] = useState<PbcPreflightData | null>(null);
  const [loadingPreflight, setLoadingPreflight] = useState(false);
  const [executing, setExecuting] = useState(false);
  const [events, setEvents] = useState<Array<Record<string, any>>>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setTxId(initialTx);
    setRationale(initialRationale);
    setEvents([]);
    setError(null);
  }, [initialTx, initialRationale, open]);

  const runPreflight = async (txToCheck: string) => {
    if (!txToCheck.trim()) return;
    setLoadingPreflight(true);
    setError(null);
    try {
      const data = await apiPost<PbcPreflightData>(`/api/ui/${dataset}/pbc/preflight`, {
        transaction_id: txToCheck.trim(),
        lead_id: leadId,
        rationale,
      });
      setPreflight(data);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoadingPreflight(false);
    }
  };

  useEffect(() => {
    if (open && initialTx) {
      runPreflight(initialTx);
    }
  }, [open, initialTx, dataset]);

  const executeLiveProbe = async () => {
    if (!preflight?.can_execute) return;
    setExecuting(true);
    setEvents([]);
    setError(null);
    try {
      const resp = await fetch(`/api/ui/${dataset}/pbc/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          transaction_id: txId.trim(),
          lead_id: leadId,
          rationale,
        }),
      });
      if (!resp.ok || !resp.body) {
        throw new Error(`HTTP ${resp.status}: ${await resp.text()}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split('\n\n');
        buf = parts.pop() || '';
        for (const chunk of parts) {
          const line = chunk.trim();
          if (line.startsWith('data:')) {
            const evt = JSON.parse(line.slice(5).trim());
            setEvents((prev) => [...prev, evt]);
            if (evt.stage === 'error') {
              setError(evt.message);
            }
          }
        }
      }
      await runPreflight(txId);
      onCompleted();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setExecuting(false);
    }
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-[1px]">
      <div className="flex h-full w-full max-w-xl flex-col border-l border-slate-200 bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-[#FAF9F6] px-5 py-4">
          <div>
            <div className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Controlled PBC Pre-Flight Gate (Strictly b = 1)
            </div>
            <h2 className="text-base font-bold text-slate-900">
              Metered Evidence Request — {dataset.toUpperCase()}
            </h2>
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1.5 text-slate-500 hover:bg-slate-200 hover:text-slate-900"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5 text-sm">
          {/* Input */}
          <div className="space-y-2">
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Ledger Entry Number (GJ-YYYY-NNNNNNN — never JEL-*)
            </label>
            <div className="flex gap-2">
              <input
                value={txId}
                onChange={(e) => setTxId(e.target.value)}
                placeholder="GJ-2025-0000123"
                className="flex-1 rounded-md border border-slate-300 px-3 py-2 font-mono text-sm focus:border-blue-600 focus:outline-none"
              />
              <button
                onClick={() => runPreflight(txId)}
                disabled={loadingPreflight}
                className="rounded-md border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-100"
              >
                {loadingPreflight ? 'Checking...' : 'Validate'}
              </button>
            </div>
          </div>

          <div className="space-y-1.5">
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Expected Forensic Gain Rationale
            </label>
            <textarea
              rows={2}
              value={rationale}
              onChange={(e) => setRationale(e.target.value)}
              className="w-full rounded-md border border-slate-300 px-3 py-2 text-xs text-slate-800 focus:border-blue-600 focus:outline-none"
            />
          </div>

          {/* Pre-flight Check Card */}
          {preflight && (
            <div className="space-y-3 rounded-lg border border-slate-200 bg-[#FAF9F6] p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold uppercase tracking-wide text-slate-600">
                  Cost & Deduplication Check
                </span>
                {preflight.cache_hit ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-bold text-emerald-800">
                    <Database className="h-3.5 w-3.5" />
                    0u CACHED ({preflight.cached_state})
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-bold text-amber-900">
                    <ShieldAlert className="h-3.5 w-3.5" />
                    +1u LIVE METERED CALL
                  </span>
                )}
              </div>

              <div className="flex items-center gap-2 rounded border border-slate-200 bg-white px-2.5 py-1.5 text-xs">
                <KeyRound className="h-3.5 w-3.5 text-slate-500" />
                <span className="text-slate-500">Idempotency-Key:</span>
                <code className="font-mono text-[11px] font-semibold text-slate-900">
                  {preflight.idempotency_key}
                </code>
              </div>

              {preflight.entry && (
                <div className="rounded border border-slate-200 bg-white p-2.5 text-xs">
                  <div className="flex justify-between font-semibold text-slate-900">
                    <span>
                      {preflight.entry.source} · {preflight.entry.document_number}
                    </span>
                    <span className="font-mono">${Number(preflight.entry.gross_amount).toLocaleString()}</span>
                  </div>
                  <div className="mt-1 text-slate-600">{preflight.entry.memo}</div>
                  <div className="mt-1 flex gap-4 text-[11px] text-slate-500">
                    <span>Date: {preflight.entry.posting_date}</span>
                    <span>Prep: {preflight.entry.preparer}</span>
                    <span>Appr: {preflight.entry.approver || '—'}</span>
                  </div>
                </div>
              )}

              {/* Projected Budget Bar */}
              <div>
                <div className="flex justify-between text-xs text-slate-600">
                  <span>Projected Dataset Budget</span>
                  <span className="font-mono font-semibold text-slate-900">
                    {preflight.budget.current_used} → {preflight.budget.projected_used} / {preflight.budget.dataset_cap}u
                  </span>
                </div>
                <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className="h-full bg-blue-600 transition-all"
                    style={{
                      width: `${Math.min(
                        100,
                        Math.round((preflight.budget.projected_used / Math.max(preflight.budget.dataset_cap, 1)) * 100),
                      )}%`,
                    }}
                  />
                </div>
              </div>

              {preflight.warnings.length > 0 && (
                <div className="space-y-1 rounded-md border border-rose-200 bg-rose-50 p-2.5 text-xs text-rose-800">
                  {preflight.warnings.map((w, i) => (
                    <div key={i} className="flex items-start gap-1.5">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Live SSE Stepper */}
          {events.length > 0 && (
            <div className="space-y-2 rounded-lg border border-slate-200 bg-slate-950 p-3.5 font-mono text-xs text-slate-100">
              <div className="text-[10px] font-bold uppercase tracking-wider text-amber-300">
                Real-Time PBC Execution & SHA-256 Verification Stream
              </div>
              {events.map((ev, i) => (
                <div key={i} className="flex items-start gap-2">
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-400" />
                  <div className="break-all">
                    <span className="font-bold text-sky-300">[{ev.stage}]</span>{' '}
                    {ev.filename && <span>{ev.filename} </span>}
                    {ev.sha256 && <span className="text-emerald-300">SHA256={ev.sha256}... ({ev.bytes}B) </span>}
                    {ev.doc_type && <span className="text-amber-200">parsed={ev.doc_type} </span>}
                    {ev.collision_count > 0 && (
                      <span className="font-bold text-rose-400">
                        ⚡ {ev.collision_count} GRAPH COLLISION(S) FOUND (0u)!
                      </span>
                    )}
                    {ev.stage === 'done' && ev.result && (
                      <span className="text-emerald-300">
                        state={ev.result.state}, delta={ev.result.metered_delta}u, docs={ev.result.documents.length}
                      </span>
                    )}
                    {ev.stage === 'error' && <span className="text-rose-400">{ev.message}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}

          {error && (
            <div className="rounded-md border border-rose-300 bg-rose-50 p-3 text-xs font-medium text-rose-800">
              {error}
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-end gap-2 border-t border-slate-200 bg-[#FAF9F6] px-5 py-3">
          <button
            onClick={onClose}
            className="rounded-md border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Close
          </button>
          <button
            onClick={executeLiveProbe}
            disabled={!preflight?.can_execute || executing}
            className={`inline-flex items-center gap-2 rounded-md px-4 py-2 text-xs font-bold text-white shadow-xs transition ${
              !preflight?.can_execute || executing
                ? 'cursor-not-allowed bg-slate-400'
                : preflight.cache_hit
                  ? 'bg-emerald-700 hover:bg-emerald-800'
                  : 'bg-slate-900 hover:bg-slate-800'
            }`}
          >
            {executing && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {preflight?.cache_hit ? 'Load Cached Evidence (0u)' : 'Confirm & Execute (+1u Metered)'}
          </button>
        </div>
      </div>
    </div>
  );
}
