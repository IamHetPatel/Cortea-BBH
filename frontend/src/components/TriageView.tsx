import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Database,
  DollarSign,
  Eye,
  Flame,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Zap,
} from 'lucide-react';
import type { DatasetName, Lead, OverviewData } from '../types';

interface Props {
  dataset: DatasetName;
  overview: OverviewData | null;
  leads: Lead[];
  categories: Record<string, number>;
  loading: boolean;
  onRefresh: () => void;
  onInspectEntry: (entryId: string, autoFetch?: boolean) => void;
  onOpenGraphForTx: (txIds: string[]) => void;
  onStartCaseFromLead: (lead: Lead) => void;
}

const CAT_LABELS: Record<string, string> = {
  fictitious_receipt: '3-Way Match / Fake Receipts',
  ghost_payroll: 'Ghost Payroll',
  duplicate_payment: 'Duplicate / Bank Diversion',
  doa_violation: 'DOA / Self-Approval',
  expense_anomaly: 'Expense Structuring',
  rush_payment: 'Rush AP Payments',
  period_end_revenue: 'Cutoff / Revenue Stuffing',
  unusual_journal: 'Direct Wires / Manual JEs',
  inventory_shrinkage: 'Inventory / Stock Counts',
  payroll_anomaly: 'Payroll Jumps / Anomalies',
  split_purchases: 'Split Purchases',
  price_drift: 'Vendor Price Drift',
  expense_capitalization: 'Expense Capitalization',
  unknown_vendor: 'Unlisted Vendors',
  off_schedule_payment: 'Off-Schedule Payments',
};

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

const fmtCompact = (n: number) =>
  new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(n || 0);

export const TriageView: React.FC<Props> = ({
  overview,
  leads,
  categories,
  loading,
  onRefresh,
  onInspectEntry,
  onOpenGraphForTx,
  onStartCaseFromLead,
}) => {
  const [selectedCat, setSelectedCat] = useState<string>('');
  const [search, setSearch] = useState<string>('');
  const [onlySmokingGuns, setOnlySmokingGuns] = useState(false);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return leads.filter((l) => {
      if (selectedCat && l.category !== selectedCat) return false;
      if (onlySmokingGuns && l.smoking_guns.length === 0) return false;
      if (q && !(l.title + ' ' + l.description + ' ' + l.category).toLowerCase().includes(q)) return false;
      return true;
    });
  }, [leads, selectedCat, search, onlySmokingGuns]);

  const maxMonthlyRev = useMemo(() => {
    if (!overview?.monthly_trends?.length) return 1;
    return Math.max(...overview.monthly_trends.map((m) => Math.max(m.revenue, m.ap_spend, 1)));
  }, [overview]);

  return (
    <div className="space-y-6">
      {/* KPI Strip */}
      {overview && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center justify-between text-xs font-medium text-slate-400">
              <span>LEDGER VOLUME</span>
              <Database className="h-4 w-4 text-cyan-400" />
            </div>
            <div className="mt-2 text-2xl font-bold tracking-tight text-white">
              {overview.total_lines.toLocaleString()}
            </div>
            <div className="mt-1 text-xs text-slate-400">
              {overview.total_entries.toLocaleString()} entries · {overview.min_date} → {overview.max_date}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
            <div className="flex items-center justify-between text-xs font-medium text-slate-400">
              <span>TOTAL DOLLAR FLOW</span>
              <DollarSign className="h-4 w-4 text-emerald-400" />
            </div>
            <div className="mt-2 text-2xl font-bold tracking-tight text-white">
              ${fmtCompact(overview.total_volume)}
            </div>
            <div className="mt-1 text-xs text-slate-400">
              {overview.staff_count} staff · {overview.supplier_count} vendors · {overview.disclosure_count} disclosures
            </div>
          </div>

          <div className="rounded-xl border border-rose-900/60 bg-rose-950/20 p-4">
            <div className="flex items-center justify-between text-xs font-medium text-rose-300">
              <span>SMOKING GUNS</span>
              <Flame className="h-4 w-4 text-rose-400" />
            </div>
            <div className="mt-2 text-2xl font-bold tracking-tight text-rose-300">
              {overview.smoking_gun_count}
            </div>
            <div className="mt-1 text-xs text-rose-200/70">
              Cross-doc automated proofs · {overview.shared_account_count} shared accts
            </div>
          </div>

          <div className="rounded-xl border border-amber-900/50 bg-amber-950/20 p-4">
            <div className="flex items-center justify-between text-xs font-medium text-amber-300">
              <span>METERED PBC UNITS</span>
              <Zap className="h-4 w-4 text-amber-400" />
            </div>
            <div className="mt-2 text-2xl font-bold tracking-tight text-amber-300">
              {overview.usage?.metered_units ?? overview.cached_transactions}
            </div>
            <div className="mt-1 text-xs text-amber-200/70">
              {overview.cached_transactions} tx cached · {overview.cached_documents} PBC docs local
            </div>
          </div>

          <div className="rounded-xl border border-emerald-900/50 bg-emerald-950/20 p-4">
            <div className="flex items-center justify-between text-xs font-medium text-emerald-300">
              <span>CASES CONFIRMED</span>
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
            </div>
            <div className="mt-2 text-2xl font-bold tracking-tight text-emerald-300">
              {overview.accusations_summary.confirmed}
              <span className="ml-1.5 text-sm font-normal text-slate-400">
                / {overview.accusations_summary.total} filed
              </span>
            </div>
            <div className="mt-1 text-xs text-emerald-200/70">
              {overview.accusations_summary.wrong} false · zero-duplicate cache active
            </div>
          </div>
        </div>
      )}

      {/* Automated Smoking Guns Spotlight + Monthly Activity Mini-Chart */}
      {overview && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="rounded-xl border border-rose-500/30 bg-slate-900/90 p-4 lg:col-span-2">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Flame className="h-4 w-4 text-rose-400" />
                <h2 className="text-sm font-semibold text-white">Automated Cross-Document Smoking Guns</h2>
              </div>
              <span className="rounded-full bg-rose-500/15 px-2.5 py-0.5 text-xs font-medium text-rose-300">
                {overview.smoking_guns.length} detected in cache
              </span>
            </div>
            {overview.smoking_guns.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-700 p-4 text-xs text-slate-400">
                No smoking guns yet — fetch a 1-unit PBC bundle on a top-ranked lead below to trigger automated payroll-account, home-address, registry, and receipt-delta cross-checks.
              </div>
            ) : (
              <div className="max-h-52 space-y-2 overflow-y-auto pr-1">
                {overview.smoking_guns.map((sg, idx) => (
                  <div
                    key={idx}
                    className="flex items-start justify-between gap-3 rounded-lg border border-rose-500/25 bg-rose-950/20 px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-rose-200">{sg.label}</div>
                      <div className="mt-0.5 text-slate-300">{sg.detail}</div>
                    </div>
                    {sg.transaction_ids && sg.transaction_ids.length > 0 && (
                      <button
                        onClick={() => onInspectEntry(sg.transaction_ids![0])}
                        className="shrink-0 rounded-md border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 font-mono text-[11px] font-medium text-rose-200 transition hover:bg-rose-500/30"
                      >
                        {sg.transaction_ids[0]} →
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-white">Monthly Revenue vs AP Spend</h2>
              <span className="text-[11px] text-slate-400">0-cost DuckDB rollup</span>
            </div>
            <div className="flex h-44 items-end gap-1.5 pt-2">
              {overview.monthly_trends.map((m) => (
                <div key={m.month} className="group flex flex-1 flex-col items-center gap-1">
                  <div className="flex h-36 w-full items-end justify-center gap-0.5">
                    <div
                      title={`${m.month} Revenue: ${fmtMoney(m.revenue)}`}
                      style={{ height: `${Math.max(4, (m.revenue / maxMonthlyRev) * 100)}%` }}
                      className="w-2 rounded-t bg-cyan-400/80 transition group-hover:bg-cyan-300"
                    />
                    <div
                      title={`${m.month} AP Spend: ${fmtMoney(m.ap_spend)}`}
                      style={{ height: `${Math.max(4, (m.ap_spend / maxMonthlyRev) * 100)}%` }}
                      className="w-2 rounded-t bg-indigo-400/70 transition group-hover:bg-indigo-300"
                    />
                  </div>
                  <span className="font-mono text-[9px] text-slate-500">{m.month.slice(5)}</span>
                </div>
              ))}
            </div>
            <div className="mt-2 flex items-center justify-center gap-4 text-[11px] text-slate-400">
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-cyan-400" /> Revenue
              </span>
              <span className="flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-indigo-400" /> AP Spend
              </span>
            </div>
          </div>
        </div>
      )}

      {/* Lead Filter Toolbar */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ShieldAlert className="h-4 w-4 text-cyan-400" />
            <h2 className="text-sm font-semibold text-white">
              Prioritized Forensic Leads ({filtered.length} of {leads.length})
            </h2>
            <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] text-slate-400">
              17 Zero-Cost DuckDB Detectors
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute top-2 left-2.5 h-3.5 w-3.5 text-slate-500" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter leads, vendors, staff..."
                className="w-56 rounded-lg border border-slate-700 bg-slate-950 py-1.5 pr-3 pl-8 text-xs text-slate-100 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <button
              onClick={() => setOnlySmokingGuns((v) => !v)}
              className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                onlySmokingGuns
                  ? 'border-rose-500/60 bg-rose-500/20 text-rose-200'
                  : 'border-slate-700 bg-slate-800/70 text-slate-300 hover:border-slate-600'
              }`}
            >
              <Flame className="mr-1 inline h-3.5 w-3.5" /> Smoking Guns Only
            </button>
            <button
              onClick={onRefresh}
              disabled={loading}
              className="rounded-lg border border-slate-700 bg-slate-800/70 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
            >
              <RefreshCw className={`mr-1 inline h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> Re-Scan
            </button>
          </div>
        </div>

        {/* Category Pills */}
        <div className="mt-3 flex flex-wrap gap-1.5">
          <button
            onClick={() => setSelectedCat('')}
            className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
              selectedCat === ''
                ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/50'
                : 'bg-slate-800/80 text-slate-400 hover:text-slate-200'
            }`}
          >
            All ({leads.length})
          </button>
          {Object.entries(categories)
            .sort((a, b) => b[1] - a[1])
            .map(([cat, count]) => (
              <button
                key={cat}
                onClick={() => setSelectedCat(selectedCat === cat ? '' : cat)}
                className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                  selectedCat === cat
                    ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/50'
                    : 'bg-slate-800/80 text-slate-400 hover:text-slate-200'
                }`}
              >
                {CAT_LABELS[cat] || cat} ({count})
              </button>
            ))}
        </div>

        {/* Leads List */}
        <div className="mt-4 space-y-2.5">
          {filtered.slice(0, 60).map((lead, idx) => {
            const recTx = lead.recommended_pbc_ids[0] || lead.all_transaction_ids[0];
            const isCached = lead.uncached_rec_cost === 0 && lead.cached_rec_count > 0;
            return (
              <div
                key={lead.lead_id}
                className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 transition hover:border-slate-700"
              >
                <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-slate-500">#{idx + 1}</span>
                      <span
                        className={`rounded-md px-2 py-0.5 font-mono text-xs font-bold ${
                          lead.score >= 95
                            ? 'bg-rose-500/20 text-rose-300 ring-1 ring-rose-500/40'
                            : lead.score >= 88
                              ? 'bg-amber-500/20 text-amber-300 ring-1 ring-amber-500/40'
                              : 'bg-slate-800 text-slate-300'
                        }`}
                      >
                        SCORE {lead.score}
                      </span>
                      <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-cyan-300">
                        {CAT_LABELS[lead.category] || lead.category}
                      </span>
                      <span className="font-mono text-xs font-semibold text-emerald-300">
                        {fmtMoney(lead.materiality)}
                      </span>
                      {lead.declared_disclosure && lead.declared_disclosure.length > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-md bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-300 ring-1 ring-amber-500/30">
                          <AlertTriangle className="h-3 w-3" /> Disclosed Look-Alike Warning
                        </span>
                      )}
                      {lead.smoking_guns.length > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-md bg-rose-500/20 px-2 py-0.5 text-[11px] font-semibold text-rose-200 ring-1 ring-rose-500/40">
                          <Flame className="h-3 w-3" /> {lead.smoking_guns.length} Smoking Gun
                        </span>
                      )}
                    </div>
                    <h3 className="text-sm font-semibold text-slate-100">{lead.title}</h3>
                    <p className="text-xs leading-relaxed text-slate-400">{lead.description}</p>
                    {lead.smoking_guns.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {lead.smoking_guns.map((sg, i) => (
                          <span
                            key={i}
                            className="rounded bg-rose-950/60 px-2 py-0.5 font-mono text-[11px] text-rose-200 ring-1 ring-rose-500/30"
                          >
                            ★ {sg.label}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Action Controls */}
                  <div className="flex shrink-0 flex-wrap items-center gap-2 md:flex-col md:items-end">
                    {recTx && (
                      <button
                        onClick={() => onInspectEntry(recTx, false)}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                          isCached
                            ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-500/40 hover:bg-emerald-500/30'
                            : 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/30'
                        }`}
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Inspect {recTx}
                        <span className="rounded bg-slate-950/70 px-1.5 py-0.5 font-mono text-[10px]">
                          {isCached ? '0u cached' : `${lead.uncached_rec_cost}u PBC`}
                        </span>
                      </button>
                    )}
                    <div className="flex items-center gap-1.5">
                      {lead.cached_total_count > 0 && (
                        <button
                          onClick={() => onOpenGraphForTx(lead.all_transaction_ids)}
                          className="rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:border-cyan-500/50 hover:text-cyan-200"
                        >
                          Link Graph
                        </button>
                      )}
                      <button
                        onClick={() => onStartCaseFromLead(lead)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:border-rose-500/50 hover:text-rose-200"
                      >
                        <Sparkles className="h-3 w-3" /> Build Case <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};
