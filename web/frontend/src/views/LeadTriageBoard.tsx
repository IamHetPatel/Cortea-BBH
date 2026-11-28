import { useState } from 'react';
import {
  CheckCircle2,
  ShieldCheck,
  ArrowRight,
  Search,
  Filter,
  Sparkles,
  AlertCircle,
} from 'lucide-react';
import type { AutoClearedItem, LeadItem, SummaryResponse } from '../api/client';

interface LeadTriageBoardProps {
  summary: SummaryResponse | null;
  leads: LeadItem[];
  clearedItems: AutoClearedItem[];
  onOpenCase: (leadId: string) => void;
  onProbeLead: (txId: string, leadId: string, rationale: string) => void;
}

const TIER_STYLES: Record<string, string> = {
  A: 'bg-rose-100 text-rose-900 border-rose-300',
  B: 'bg-amber-100 text-amber-900 border-amber-300',
  C: 'bg-slate-100 text-slate-700 border-slate-300',
  D: 'bg-emerald-100 text-emerald-900 border-emerald-300',
  UNSCORED: 'bg-white text-slate-500 border-slate-200',
};

export function LeadTriageBoard({
  summary,
  leads,
  clearedItems,
  onOpenCase,
  onProbeLead,
}: LeadTriageBoardProps) {
  const [tab, setTab] = useState<'leads' | 'cleared'>('leads');
  const [familyFilter, setFamilyFilter] = useState<string>('ALL');
  const [search, setSearch] = useState('');

  const families = Array.from(new Set(leads.map((l) => l.scheme_family))).sort();
  const filteredLeads = leads.filter((l) => {
    if (familyFilter !== 'ALL' && l.scheme_family !== familyFilter) return false;
    if (search.trim()) {
      const q = search.toLowerCase();
      return (
        l.entity_label.toLowerCase().includes(q) ||
        l.entity_id.toLowerCase().includes(q) ||
        l.scheme_family.toLowerCase().includes(q) ||
        (l.suspect_name || '').toLowerCase().includes(q)
      );
    }
    return true;
  });

  const ir = summary?.ingest_report;
  const bl = summary?.baseline;
  const fn = summary?.funnel;

  return (
    <div className="mx-auto max-w-[1680px] space-y-4 p-4">
      {/* 0-Unit Ingestion & Policy Health Strip */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Trial Balance Reconciliation
          </div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="font-mono text-lg font-bold text-emerald-700">
              ${(ir?.tb_max_abs_diff ?? 0).toFixed(2)}
            </span>
            <span className="text-xs text-slate-500">({ir?.tb_accounts_checked ?? 0} accts)</span>
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {ir?.records_parsed ?? 0} records parsed · {ir?.records_errors ?? 0} errors
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Master Join Integrity
          </div>
          <div className="mt-1 font-mono text-lg font-bold text-slate-900">
            {(ir?.account_join_pct ?? 100).toFixed(0)}% / {(ir?.ap_supplier_join_pct ?? 100).toFixed(0)}%
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            CoA · Staff ({(ir?.preparer_join_pct ?? 100).toFixed(0)}%) · Customers ({(ir?.customer_join_pct ?? 100).toFixed(0)}%)
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Dynamic Policies (Zero Hardcode)
          </div>
          <div className="mt-1 font-mono text-sm font-bold text-slate-900">
            EXP: 2nd ≥${bl?.expense_second_approval_from ?? 500} · Rcpt ≥${bl?.expense_receipt_required_from ?? 60}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            POL-PAY run days: {(bl?.payment_run_weekdays || [2, 4]).join(', ')}
          </div>
        </div>

        <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3.5 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-emerald-800">
            Layer-0 Auto-Cleared (0u)
          </div>
          <div className="mt-1 flex items-baseline gap-2">
            <span className="font-mono text-lg font-bold text-emerald-900">
              {(fn?.neutralized_entries ?? 0).toLocaleString()}
            </span>
            <span className="text-xs text-emerald-700">entries neutralized</span>
          </div>
          <div className="mt-1 text-[11px] text-emerald-800">
            {fn?.lookalike_groups ?? 0} benign look-alike groups cleared free
          </div>
        </div>

        <div className="rounded-lg border border-blue-200 bg-blue-50/60 p-3.5 shadow-2xs">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-blue-900">
            Noise-to-Signal Funnel
          </div>
          <div className="mt-1 font-mono text-sm font-bold text-slate-900">
            {(fn?.total_entries ?? 0).toLocaleString()} → {fn?.total_clusters ?? 0} leads
          </div>
          <div className="mt-1 text-[11px] text-blue-900">
            {fn?.fdr_clusters ?? 0} FDR-significant · {summary?.progress.accusations_correct ?? 0} verified culprits
          </div>
        </div>
      </div>

      {/* Main Board Tabs */}
      <div className="rounded-lg border border-slate-200 bg-white shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
          <div className="flex items-center gap-2">
            <button
              onClick={() => setTab('leads')}
              className={`rounded-md px-3 py-1.5 text-xs font-bold transition ${
                tab === 'leads' ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
              }`}
            >
              Prioritized Lead Clusters ({leads.length})
            </button>
            <button
              onClick={() => setTab('cleared')}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-bold transition ${
                tab === 'cleared'
                  ? 'bg-emerald-700 text-white'
                  : 'bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200 hover:bg-emerald-100'
              }`}
            >
              <CheckCircle2 className="h-3.5 w-3.5" />
              Auto-Cleared Look-Alikes (0u) ({clearedItems.length})
            </button>
          </div>

          {tab === 'leads' && (
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Filter entity, scheme, suspect..."
                  className="w-56 rounded-md border border-slate-300 py-1.5 pl-8 pr-3 text-xs focus:border-blue-600 focus:outline-none"
                />
              </div>
              <div className="flex items-center gap-1 text-xs">
                <Filter className="h-3.5 w-3.5 text-slate-400" />
                <select
                  value={familyFilter}
                  onChange={(e) => setFamilyFilter(e.target.value)}
                  className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:border-blue-600 focus:outline-none"
                >
                  <option value="ALL">All Scheme Families</option>
                  {families.map((f) => (
                    <option key={f} value={f}>
                      {f}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
        </div>

        {/* Tab 1: Active Prioritized Lead Clusters */}
        {tab === 'leads' && (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-slate-200 bg-[#FAF9F6] text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Scheme Family</th>
                  <th className="px-4 py-2.5">Entity / Suspect</th>
                  <th className="px-4 py-2.5">0-Unit Signal Rationale</th>
                  <th className="px-4 py-2.5 text-right">CCT p / q</th>
                  <th className="px-4 py-2.5 text-right">Exposure</th>
                  <th className="px-4 py-2.5 text-center">Tier / Units</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredLeads.map((ld) => (
                  <tr key={ld.lead_id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-3 align-top">
                      <span className="inline-block rounded bg-slate-100 px-2 py-0.5 font-mono text-[10px] font-bold text-slate-800">
                        {ld.scheme_family}
                      </span>
                      <div className="mt-1 font-mono text-[10px] text-slate-400">{ld.lead_id}</div>
                    </td>
                    <td className="px-4 py-3 align-top">
                      <div className="font-bold text-slate-900">{ld.entity_label}</div>
                      <div className="font-mono text-[11px] text-slate-500">{ld.entity_id}</div>
                      {ld.suspect_name && (
                        <div className="mt-1 inline-flex items-center gap-1 rounded bg-rose-50 px-1.5 py-0.5 text-[11px] font-semibold text-rose-800 ring-1 ring-rose-200">
                          <AlertCircle className="h-3 w-3" />
                          Suspect: {ld.suspect_name}
                        </div>
                      )}
                    </td>
                    <td className="max-w-md px-4 py-3 align-top text-slate-700">
                      {ld.summaries[0]}
                    </td>
                    <td className="px-4 py-3 text-right align-top font-mono text-[11px]">
                      <div className="font-semibold text-slate-900">{ld.cct_p.toExponential(1)}</div>
                      <div className="text-slate-500">q={ld.bh_q.toFixed(3)}</div>
                    </td>
                    <td className="px-4 py-3 text-right align-top font-mono font-semibold text-slate-900">
                      ${ld.dollar_exposure.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    </td>
                    <td className="px-4 py-3 text-center align-top">
                      <span
                        className={`inline-block rounded border px-2 py-0.5 font-mono text-[11px] font-bold ${
                          TIER_STYLES[ld.evidence_tier] || TIER_STYLES.UNSCORED
                        }`}
                      >
                        {ld.evidence_tier === 'UNSCORED' ? ld.case_status : `Tier ${ld.evidence_tier}`}
                      </span>
                      <div className="mt-1 font-mono text-[10px] text-slate-500">{ld.units_spent}u spent</div>
                    </td>
                    <td className="px-4 py-3 text-right align-top">
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          onClick={() => onProbeLead(ld.first_probe_tx, ld.lead_id, ld.summaries[0] || '')}
                          className={`inline-flex items-center gap-1 rounded border px-2.5 py-1 text-[11px] font-semibold transition ${
                            ld.first_probe_cached
                              ? 'border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100'
                              : 'border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100'
                          }`}
                        >
                          <ShieldCheck className="h-3 w-3" />
                          {ld.first_probe_cached ? '0u Cached' : '+1u Probe'}
                        </button>
                        <button
                          onClick={() => onOpenCase(ld.lead_id)}
                          className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-slate-800"
                        >
                          Workpaper
                          <ArrowRight className="h-3 w-3" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 2: Auto-Cleared Look-Alikes (0u) */}
        {tab === 'cleared' && (
          <div className="overflow-x-auto">
            <div className="border-b border-emerald-200 bg-emerald-50/70 px-4 py-2.5 text-xs text-emerald-900">
              <Sparkles className="mr-1.5 inline h-3.5 w-3.5" />
              <strong>Zero-False-Accusation Layer-0 Defense:</strong> Every group below was deterministically paired &amp; cleared from `records.zip` + `ledger.csv.gz` at <strong>0 metered PBC units</strong> — preventing wasted probes and innocent traps.
            </div>
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-slate-200 bg-[#FAF9F6] text-[11px] uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Look-Alike Category</th>
                  <th className="px-4 py-2.5">Entity</th>
                  <th className="px-4 py-2.5 text-right">Entries</th>
                  <th className="px-4 py-2.5 text-right">Amount</th>
                  <th className="px-4 py-2.5">Documentary Clearing Reason</th>
                  <th className="px-4 py-2.5">Evidence Source</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {clearedItems.map((it) => (
                  <tr key={it.clear_id} className="hover:bg-emerald-50/30">
                    <td className="px-4 py-2.5 font-semibold text-emerald-900">{it.category}</td>
                    <td className="px-4 py-2.5">
                      <div className="font-semibold text-slate-900">{it.entity_name}</div>
                      <div className="font-mono text-[10px] text-slate-500">{it.entity_id}</div>
                    </td>
                    <td className="px-4 py-2.5 text-right font-mono">{it.entry_count}</td>
                    <td className="px-4 py-2.5 text-right font-mono">
                      ${it.dollar_amount.toLocaleString(undefined, { maximumFractionDigits: 2 })}
                    </td>
                    <td className="px-4 py-2.5 text-slate-700">{it.reason}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-slate-600">{it.evidence_path}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
