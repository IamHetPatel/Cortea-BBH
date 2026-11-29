import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  Cpu,
  Database,
  GitBranch,
  ListChecks,
  Play,
  RefreshCw,
  ShieldCheck,
  X,
} from 'lucide-react';
import { api } from '../api';
import { CATEGORY_LABELS } from '../leadFormatter';
import type {
  ClickHouseOlapAnalytics,
  ClickHouseQueryResult,
  DatasetName,
  EngineHypothesis,
  EngineKGCollision,
  EnginePlanRow,
  PartnersStatus,
  PipelineTrace,
} from '../types';
import { ProofSlotsCompact, ProofSlotsInteractive } from './ProofSlotsBar';

interface Props {
  dataset: DatasetName;
  open: boolean;
  onClose: () => void;
  onInspectEntry: (entryId: string) => void;
}

type DrawerTab = 'duckdb' | 'proof_engine' | 'planner' | 'clickhouse';
type HypFilter = 'all' | 'accusable' | 'open' | 'vetoed';
type HitFilter = 'all' | 'hits' | 'zero';
type SortMode = 'order' | 'hits' | 'ms';

const fmtInt = (n: number) => new Intl.NumberFormat('en-US').format(n || 0);
const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n || 0);

export const DevPipelineDrawer: React.FC<Props> = ({ dataset, open, onClose, onInspectEntry }) => {
  const [tab, setTab] = useState<DrawerTab>('duckdb');
  const [trace, setTrace] = useState<PipelineTrace | null>(null);
  const [hyps, setHyps] = useState<EngineHypothesis[]>([]);
  const [kgCollisions, setKgCollisions] = useState<EngineKGCollision[]>([]);
  const [planRows, setPlanRows] = useState<EnginePlanRow[]>([]);
  const [partners, setPartners] = useState<PartnersStatus | null>(null);
  const [chAnalytics, setChAnalytics] = useState<ClickHouseOlapAnalytics | null>(null);
  const [chLoading, setChLoading] = useState(false);
  const [sqlInput, setSqlInput] = useState('');
  const [sqlResult, setSqlResult] = useState<ClickHouseQueryResult | null>(null);
  const [sqlRunning, setSqlRunning] = useState(false);
  const [sqlError, setSqlError] = useState<string | null>(null);
  const [hypFilter, setHypFilter] = useState<HypFilter>('accusable');
  const [expandedHypId, setExpandedHypId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<HitFilter>('all');
  const [sortMode, setSortMode] = useState<SortMode>('order');
  const [expandedFn, setExpandedFn] = useState<string | null>(null);

  const loadClickHouse = (refresh = false) => {
    setChLoading(true);
    api
      .getClickHouseAnalytics(dataset, refresh)
      .then((res) => {
        setChAnalytics(res);
        if (!sqlInput && res.preset_queries?.[0]?.sql) {
          setSqlInput(res.preset_queries[0].sql);
        }
      })
      .catch(() => setChAnalytics(null))
      .finally(() => setChLoading(false));
  };

  const handleRunSql = async (queryOverride?: string) => {
    const q = (queryOverride ?? sqlInput).trim();
    if (!q) return;
    if (queryOverride) setSqlInput(queryOverride);
    setSqlRunning(true);
    setSqlError(null);
    try {
      const res = await api.runClickHouseQuery(dataset, q);
      setSqlResult(res);
    } catch (e: any) {
      setSqlError(e.message || 'Query failed');
      setSqlResult(null);
    } finally {
      setSqlRunning(false);
    }
  };

  const loadTrace = () => {
    setLoading(true);
    setError(null);
    Promise.all([
      api.getPipeline(dataset),
      api.getEngineHypotheses(dataset, { limit: 100 }).catch(() => null),
      api.getEngineKGCollisions(dataset, { limit: 25 }).catch(() => null),
      api.getEnginePlan(dataset, 20).catch(() => null),
      api.getPartnersStatus().catch(() => null),
    ])
      .then(([pipeRes, hypRes, kgRes, planRes, partnerRes]) => {
        setTrace(pipeRes);
        setHyps(hypRes?.hypotheses || []);
        setKgCollisions(kgRes?.collisions || []);
        setPlanRows(planRes?.plan || []);
        setPartners(partnerRes);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (open && tab === 'clickhouse' && !chAnalytics && !chLoading) {
      loadClickHouse(false);
    }
  }, [open, tab, dataset]);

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

  const visibleHyps = useMemo(() => {
    if (hypFilter === 'all') return hyps;
    return hyps.filter((h) => h.status === hypFilter);
  }, [hyps, hypFilter]);

  if (!open) return null;

  const f = trace?.funnel;
  const het = trace?.het_engine;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-stone-900/35 backdrop-blur-[1px] animate-fp-backdrop"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Dev Pipeline Inspector"
        className="flex h-full w-full max-w-4xl flex-col border-l border-stone-200 bg-[#FAFAF9] shadow-2xl animate-fp-drawer-right"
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
              Running DuckDB detectors &amp; loading 5-Slot Proof Engine...
            </div>
          ) : trace && f ? (
            <>
              {/* Clean Engine View Switcher */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex rounded-lg border border-stone-200 bg-white p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setTab('duckdb')}
                    className={`rounded-md px-3 py-1.5 font-medium transition ${
                      tab === 'duckdb' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
                    }`}
                  >
                    DuckDB Pipeline ({trace.detectors.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setTab('proof_engine')}
                    className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
                      tab === 'proof_engine' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
                    }`}
                  >
                    <ShieldCheck className="h-3.5 w-3.5" />
                    5-Slot Proof Engine &amp; KG
                    {het?.ready && (
                      <span
                        className={`rounded px-1.5 py-0.2 font-mono text-[10px] ${
                          tab === 'proof_engine' ? 'bg-white/20 text-white' : 'bg-rose-50 text-rose-700'
                        }`}
                      >
                        {het.accusable_count} accusable
                      </span>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => setTab('planner')}
                    className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
                      tab === 'planner' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
                    }`}
                  >
                    <ListChecks className="h-3.5 w-3.5" />
                    Engine Planner ({planRows.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setTab('clickhouse')}
                    className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
                      tab === 'clickhouse' ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
                    }`}
                  >
                    <Database className="h-3.5 w-3.5" />
                    ClickHouse OLAP
                  </button>
                </div>

                {partners && (
                  <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-mono">
                    <span
                      className={`rounded-full border px-2 py-0.5 ${
                        partners.clickhouse.available
                          ? 'border-amber-200 bg-amber-50 text-amber-900'
                          : 'border-stone-200 bg-stone-50 text-stone-500'
                      }`}
                    >
                      ClickHouse {partners.clickhouse.chdb_version ? `chDB ${partners.clickhouse.chdb_version}` : partners.clickhouse.mode}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 ${
                        partners.aikido.active
                          ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                          : 'border-stone-200 bg-stone-50 text-stone-600'
                      }`}
                    >
                      Aikido Zen: {partners.aikido.active ? partners.aikido.mode : partners.aikido.installed ? 'ready' : 'off'}
                    </span>
                    <span className="rounded-full border border-stone-200 bg-stone-50 px-2 py-0.5 text-stone-700">
                      Vonage OAuth {partners.vonage.configured ? 'Live' : 'Dev'}
                    </span>
                    <span className="rounded-full border border-stone-200 bg-stone-50 px-2 py-0.5 text-stone-700">
                      Gemini {partners.gemini.configured ? 'Ready' : 'Off'}
                    </span>
                  </div>
                )}
              </div>

              {tab === 'duckdb' && (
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
              )}

              {tab === 'proof_engine' && (
                <div className="space-y-5">
                  {/* Het Engine KPI Strip */}
                  <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                          Deterministic 5-Slot Proof Engine (`engine/`)
                        </div>
                        <p className="mt-0.5 text-xs text-stone-500">
                          Zero LLM in detection, scoring, planning, or gating. Accusable requires all 5 slots (S1–S5) filled and 0 vetoes.
                        </p>
                      </div>
                      <span className="font-mono text-xs text-stone-500 tabular-nums">
                        {het?.ready ? `${fmtInt(het.documents_held)} docs held · ${het.kg_collisions_count} KG collisions` : 'Not indexed yet'}
                      </span>
                    </div>

                    {het?.ready && (
                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                        {[
                          { label: 'Accusable (5/5)', val: het.accusable_count, tone: 'bg-rose-50 border-rose-200 text-rose-900' },
                          { label: 'Open Hypotheses', val: het.open_count, tone: 'bg-stone-50 border-stone-200 text-stone-900' },
                          { label: 'Vetoed (Protected)', val: het.vetoed_count, tone: 'bg-emerald-50 border-emerald-200 text-emerald-900' },
                          { label: 'KG Collisions', val: het.kg_collisions_count, tone: 'bg-amber-50 border-amber-200 text-amber-900' },
                        ].map((k) => (
                          <div key={k.label} className={`rounded-lg border px-3 py-2.5 ${k.tone}`}>
                            <div className="text-[11px] font-medium opacity-75">{k.label}</div>
                            <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums">{k.val}</div>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>

                  {/* Ranked Hypotheses with S1..S5 Slots */}
                  <section className="space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1 rounded-lg border border-stone-200 bg-white p-0.5 text-xs">
                        {(
                          [
                            ['accusable', `Accusable (${hyps.filter((h) => h.status === 'accusable').length})`],
                            ['vetoed', `Vetoed (${hyps.filter((h) => h.status === 'vetoed').length})`],
                            ['open', `Open (${hyps.filter((h) => h.status === 'open').length})`],
                            ['all', `All (${hyps.length})`],
                          ] as [HypFilter, string][]
                        ).map(([k, label]) => (
                          <button
                            key={k}
                            type="button"
                            onClick={() => setHypFilter(k)}
                            className={`rounded-md px-2.5 py-1 font-medium transition ${
                              hypFilter === k ? 'bg-stone-900 text-white' : 'text-stone-600 hover:text-stone-900'
                            }`}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="overflow-hidden rounded-xl border border-stone-200 bg-white divide-y divide-stone-100">
                      {visibleHyps.length === 0 ? (
                        <div className="py-10 text-center text-xs text-stone-500">
                          No hypotheses in this filter.
                        </div>
                      ) : (
                        visibleHyps.slice(0, 40).map((h) => {
                          const exp = expandedHypId === h.id;
                          return (
                            <div key={h.id} className="transition hover:bg-stone-50/60">
                              <button
                                type="button"
                                onClick={() => setExpandedHypId(exp ? null : h.id)}
                                className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
                              >
                                <div className="min-w-0 flex-1">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-semibold text-xs text-stone-900">
                                      {h.person?.name || h.person?.id || 'Placeholder'}
                                    </span>
                                    <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600">
                                      {h.act}
                                    </span>
                                    {h.party && (
                                      <span className="truncate text-[11px] text-stone-500">{h.party}</span>
                                    )}
                                  </div>
                                  {h.person?.title && (
                                    <div className="mt-0.5 text-[11px] text-stone-400">{h.person.title}</div>
                                  )}
                                </div>
                                <div className="flex shrink-0 items-center gap-3">
                                  <ProofSlotsCompact slots={h.slots} vetoes={h.vetoes} status={h.status} />
                                  <span className="w-16 text-right font-mono text-[11px] text-stone-600 tabular-nums">
                                    {h.score_db > 0 ? '+' : ''}
                                    {h.score_db.toFixed(1)} dB
                                  </span>
                                  <span className="text-stone-300">
                                    {exp ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                                  </span>
                                </div>
                              </button>

                              {exp && (
                                <div className="border-t border-stone-100 bg-stone-50/70 px-4 py-3 space-y-2.5">
                                  <ProofSlotsInteractive
                                    slots={h.slots}
                                    slotDetails={h.slot_details}
                                    vetoDetails={h.veto_details}
                                    onSelectEntry={(eid) => {
                                      onClose();
                                      onInspectEntry(eid);
                                    }}
                                  />
                                  {h.entry_numbers.length > 0 && (
                                    <div className="flex flex-wrap items-center gap-1.5 pt-1 text-[11px]">
                                      <span className="text-stone-500">Cited entries:</span>
                                      {h.entry_numbers.slice(0, 6).map((eid) => (
                                        <button
                                          key={eid}
                                          type="button"
                                          onClick={() => {
                                            onClose();
                                            onInspectEntry(eid);
                                          }}
                                          className="inline-flex items-center gap-1 rounded border border-stone-200 bg-white px-2 py-0.5 font-mono text-[11px] text-stone-700 hover:border-stone-900"
                                        >
                                          {eid} <ArrowRight className="h-2.5 w-2.5" />
                                        </button>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          );
                        })
                      )}
                    </div>
                  </section>

                  {/* Knowledge Graph Collisions */}
                  <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-stone-600 uppercase">
                        <GitBranch className="h-3.5 w-3.5 text-rose-700" />
                        Knowledge Graph Collisions ({kgCollisions.length})
                      </div>
                      <span className="font-mono text-[11px] text-stone-400">
                        Shared bank accounts &amp; addresses with field provenance
                      </span>
                    </div>
                    {kgCollisions.length === 0 ? (
                      <div className="text-xs text-stone-500">No shared-entity collisions in held documents yet.</div>
                    ) : (
                      <div className="space-y-2">
                        {kgCollisions.map((c, idx) => (
                          <div
                            key={`${c.key.id}-${idx}`}
                            className="rounded-lg border border-stone-200 bg-stone-50/70 p-3 text-xs space-y-1.5"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-semibold text-stone-900">
                                {c.key.label}{' '}
                                <span className="ml-1 rounded bg-white px-1.5 py-0.5 font-mono text-[10px] font-normal text-stone-600 border border-stone-200">
                                  {c.kind} · {c.strength}
                                </span>
                              </span>
                              <span className="font-mono text-[11px] text-stone-500">score {c.score}</span>
                            </div>
                            <p className="text-stone-700 leading-relaxed">{c.summary}</p>
                            {c.entries.length > 0 && (
                              <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                                {c.entries.slice(0, 5).map((eid) => (
                                  <button
                                    key={eid}
                                    type="button"
                                    onClick={() => {
                                      onClose();
                                      onInspectEntry(eid);
                                    }}
                                    className="inline-flex items-center gap-1 rounded border border-stone-200 bg-white px-1.5 py-0.5 font-mono text-[10px] text-stone-700 hover:border-stone-900"
                                  >
                                    {eid} <ArrowRight className="h-2.5 w-2.5" />
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </section>

                  {/* 8 Final-Only Scheme Detectors (`engine/detect_more.py`) */}
                  {het?.final_only_detectors && het.final_only_detectors.length > 0 && (
                    <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                      <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                        8 Final-Only Scheme Detectors (`engine/detect_more.py`, Active for Unseen Final)
                      </div>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {het.final_only_detectors.map((d) => (
                          <div key={d.name} className="rounded-lg border border-stone-100 bg-stone-50/70 px-3 py-2">
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-xs font-semibold text-stone-800">{d.label}</span>
                              <span className="font-mono text-[10px] text-stone-400">{d.name}</span>
                            </div>
                            <p className="mt-0.5 text-[11px] text-stone-500">{d.desc}</p>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}
                </div>
              )}

              {tab === 'planner' && (
                <section className="space-y-3">
                  <div className="rounded-xl border border-stone-200 bg-white p-4">
                    <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                      Deterministic Slot-Filling Request Planner (`engine/planner.py`)
                    </div>
                    <p className="mt-1 text-xs text-stone-500">
                      Picks the cheapest unheld 1-unit entry whose documents fill the next empty proof slot (S1–S5), capping spend at 4u/hypothesis and 6u/person, and stopping once accusable or vetoed.
                    </p>
                  </div>

                  <div className="overflow-hidden rounded-xl border border-stone-200 bg-white divide-y divide-stone-100">
                    {planRows.length === 0 ? (
                      <div className="py-12 text-center text-xs text-stone-500">
                        No open slot-filling requests recommended right now.
                      </div>
                    ) : (
                      planRows.map((row, idx) => (
                        <div
                          key={`${row.entry_number}-${idx}`}
                          className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs hover:bg-stone-50/60"
                        >
                          <div className="min-w-0 flex-1 space-y-0.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono font-semibold text-stone-900">{row.entry_number}</span>
                              <span className="rounded bg-stone-900 px-1.5 py-0.5 font-mono text-[10px] text-white">
                                Target {row.slot}
                              </span>
                              <span className="font-medium text-stone-800">
                                {row.person?.name || row.party || `Hypothesis #${row.hypothesis_id}`}
                              </span>
                              {row.pbc_cached && (
                                <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-800">
                                  Cached (0u)
                                </span>
                              )}
                            </div>
                            <p className="text-[11px] text-stone-500">{row.reason}</p>
                          </div>
                          <div className="flex shrink-0 items-center gap-2">
                            <span className="font-mono text-[11px] text-stone-500 tabular-nums">
                              score {Number(row.score).toFixed(2)}
                            </span>
                            <button
                              type="button"
                              onClick={() => {
                                onClose();
                                onInspectEntry(row.entry_number);
                              }}
                              className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-stone-50 px-2 py-1 font-mono text-[11px] text-stone-700 hover:border-stone-900 hover:bg-white"
                            >
                              Inspect <ArrowRight className="h-3 w-3" />
                            </button>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </section>
              )}

              {tab === 'clickhouse' && (
                <div className="space-y-5">
                  <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2 text-xs font-semibold tracking-wide text-stone-600 uppercase">
                          <Database className="h-3.5 w-3.5 text-amber-600" />
                          ClickHouse Embedded chDB OLAP &amp; Agent Observability
                        </div>
                        <p className="mt-0.5 text-xs text-stone-500">
                          Real-time vectorized ClickHouse SQL analytics (`quantileExact`, `uniqExact`, Benford divergence) and persistent `MergeTree` agent telemetry.
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => loadClickHouse(true)}
                        disabled={chLoading}
                        className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-600 hover:border-stone-400 hover:text-stone-900 disabled:opacity-40"
                      >
                        <RefreshCw className={`h-3 w-3 ${chLoading ? 'animate-spin' : ''}`} /> Recompute OLAP
                      </button>
                    </div>

                    {chLoading && !chAnalytics ? (
                      <div className="py-10 text-center text-xs text-stone-500">
                        Running ClickHouse chDB OLAP queries over {dataset} ledger...
                      </div>
                    ) : chAnalytics?.available ? (
                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                        {[
                          {
                            label: 'ClickHouse Engine',
                            val: chAnalytics.engine?.chdb_version ? `chDB ${chAnalytics.engine.chdb_version}` : 'ClickHouse',
                            sub: chAnalytics.engine?.cloud_configured ? 'Cloud + Local chDB' : 'Embedded C++ OLAP',
                          },
                          {
                            label: 'Rows Scanned',
                            val: fmtInt(chAnalytics.query_stats?.rows_read || 0),
                            sub: `${chAnalytics.elapsed_ms || 0} ms total`,
                          },
                          {
                            label: 'Throughput',
                            val: `${fmtInt(chAnalytics.query_stats?.throughput_rows_per_sec || 0)}/s`,
                            sub: chAnalytics.query_stats?.ledger_file || 'ledger.csv',
                          },
                          {
                            label: 'Benford Conformity',
                            val: `MAD ${chAnalytics.benford?.mad ?? 0}`,
                            sub: chAnalytics.benford?.conformity || '',
                          },
                        ].map((k) => (
                          <div key={k.label} className="rounded-lg border border-stone-200 bg-stone-50/70 px-3 py-2.5">
                            <div className="text-[11px] font-medium text-stone-500">{k.label}</div>
                            <div className="mt-0.5 font-mono text-sm font-semibold text-stone-900 tabular-nums">
                              {k.val}
                            </div>
                            <div className="truncate text-[10px] text-stone-400">{k.sub}</div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                        {chAnalytics?.error || 'ClickHouse OLAP unavailable for this dataset.'}
                      </div>
                    )}
                  </section>

                  {chAnalytics?.available && chAnalytics.benford && (
                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                      {/* Benford First-Digit Divergence */}
                      <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-semibold tracking-wide text-stone-600 uppercase">
                            Benford&apos;s Law (ClickHouse SQL)
                          </span>
                          <span className="font-mono text-[11px] text-stone-500">
                            χ² = {chAnalytics.benford.chi_squared} · n = {fmtInt(chAnalytics.benford.sample_entries)}
                          </span>
                        </div>
                        <div className="space-y-1.5">
                          {chAnalytics.benford.digits.map((d) => {
                            const maxPct = 35;
                            const obsW = Math.min(100, Math.round((d.observed_pct / maxPct) * 100));
                            const expW = Math.min(100, Math.round((d.expected_pct / maxPct) * 100));
                            const spike = Math.abs(d.delta_pct) >= 2.5;
                            return (
                              <div key={d.digit} className="flex items-center gap-2 text-[11px]">
                                <span className="w-4 font-mono font-semibold text-stone-700">{d.digit}</span>
                                <div className="relative h-3 flex-1 overflow-hidden rounded bg-stone-100">
                                  <div
                                    className={`h-full rounded ${spike ? 'bg-rose-500/80' : 'bg-stone-800/85'}`}
                                    style={{ width: `${obsW}%` }}
                                  />
                                  <div
                                    className="absolute top-0 bottom-0 w-0.5 bg-amber-500"
                                    style={{ left: `${expW}%` }}
                                    title={`Expected: ${d.expected_pct}%`}
                                  />
                                </div>
                                <span className="w-24 text-right font-mono tabular-nums text-stone-600">
                                  {d.observed_pct.toFixed(1)}%{' '}
                                  <span className={spike ? 'text-rose-700 font-semibold' : 'text-stone-400'}>
                                    ({d.delta_pct > 0 ? '+' : ''}
                                    {d.delta_pct.toFixed(1)})
                                  </span>
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </section>

                      {/* Real-Time Agent & Audit Telemetry (ClickHouse MergeTree) */}
                      <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                        <div className="flex items-center justify-between text-xs">
                          <span className="inline-flex items-center gap-1.5 font-semibold tracking-wide text-stone-600 uppercase">
                            <Activity className="h-3.5 w-3.5 text-emerald-700" />
                            MergeTree Agent Telemetry
                          </span>
                          <span className="font-mono text-[11px] text-stone-500">
                            {chAnalytics.telemetry?.total_events || 0} events
                          </span>
                        </div>
                        {chAnalytics.telemetry?.by_event_type?.length ? (
                          <div className="divide-y divide-stone-100 text-xs">
                            {chAnalytics.telemetry.by_event_type.map((ev) => (
                              <div key={ev.event_type} className="flex items-center justify-between py-1.5">
                                <span className="font-mono text-stone-800">{ev.event_type}</span>
                                <span className="font-mono text-[11px] text-stone-500 tabular-nums">
                                  {ev.events}x · P50 {ev.p50_ms}ms · P95 {ev.p95_ms}ms · {ev.cache_hits} cached
                                </span>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <p className="text-xs text-stone-500">
                            Telemetry events appear here in real time as OLAP queries, PBC fetches, and SQL explorations execute.
                          </p>
                        )}
                      </section>
                    </div>
                  )}

                  {/* Per-Source Exact Quantiles Table */}
                  {chAnalytics?.available && chAnalytics.sources && chAnalytics.sources.length > 0 && (
                    <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                      <div className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                        Source Quantile Distribution (`quantileExact` + Control Bypass Counts)
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="border-b border-stone-200 text-[11px] text-stone-500">
                              <th className="py-1.5 pr-3 font-medium">Source</th>
                              <th className="py-1.5 px-2 text-right font-medium">Entries</th>
                              <th className="py-1.5 px-2 text-right font-medium">P50</th>
                              <th className="py-1.5 px-2 text-right font-medium">P95</th>
                              <th className="py-1.5 px-2 text-right font-medium">Max</th>
                              <th className="py-1.5 pl-2 text-right font-medium">Self-Appr.</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-stone-100 font-mono text-[11px] tabular-nums">
                            {chAnalytics.sources.slice(0, 10).map((s) => (
                              <tr key={s.source} className="hover:bg-stone-50/70">
                                <td className="py-1.5 pr-3 font-sans font-medium text-stone-800">{s.source}</td>
                                <td className="py-1.5 px-2 text-right text-stone-700">{fmtInt(s.entries)}</td>
                                <td className="py-1.5 px-2 text-right text-stone-600">{fmtMoney(s.p50_debit)}</td>
                                <td className="py-1.5 px-2 text-right text-stone-700">{fmtMoney(s.p95_debit)}</td>
                                <td className="py-1.5 px-2 text-right text-stone-900">{fmtMoney(s.max_debit)}</td>
                                <td className="py-1.5 pl-2 text-right">
                                  <span
                                    className={
                                      Number(s.self_approved_entries) > 0
                                        ? 'font-semibold text-rose-700'
                                        : 'text-stone-400'
                                    }
                                  >
                                    {s.self_approved_entries}
                                  </span>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </section>
                  )}

                  {/* Interactive Read-Only ClickHouse SQL Runner */}
                  <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-xs font-semibold tracking-wide text-stone-600 uppercase">
                        Live Read-Only ClickHouse SQL Explorer (`FROM ledger`)
                      </div>
                      <span className="font-mono text-[10px] text-stone-400">
                        SELECT / WITH only · Aikido-hardened sandbox
                      </span>
                    </div>

                    {chAnalytics?.preset_queries && (
                      <div className="flex flex-wrap gap-1.5">
                        {chAnalytics.preset_queries.map((pq) => (
                          <button
                            key={pq.id}
                            type="button"
                            onClick={() => handleRunSql(pq.sql)}
                            className="rounded-md border border-stone-200 bg-stone-50 px-2.5 py-1 text-[11px] font-medium text-stone-700 transition hover:border-stone-900 hover:bg-white"
                          >
                            {pq.label}
                          </button>
                        ))}
                      </div>
                    )}

                    <div className="space-y-2">
                      <textarea
                        rows={3}
                        value={sqlInput}
                        onChange={(e) => setSqlInput(e.target.value)}
                        placeholder='SELECT toString("Source") AS source, count() AS rows FROM ledger GROUP BY source ORDER BY rows DESC LIMIT 10'
                        className="w-full rounded-lg border border-stone-200 bg-stone-50/50 p-2.5 font-mono text-xs text-stone-800 focus:border-stone-900 focus:bg-white focus:outline-none"
                      />
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] text-stone-400">
                          {sqlResult
                            ? `${sqlResult.engine} · ${sqlResult.row_count} rows returned · ${fmtInt(sqlResult.rows_read)} scanned in ${sqlResult.elapsed_ms}ms`
                            : 'Click any preset above or run a custom ClickHouse SELECT query'}
                        </span>
                        <button
                          type="button"
                          disabled={sqlRunning || !sqlInput.trim()}
                          onClick={() => handleRunSql()}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-stone-800 disabled:opacity-40"
                        >
                          <Play className="h-3 w-3" /> {sqlRunning ? 'Running...' : 'Run ClickHouse SQL'}
                        </button>
                      </div>
                    </div>

                    {sqlError && (
                      <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 font-mono text-xs text-rose-800">
                        {sqlError}
                      </div>
                    )}

                    {sqlResult && sqlResult.columns.length > 0 && (
                      <div className="max-h-60 overflow-auto rounded-lg border border-stone-200">
                        <table className="w-full text-left text-[11px]">
                          <thead className="sticky top-0 bg-stone-100 text-stone-600">
                            <tr>
                              {sqlResult.columns.map((col) => (
                                <th key={col} className="px-2.5 py-1.5 font-mono font-semibold">
                                  {col}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-stone-100 font-mono">
                            {sqlResult.rows.map((row, rIdx) => (
                              <tr key={rIdx} className="hover:bg-stone-50">
                                {sqlResult.columns.map((col) => (
                                  <td key={col} className="px-2.5 py-1.5 text-stone-700 whitespace-nowrap">
                                    {String(row[col] ?? '')}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </section>
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
};
