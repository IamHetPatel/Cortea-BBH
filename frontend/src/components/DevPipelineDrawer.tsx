import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  ChevronDown,
  ChevronRight,
  Cpu,
  RefreshCw,
  X,
} from 'lucide-react';
import { api } from '../api';
import { CATEGORY_LABELS } from '../leadFormatter';
import type { DatasetName, PipelineTrace } from '../types';

interface Props {
  dataset: DatasetName;
  open: boolean;
  onClose: () => void;
  onInspectEntry: (entryId: string) => void;
}

type HitFilter = 'all' | 'hits' | 'zero';
type SortMode = 'order' | 'hits' | 'ms';

const fmtInt = (n: number) => new Intl.NumberFormat('en-US').format(n || 0);
const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n || 0);

export const DevPipelineDrawer: React.FC<Props> = ({ dataset, open, onClose, onInspectEntry }) => {
  const [trace, setTrace] = useState<PipelineTrace | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<HitFilter>('all');
  const [sortMode, setSortMode] = useState<SortMode>('order');
  const [expandedFn, setExpandedFn] = useState<string | null>(null);

  const loadTrace = () => {
    setLoading(true);
    setError(null);
    api
      .getPipeline(dataset)
      .then((res) => setTrace(res))
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (!open) return;
    loadTrace();
  }, [open, dataset]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const maxRawHits = useMemo(() => {
    if (!trace) return 1;
    return Math.max(1, ...trace.detectors.map((d) => d.raw_hits));
  }, [trace]);

  const visibleDetectors = useMemo(() => {
    if (!trace) return [];
    return [...trace.detectors]
      .filter((d) => {
        if (filter === 'hits') return d.raw_hits > 0;
        if (filter === 'zero') return d.raw_hits === 0;
        return true;
      })
      .sort((a, b) => {
        if (sortMode === 'hits') return b.raw_hits - a.raw_hits || a.index - b.index;
        if (sortMode === 'ms') return b.elapsed_ms - a.elapsed_ms || a.index - b.index;
        return a.index - b.index;
      });
  }, [trace, filter, sortMode]);

  if (!open) return null;

  const f = trace?.funnel;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-stone-900/35 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Dev Pipeline Inspector"
        className="flex h-full w-full max-w-4xl flex-col border-l border-stone-200 bg-[#FAFAF9] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between border-b border-stone-200 bg-white px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-stone-900 text-white">
              <Cpu className="h-3.5 w-3.5" />
            </span>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-stone-900">Dev Pipeline Inspector</h2>
                <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-stone-600 uppercase">
                  {dataset} · 0 units
                </span>
              </div>
              <p className="text-xs text-stone-500">
                Live telemetry of how raw ledger rows reduce through 20 detectors, entity fusion, and Empirical-Bayes VoI.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={loadTrace}
              disabled={loading}
              className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-600 hover:border-stone-400 hover:text-stone-900 disabled:opacity-40"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? 'animate-spin' : ''}`} /> Re-run
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close Dev Pipeline Inspector"
              className="rounded-lg p-1.5 text-stone-500 hover:bg-stone-100 hover:text-stone-900"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
              {error}
            </div>
          )}

          {loading && !trace ? (
            <div className="py-16 text-center text-sm text-stone-500">
              Running all 20 DuckDB detectors with live timing...
            </div>
          ) : trace && f ? (
            <>
              {/* 1. Data Reduction Funnel */}
              <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                    Reduction Funnel (Rows → Leads)
                  </span>
                  <span className="font-mono text-xs text-stone-500 tabular-nums">
                    Total runtime: <strong className="text-stone-900">{f.total_elapsed_ms} ms</strong> · Compression:{' '}
                    <strong className="text-stone-900">
                      {Math.round(f.ledger_lines / Math.max(f.final_leads, 1)).toLocaleString()}:1
                    </strong>
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                  {[
                    {
                      step: '1. Raw Lines',
                      value: fmtInt(f.ledger_lines),
                      sub: 'ledger.csv.gz',
                    },
                    {
                      step: '2. Journal Entries',
                      value: fmtInt(f.journal_entries),
                      sub: `${Object.keys(trace.source_counts).length} sources`,
                    },
                    {
                      step: '3. Raw Detector Hits',
                      value: fmtInt(f.raw_detector_hits),
                      sub: `${f.detectors_with_hits}/${f.detectors_run} fired`,
                    },
                    {
                      step: '4. Entity Fusion',
                      value: `−${fmtInt(f.merged_duplicates)}`,
                      sub: `${f.corroborated_leads} multi-signal (${f.fusion_ms}ms)`,
                    },
                    {
                      step: '5. Prioritized Leads',
                      value: fmtInt(f.final_leads),
                      sub: `VoI ranked (${f.voi_picker_ms}ms)`,
                      highlight: true,
                    },
                  ].map((s) => (
                    <div
                      key={s.step}
                      className={`rounded-lg border px-3 py-2.5 ${
                        s.highlight
                          ? 'border-stone-900 bg-stone-900 text-white'
                          : 'border-stone-200 bg-stone-50/70 text-stone-900'
                      }`}
                    >
                      <div className={`text-[11px] font-medium ${s.highlight ? 'text-stone-300' : 'text-stone-500'}`}>
                        {s.step}
                      </div>
                      <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums">{s.value}</div>
                      <div className={`text-[11px] ${s.highlight ? 'text-stone-300' : 'text-stone-400'}`}>{s.sub}</div>
                    </div>
                  ))}
                </div>

                {/* Source Partition Strip */}
                <div className="flex flex-wrap items-center gap-1.5 border-t border-stone-100 pt-2.5 text-[11px] text-stone-500">
                  <span className="font-medium text-stone-600">Entry sources:</span>
                  {Object.entries(trace.source_counts)
                    .sort((a, b) => b[1] - a[1])
                    .map(([src, cnt]) => (
                      <span
                        key={src}
                        className="rounded border border-stone-200 bg-stone-50 px-2 py-0.5 font-mono text-stone-700"
                      >
                        {src}: {fmtInt(cnt)}
                      </span>
                    ))}
                </div>
              </section>

              {/* 2. Per-Method Breakdown (All 20 Detectors) */}
              <section className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1 rounded-lg border border-stone-200 bg-white p-0.5 text-xs">
                    {(
                      [
                        ['all', `All Methods (${trace.detectors.length})`],
                        ['hits', `Fired (${f.detectors_with_hits})`],
                        ['zero', `0 Hits (${trace.detectors.length - f.detectors_with_hits})`],
                      ] as [HitFilter, string][]
                    ).map(([k, label]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => setFilter(k)}
                        className={`rounded-md px-2.5 py-1 font-medium transition ${
                          filter === k ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center gap-1.5 text-xs text-stone-500">
                    <span>Sort:</span>
                    {(
                      [
                        ['order', 'Pipeline order'],
                        ['hits', 'Most hits'],
                        ['ms', 'Slowest ms'],
                      ] as [SortMode, string][]
                    ).map(([k, label]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => setSortMode(k)}
                        className={`rounded-md border px-2 py-1 text-xs font-medium transition ${
                          sortMode === k
                            ? 'border-stone-900 bg-stone-900 text-white'
                            : 'border-stone-200 bg-white text-stone-600 hover:border-stone-400'
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="overflow-hidden rounded-xl border border-stone-200 bg-white divide-y divide-stone-100">
                  {visibleDetectors.map((d) => {
                    const expanded = expandedFn === d.fn_name;
                    const barPct = d.raw_hits > 0 ? Math.max(6, Math.round((d.raw_hits / maxRawHits) * 100)) : 0;

                    return (
                      <div key={d.fn_name} className="transition hover:bg-stone-50/60">
                        <button
                          type="button"
                          onClick={() => setExpandedFn(expanded ? null : d.fn_name)}
                          className="flex w-full items-start justify-between gap-4 px-4 py-3 text-left"
                        >
                          <div className="flex min-w-0 flex-1 items-start gap-2.5">
                            <span className="mt-0.5 font-mono text-xs text-stone-400">
                              {String(d.index).padStart(2, '0')}
                            </span>
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="text-xs font-semibold text-stone-900">{d.name}</span>
                                <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600">
                                  {d.method_type}
                                </span>
                                <span className="text-[11px] text-stone-400">{d.family}</span>
                              </div>
                              <p className="mt-0.5 text-xs leading-relaxed text-stone-500">{d.summary}</p>
                            </div>
                          </div>

                          <div className="flex shrink-0 items-center gap-3">
                            <div className="hidden w-36 text-right sm:block">
                              <div className="font-mono text-[11px] text-stone-500 tabular-nums">
                                {fmtInt(d.rows_scanned)} →{' '}
                                <strong className={d.raw_hits > 0 ? 'text-stone-900' : 'text-stone-400'}>
                                  {d.raw_hits} {d.raw_hits === 1 ? 'hit' : 'hits'}
                                </strong>
                              </div>
                              <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-stone-100">
                                <div
                                  className={`h-full rounded-full ${d.raw_hits > 0 ? 'bg-stone-800' : 'bg-transparent'}`}
                                  style={{ width: `${barPct}%` }}
                                />
                              </div>
                            </div>

                            <span className="w-14 text-right font-mono text-[11px] text-stone-400 tabular-nums">
                              {d.elapsed_ms}ms
                            </span>

                            <span className="text-stone-300">
                              {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                            </span>
                          </div>
                        </button>

                        {expanded && (
                          <div className="border-t border-stone-100 bg-stone-50/70 px-10 py-3 space-y-2.5 text-xs">
                            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px] text-stone-500">
                              <span>
                                fn: <strong className="text-stone-700">{d.fn_name}()</strong>
                              </span>
                              <span>
                                scope: <strong className="text-stone-700">{d.scope_source}</strong> ({fmtInt(d.rows_scanned)} entries)
                              </span>
                              <span>
                                raw hits: <strong className="text-stone-700">{d.raw_hits}</strong>
                              </span>
                              <span>
                                kept after fusion: <strong className="text-stone-700">{d.surviving_leads}</strong>
                              </span>
                            </div>

                            {d.error && (
                              <div className="rounded bg-rose-50 px-2.5 py-1.5 font-mono text-rose-800">
                                Error: {d.error}
                              </div>
                            )}

                            {d.top_samples.length === 0 ? (
                              <div className="text-stone-400">
                                0 anomalies exceeded threshold on {dataset} (kept active for unseen Final datasets).
                              </div>
                            ) : (
                              <div className="space-y-1.5">
                                <div className="text-[11px] font-medium text-stone-500">
                                  Top outputs from this method:
                                </div>
                                {d.top_samples.map((s) => (
                                  <div
                                    key={s.lead_id}
                                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-stone-200 bg-white px-3 py-2"
                                  >
                                    <div className="min-w-0 flex-1">
                                      <div className="truncate font-medium text-stone-800">{s.title}</div>
                                      <div className="font-mono text-[11px] text-stone-400">
                                        score {s.score} · {fmtMoney(s.materiality)} · {s.tx_count} entries
                                      </div>
                                    </div>
                                    {s.sample_entry_id && (
                                      <button
                                        type="button"
                                        onClick={() => {
                                          onClose();
                                          onInspectEntry(s.sample_entry_id!);
                                        }}
                                        className="inline-flex shrink-0 items-center gap-1 rounded-md border border-stone-200 bg-stone-50 px-2 py-1 font-mono text-[11px] text-stone-700 hover:border-stone-900 hover:bg-white"
                                      >
                                        {s.sample_entry_id} <ArrowRight className="h-3 w-3" />
                                      </button>
                                    )}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </section>

              {/* 3. Dynamic Policy Thresholds & Empirical-Bayes VoI Posteriors */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                  <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                    Parsed Policy Thresholds (Zero Hardcoding)
                  </div>
                  <div className="space-y-1.5 font-mono text-xs text-stone-700">
                    {Object.entries(trace.policy_thresholds || {}).map(([k, v]) => (
                      <div key={k} className="flex items-center justify-between border-b border-stone-100 pb-1 last:border-0">
                        <span className="text-stone-500">{k}</span>
                        <span className="font-semibold text-stone-900">
                          {Array.isArray(v) ? v.map((x) => `$${fmtInt(x)}`).join(', ') : `$${fmtInt(Number(v))}`}
                        </span>
                      </div>
                    ))}
                  </div>
                </section>

                <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                  <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                    Adaptive Empirical-Bayes Beta(5,5) Posteriors
                  </div>
                  <div className="max-h-44 overflow-y-auto divide-y divide-stone-100 font-mono text-[11px]">
                    {Object.entries(trace.category_posteriors || {})
                      .sort((a, b) => b[1].posterior_precision - a[1].posterior_precision)
                      .map(([cat, post]) => (
                        <div key={cat} className="flex items-center justify-between py-1">
                          <span className="truncate pr-2 font-sans text-stone-700">
                            {CATEGORY_LABELS[cat] || cat}
                          </span>
                          <span className="shrink-0 tabular-nums text-stone-600">
                            <span className="text-emerald-700">{post.hits}h</span>/
                            <span className="text-stone-400">{post.misses}m</span> ·{' '}
                            <strong className="text-stone-900">{Math.round(post.posterior_precision * 100)}%</strong>
                          </span>
                        </div>
                      ))}
                  </div>
                </section>
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
};
