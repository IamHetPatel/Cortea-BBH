import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Database,
  Eye,
  Filter,
  Flame,
  GitBranch,
  Layers,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { api } from '../api';
import type { DatasetName, SmokingGun } from '../types';

interface Props {
  dataset: DatasetName;
  onInspectEntry: (entryId: string) => void;
}

interface GlassBoxData {
  dataset: string;
  funnel: {
    ledger_lines: number;
    ledger_entries: number;
    detectors_run: number;
    leads_flagged: number;
    critical_leads: number;
    pbc_tx_fetched: number;
    pbc_pct_of_entries: number;
    smoking_guns: number;
    confirmed_cases: number;
  };
  detector_breakdown: { category: string; count: number }[];
  charts: {
    expense_cliff: {
      name: string;
      person_id: string;
      under_500_nonround: number;
      over_500: number;
      total_claims: number;
      total_amount: number;
      sample_entry: string;
    }[];
    payroll_scatter: {
      employee_no: string;
      person_id: string;
      name: string;
      title: string;
      slips: number;
      variability_ratio: number;
      med_gross: number;
      z_score: number;
      sample_entry: string;
      is_flat_outlier: boolean;
    }[];
    three_way_match: {
      supplier: string;
      manual_count: number;
      avg_days_to_pay: number;
      total_amount: number;
      sample_entry: string;
    }[];
    self_approvals: {
      name: string;
      person_id: string;
      delegated_count: number;
      unauthorized_count: number;
      unauthorized_wires: number;
      unauthorized_amount: number;
      sample_unauthorized: string | null;
    }[];
    tweaked_duplicates: {
      supplier: string;
      score: number;
      materiality: number;
      title: string;
      sample_entry: string;
      has_smoking_gun: boolean;
    }[];
  };
  smoking_guns: SmokingGun[];
}

type SchemeTab = 'payroll' | 'three_way' | 'expense' | 'delegation' | 'duplicates';

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n || 0);

const SCHEMES: {
  key: SchemeTab;
  title: string;
  short: string;
  erpRight: string;
  sqlInvariant: string;
  pbcProof: string;
  trapTitle: string;
  trapDetail: string;
}[] = [
  {
    key: 'payroll',
    title: 'Ghost Employees (Flat-Pay + Salary Z-Score)',
    short: 'Ghost Payroll',
    erpRight: 'create employee record + edit payroll bank details',
    sqlInvariant:
      'In hourly roles (>=75% peers have variable monthly overtime), flag employees with flat gross pay (<=2 unique amounts) AND/OR median salary >= +3.0σ above same-title peers.',
    pbcProof:
      'entry_change_history reveals HR creator; payee_setup First payment joins back to DuckDB Payroll -> exposes creator’s own payroll bank account!',
    trapTitle: 'Look-Alike Filter: Authorized Severance & Rehires',
    trapDetail:
      'Leavers with large final paychecks or spouse joint accounts have documented HR-XXXXX severance references on personnel_file — filtered out before accusing.',
  },
  {
    key: 'three_way',
    title: 'Fictitious Goods Receipts (3-Way Match Bypass + Rush Pay)',
    short: '3-Way Match Bypass',
    erpRight: 'request supplier onboarding + accept goods and services',
    sqlInvariant:
      'Under POL-PROC, goods invoices < $25k auto-match (approver = blank). Missing stores logs force manual approval (approver != "") — sort by shortest Days-to-Pay vs 30d terms.',
    pbcProof:
      'goods_receipt shows "Stores log entry: None recorded"; account_holder/payee_setup address disagrees with registry_extract AND matches employee’s exact personal Home address in personnel_file!',
    trapTitle: 'Look-Alike Filter: Direct-to-Site Delivery to Real Vendor',
    trapDetail:
      'Legitimate direct-to-site deliveries (e.g. Monwell Optics) still pay into the vendor’s supplier-master bank account matching the corporate registry address.',
  },
  {
    key: 'expense',
    title: 'Expense Structuring Under $500 2nd-Approval Wall',
    short: 'Expense Cliff',
    erpRight: 'submit expense claims (POL-EXP $60 / $500 thresholds)',
    sqlInvariant:
      'Exclude round-dollar travel per-diems (amount != FLOOR(amount)), then compare non-round claims in $450–$499.99 against $500–$599.99 to expose structuring cliffs.',
    pbcProof:
      'Compare claim_form Total claimed (minus documented no-receipt allowances) against parsed/OCR expense_receipt totals -> flags exact dollar inflation (e.g. $499.20 vs $395.63).',
    trapTitle: 'Look-Alike Filter: Travel Per-Diems & Unparsed OCR JPGs',
    trapDetail:
      'High-spending sales reps claim round-dollar per-diems ("no receipt required"); cropped image receipts trigger "needs visual review" instead of a false smoking gun.',
  },
  {
    key: 'delegation',
    title: 'Self-Approved Wires Outside Written Delegations',
    short: 'DOA / Delegations',
    erpRight: 'post manual journals + set journal approval outside workflow',
    sqlInvariant:
      'Find all entries where preparer_id == approver_id, then anti-join delegations/all.csv (posting_date NOT BETWEEN valid_from AND valid_to) to isolate unauthorized mid-month overrides.',
    pbcProof:
      'entry_change_history proves "Approval route: override"; payee_setup First payment joins back to DuckDB Payroll -> proves "retainer" wire went to preparer’s own payroll account!',
    trapTitle: 'Look-Alike Filter: Authorized Delegated Self-Approvals',
    trapDetail:
      'Finance managers holding active written delegations in delegations/all.csv legitimately self-approve wires to incorporated third-party LLCs — scored lower & flagged as delegated.',
  },
  {
    key: 'duplicates',
    title: 'Supplier Bank Notice Hijacking + Tweaked Duplicates',
    short: 'Bank Diversion',
    erpRight: 'file supplier bank notice + accept goods and services',
    sqlInvariant:
      'Pair unvoided AP invoices for the same supplier & exact amount within 21 days carrying tweaked suffixes (R, -1, -A, /2), and confirm both were disbursed in Cash Disbursements.',
    pbcProof:
      'vendor_change_history / entry_change_history exposes who filed bank_notice; account_holder shows an individual’s personal account whose address disagrees with vendor registry_extract!',
    trapTitle: 'Look-Alike Filter: Sloppy AP Clerk With $0 Personal Gain',
    trapDetail:
      'An AP specialist clicking "dup_check: overridden" following a manager’s email is NOT the fraudster — trace the bank_notice filer & beneficiary account holder!',
  },
];

export const GlassBoxView: React.FC<Props> = ({ dataset, onInspectEntry }) => {
  const [data, setData] = useState<GlassBoxData | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeScheme, setActiveScheme] = useState<SchemeTab>('payroll');
  const [hoveredDot, setHoveredDot] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    api
      .getGlassBox(dataset)
      .then((res) => setData(res))
      .finally(() => setLoading(false));
  }, [dataset]);

  if (loading || !data) {
    return (
      <div className="py-16 text-center text-sm text-slate-400">
        Computing live Glass-Box visual telemetry from DuckDB...
      </div>
    );
  }

  const schemeMeta = SCHEMES.find((s) => s.key === activeScheme)!;
  const f = data.funnel;

  const renderSchemeChart = () => {
    if (activeScheme === 'payroll') {
      // Interactive SVG Scatter Plot: X = Pay Variability (0..1), Y = Salary Z-Score (-2..+6)
      const pts = data.charts.payroll_scatter;
      const W = 620;
      const H = 290;
      const padL = 52;
      const padR = 24;
      const padT = 22;
      const padB = 38;
      const maxZ = Math.max(5.5, ...pts.map((p) => p.z_score + 0.5));
      const minZ = Math.min(-2, ...pts.map((p) => p.z_score - 0.5));
      const xScale = (v: number) => padL + v * (W - padL - padR);
      const yScale = (z: number) => padT + ((maxZ - z) / (maxZ - minZ)) * (H - padT - padB);

      const zoneX = xScale(0.32);
      const zoneY = yScale(2.5);

      return (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Live DuckDB Scatter: <strong className="text-slate-200">Pay Variability Ratio</strong> (x) vs{' '}
              <strong className="text-slate-200">Same-Title Salary Z-Score</strong> (y)
            </span>
            <span className="font-mono text-[11px] text-rose-300">Top-left crimson zone = Flat-Pay Ghost Outliers</span>
          </div>
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full rounded-xl border border-slate-800 bg-slate-950">
            {/* Ghost Risk Quadrant */}
            <rect
              x={padL}
              y={padT}
              width={zoneX - padL}
              height={Math.max(10, zoneY - padT)}
              fill="#f43f5e"
              fillOpacity="0.12"
              stroke="#f43f5e"
              strokeOpacity="0.45"
              strokeDasharray="4,3"
            />
            <text x={padL + 8} y={padT + 15} fill="#fda4af" fontSize="10" fontWeight="600">
              GHOST RISK ZONE (Flat Pay + &gt;2.5σ)
            </text>

            {/* Gridlines */}
            {[0, 2, 4].map((zv) => {
              const y = yScale(zv);
              return (
                <g key={zv}>
                  <line x1={padL} y1={y} x2={W - padR} y2={y} stroke="#1e293b" strokeWidth="1" />
                  <text x={padL - 8} y={y + 3} textAnchor="end" fill="#64748b" fontSize="10" fontFamily="monospace">
                    {zv > 0 ? `+${zv}σ` : `${zv}σ`}
                  </text>
                </g>
              );
            })}
            {[0, 0.5, 1].map((xv) => {
              const x = xScale(xv);
              return (
                <g key={xv}>
                  <line x1={x} y1={padT} x2={x} y2={H - padB} stroke="#1e293b" strokeWidth="1" />
                  <text x={x} y={H - 18} textAnchor="middle" fill="#64748b" fontSize="10" fontFamily="monospace">
                    {Math.round(xv * 100)}% variable
                  </text>
                </g>
              );
            })}

            {/* Axis Labels */}
            <text x={W / 2} y={H - 4} textAnchor="middle" fill="#94a3b8" fontSize="10">
              Distinct Monthly Pay Amounts ÷ Total Payslips (Normal Hourly Peers ≈ 100%)
            </text>

            {/* Points */}
            {pts.map((p) => {
              const cx = xScale(p.variability_ratio);
              const cy = yScale(p.z_score);
              const isHot = p.is_flat_outlier || p.z_score >= 3.0;
              return (
                <g
                  key={p.employee_no}
                  onMouseEnter={() => setHoveredDot(`${p.name} (${p.title}): $${p.med_gross.toLocaleString()}/mo, +${p.z_score}σ, ${Math.round(p.variability_ratio * 100)}% var`)}
                  onMouseLeave={() => setHoveredDot(null)}
                  onClick={() => onInspectEntry(p.sample_entry)}
                  className="cursor-pointer"
                >
                  <circle
                    cx={cx}
                    cy={cy}
                    r={isHot ? 7 : 4}
                    fill={isHot ? '#f43f5e' : '#38bdf8'}
                    fillOpacity={isHot ? 0.95 : 0.45}
                    stroke={isHot ? '#ffe4e6' : '#0ea5e9'}
                    strokeWidth={isHot ? 1.8 : 0.8}
                  />
                  {isHot && (
                    <text x={cx + 10} y={cy + 3} fill="#fecdd3" fontSize="10" fontWeight="700">
                      {p.name} (+{p.z_score}σ)
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
          <div className="flex items-center justify-between text-[11px] text-slate-400">
            <span>{hoveredDot || 'Hover or click any crimson outlier dot to open its latest payslip in Workbench.'}</span>
            <span className="font-mono">{pts.length} variable-role staff plotted</span>
          </div>
        </div>
      );
    }

    if (activeScheme === 'three_way') {
      const items = data.charts.three_way_match;
      const maxLag = Math.max(30, ...items.map((i) => i.avg_days_to_pay));
      return (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Goods Suppliers (&lt;$25k Manually Approved): <strong className="text-slate-200">Avg Days to Pay</strong> (shorter = higher rush-pay risk)
            </span>
            <span className="font-mono text-[11px] text-rose-300">Red threshold: ≤ 5 days vs 30d standard</span>
          </div>
          <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950 p-3">
            {items.slice(0, 10).map((it) => {
              const isRush = it.avg_days_to_pay <= 5;
              const pct = Math.max(4, (it.avg_days_to_pay / maxLag) * 100);
              return (
                <button
                  key={it.supplier}
                  onClick={() => onInspectEntry(it.sample_entry)}
                  className="flex w-full items-center gap-3 rounded-lg px-2 py-1 text-left text-xs transition hover:bg-slate-900"
                >
                  <span className={`w-48 truncate font-medium ${isRush ? 'text-rose-200 font-semibold' : 'text-slate-300'}`}>
                    {it.supplier}
                  </span>
                  <div className="relative h-5 flex-1 rounded bg-slate-900">
                    <div
                      style={{ width: `${pct}%` }}
                      className={`h-5 rounded transition-all ${
                        isRush ? 'bg-gradient-to-r from-rose-600 to-rose-400' : 'bg-slate-700'
                      }`}
                    />
                    <span className="absolute top-0.5 left-2 font-mono text-[10px] font-bold text-white">
                      {it.avg_days_to_pay}d avg · {it.manual_count}x manual appr ({fmtMoney(it.total_amount)})
                    </span>
                  </div>
                  <span className="font-mono text-[10px] text-cyan-300">{it.sample_entry} →</span>
                </button>
              );
            })}
          </div>
        </div>
      );
    }

    if (activeScheme === 'expense') {
      const items = data.charts.expense_cliff;
      const maxVal = Math.max(1, ...items.map((i) => Math.max(i.under_500_nonround, i.over_500)));
      return (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Live Structuring Cliff: <strong className="text-rose-300">Non-Round $450–$499.99</strong> vs{' '}
              <strong className="text-cyan-300">$500–$599.99</strong> (2nd Approval Wall)
            </span>
            <span className="font-mono text-[11px] text-slate-400">Click any bar to inspect receipt vs claim</span>
          </div>
          <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950 p-3.5">
            {items.map((it) => {
              const isTop = it.under_500_nonround >= 14;
              return (
                <button
                  key={it.person_id || it.name}
                  onClick={() => it.sample_entry && onInspectEntry(it.sample_entry)}
                  className="grid w-full grid-cols-12 items-center gap-2 rounded-lg px-2 py-1 text-left text-xs transition hover:bg-slate-900"
                >
                  <div className={`col-span-4 truncate ${isTop ? 'font-bold text-rose-200' : 'text-slate-300'}`}>
                    {it.name}
                  </div>
                  <div className="col-span-6 space-y-1">
                    <div className="flex items-center gap-2">
                      <div
                        style={{ width: `${Math.max(4, (it.under_500_nonround / maxVal) * 100)}%` }}
                        className={`h-3 rounded ${isTop ? 'bg-rose-500' : 'bg-amber-500/80'}`}
                      />
                      <span className="font-mono text-[10px] text-rose-200">{it.under_500_nonround} just under $500</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <div
                        style={{ width: `${Math.max(2, (it.over_500 / maxVal) * 100)}%` }}
                        className="h-2.5 rounded bg-cyan-500/70"
                      />
                      <span className="font-mono text-[10px] text-cyan-300">{it.over_500} in $500–$599</span>
                    </div>
                  </div>
                  <div className="col-span-2 text-right font-mono text-[10px] text-cyan-300">
                    {it.sample_entry} →
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      );
    }

    if (activeScheme === 'delegation') {
      const items = data.charts.self_approvals;
      const maxTot = Math.max(1, ...items.map((i) => i.delegated_count + i.unauthorized_count));
      return (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Self-Approvals Split by <strong className="text-emerald-300">Active Delegation</strong> vs{' '}
              <strong className="text-rose-300">Outside Delegation (Override)</strong>
            </span>
          </div>
          <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950 p-4">
            {items.map((it) => {
              const delPct = (it.delegated_count / maxTot) * 100;
              const unPct = (it.unauthorized_count / maxTot) * 100;
              return (
                <div key={it.person_id} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className={it.unauthorized_count > 0 ? 'font-bold text-rose-200' : 'text-slate-300'}>
                      {it.name} <span className="font-mono text-[10px] text-slate-500">({it.person_id})</span>
                    </span>
                    <div className="flex items-center gap-2 font-mono text-[11px]">
                      <span className="text-emerald-300">{it.delegated_count} delegated</span>
                      <span className={it.unauthorized_count > 0 ? 'font-bold text-rose-300' : 'text-slate-500'}>
                        {it.unauthorized_count} unauthorized ({it.unauthorized_wires} wires)
                      </span>
                      {it.sample_unauthorized && (
                        <button
                          onClick={() => onInspectEntry(it.sample_unauthorized!)}
                          className="rounded bg-rose-500/20 px-2 py-0.5 text-[10px] text-rose-200 ring-1 ring-rose-500/40 hover:bg-rose-500/30"
                        >
                          Inspect {it.sample_unauthorized} →
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="flex h-4 w-full overflow-hidden rounded bg-slate-900">
                    {delPct > 0 && (
                      <div style={{ width: `${delPct}%` }} className="bg-emerald-500/60" title="Covered by written delegation" />
                    )}
                    {unPct > 0 && (
                      <div style={{ width: `${Math.max(4, unPct)}%` }} className="bg-rose-500" title="NO active delegation!" />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      );
    }

    // duplicates
    const dups = data.charts.tweaked_duplicates;
    const maxMat = Math.max(1, ...dups.map((d) => d.materiality));
    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs text-slate-400">
          <span>
            Unvoided Tweaked-Suffix Duplicate AP Invoices (<code className="text-cyan-300">R / -1 / -A / /2</code>) Disbursed
          </span>
          <span className="font-mono text-[11px] text-rose-300">Red = Verified Bank Diversion Smoking Gun</span>
        </div>
        <div className="space-y-1.5 rounded-xl border border-slate-800 bg-slate-950 p-3">
          {dups.map((d) => (
            <button
              key={d.supplier}
              onClick={() => d.sample_entry && onInspectEntry(d.sample_entry)}
              className="flex w-full items-center gap-3 rounded-lg px-2 py-1.5 text-left text-xs transition hover:bg-slate-900"
            >
              <span className={`w-48 truncate ${d.has_smoking_gun ? 'font-bold text-rose-200' : 'text-slate-300'}`}>
                {d.supplier}
              </span>
              <div className="relative h-5 flex-1 rounded bg-slate-900">
                <div
                  style={{ width: `${Math.max(6, (d.materiality / maxMat) * 100)}%` }}
                  className={`h-5 rounded ${d.has_smoking_gun ? 'bg-rose-500/80' : 'bg-indigo-500/60'}`}
                />
                <span className="absolute top-0.5 left-2 font-mono text-[10px] font-semibold text-white">
                  {fmtMoney(d.materiality)} · Score {d.score} {d.has_smoking_gun ? '★ SMOKING GUN' : ''}
                </span>
              </div>
              <span className="font-mono text-[10px] text-cyan-300">{d.sample_entry} →</span>
            </button>
          ))}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="rounded-xl border border-cyan-500/30 bg-gradient-to-r from-cyan-950/30 via-slate-900 to-indigo-950/30 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold tracking-wider text-cyan-300 uppercase">
              <Eye className="h-4 w-4" /> Glass-Box Explainability Engine
            </div>
            <h2 className="mt-1 text-lg font-bold text-white">
              Inside ForensicPulse: From Raw General Ledger to Proven Fraud (Zero Black Box)
            </h2>
            <p className="mt-1 text-xs text-slate-300">
              Every lead and smoking gun is generated by deterministic DuckDB SQL invariants and explicit cross-document field joins — never opaque ML scores. Explore the live funnel and interactive signal charts below.
            </p>
          </div>
          <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/30 px-4 py-2.5 text-right">
            <div className="text-[10px] font-semibold text-emerald-300 uppercase">PBC Efficiency Rate</div>
            <div className="font-mono text-xl font-bold text-emerald-300">
              {(100 - f.pbc_pct_of_entries).toFixed(2)}%
            </div>
            <div className="text-[11px] text-emerald-200/70">of ledger triaged at 0 metered units</div>
          </div>
        </div>
      </div>

      {/* LIVE 4-STAGE FORENSIC FUNNEL */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5">
        <div className="mb-4 flex items-center gap-2 text-xs font-semibold tracking-wider text-slate-400 uppercase">
          <Filter className="h-4 w-4 text-cyan-400" /> Live 4-Stage Forensic Discovery Funnel ({dataset.toUpperCase()})
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
          {[
            {
              step: 'STAGE 0–1 · FREE (0u)',
              title: 'Ledger + Records Ingestion',
              metric: f.ledger_lines.toLocaleString(),
              sub: `${f.ledger_entries.toLocaleString()} entries + Access Rights, DOA, Delegations, Disclosures`,
              icon: Database,
              accent: 'border-cyan-500/40 bg-cyan-950/20 text-cyan-300',
            },
            {
              step: 'STAGE 2 · FREE (0u)',
              title: `${f.detectors_run} DuckDB SQL Detectors`,
              metric: `${f.leads_flagged} leads`,
              sub: `${f.critical_leads} critical anomalies ranked by structural invariant breaks`,
              icon: Cpu,
              accent: 'border-indigo-500/40 bg-indigo-950/20 text-indigo-300',
            },
            {
              step: `STAGE 3 · SURGICAL (${f.pbc_tx_fetched}u)`,
              title: '1-Unit PBC Pulls + Trap Gate',
              metric: `${f.pbc_pct_of_entries}%`,
              sub: `Only ${f.pbc_tx_fetched} of ${f.ledger_entries.toLocaleString()} entries fetched; look-alikes filtered out`,
              icon: Zap,
              accent: 'border-amber-500/40 bg-amber-950/20 text-amber-300',
            },
            {
              step: 'STAGE 4 · PROVEN GAIN',
              title: 'Automated Smoking Guns',
              metric: `${f.smoking_guns} proofs`,
              sub: `${f.confirmed_cases} confirmed culprits backed by field-to-field source links`,
              icon: Flame,
              accent: 'border-rose-500/40 bg-rose-950/25 text-rose-300',
            },
          ].map((s, idx) => {
            const Icon = s.icon;
            return (
              <div key={idx} className={`relative rounded-xl border p-4 ${s.accent}`}>
                <div className="flex items-center justify-between text-[10px] font-bold tracking-wider uppercase opacity-90">
                  <span>{s.step}</span>
                  <Icon className="h-4 w-4" />
                </div>
                <div className="mt-2 font-mono text-2xl font-bold text-white">{s.metric}</div>
                <div className="mt-1 text-xs font-semibold text-slate-100">{s.title}</div>
                <div className="mt-1 text-[11px] leading-snug text-slate-300/90">{s.sub}</div>
                {idx < 3 && (
                  <ArrowRight className="pointer-events-none absolute top-1/2 -right-3 hidden h-5 w-5 -translate-y-1/2 text-slate-500 md:block" />
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* INTERACTIVE SCHEME X-RAY (LIVE DATA CHARTS + LOGIC + LOOK-ALIKE FILTER) */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold tracking-wider text-slate-400 uppercase">
            <Layers className="h-4 w-4 text-cyan-400" /> Interactive Scheme X-Ray (Live Signal Separation Charts)
          </div>
          <div className="flex flex-wrap gap-1.5">
            {SCHEMES.map((s) => (
              <button
                key={s.key}
                onClick={() => setActiveScheme(s.key)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  activeScheme === s.key
                    ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/50'
                    : 'bg-slate-800/80 text-slate-400 hover:text-slate-200'
                }`}
              >
                {s.short}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          {/* Live Interactive Visualization */}
          <div className="xl:col-span-7">{renderSchemeChart()}</div>

          {/* Transparent Algorithm Anatomy */}
          <div className="space-y-3 xl:col-span-5">
            <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-3.5">
              <div className="text-sm font-bold text-white">{schemeMeta.title}</div>
              <div className="mt-2 space-y-2.5 text-xs">
                <div>
                  <span className="font-mono text-[10px] font-bold text-cyan-300 uppercase">1. ERP Access Right Vector</span>
                  <div className="mt-0.5 font-mono text-[11px] text-slate-200">{schemeMeta.erpRight}</div>
                </div>
                <div>
                  <span className="font-mono text-[10px] font-bold text-indigo-300 uppercase">2. Zero-Cost DuckDB SQL Invariant</span>
                  <div className="mt-0.5 leading-relaxed text-slate-300">{schemeMeta.sqlInvariant}</div>
                </div>
                <div>
                  <span className="font-mono text-[10px] font-bold text-rose-300 uppercase">3. 1-Unit PBC Smoking-Gun Join</span>
                  <div className="mt-0.5 leading-relaxed text-rose-200/90">{schemeMeta.pbcProof}</div>
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-amber-500/35 bg-amber-950/20 p-3.5 text-xs">
              <div className="flex items-center gap-1.5 font-bold text-amber-200">
                <AlertTriangle className="h-4 w-4 text-amber-400" /> {schemeMeta.trapTitle}
              </div>
              <p className="mt-1 leading-relaxed text-slate-300">{schemeMeta.trapDetail}</p>
            </div>
          </div>
        </div>
      </div>

      {/* CROSS-DOCUMENT SMOKING-GUN PROOF CHAINS */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs font-semibold tracking-wider text-slate-400 uppercase">
            <GitBranch className="h-4 w-4 text-rose-400" /> Live Cross-Document Proof Chains ({data.smoking_guns.length} Detected)
          </div>
          <span className="text-[11px] text-slate-400">Click any chain to verify the raw PBC document in Workbench</span>
        </div>

        <div className="space-y-2.5">
          {data.smoking_guns.map((sg, idx) => {
            const tx = sg.transaction_ids?.[0];
            return (
              <div
                key={idx}
                className="flex flex-col gap-2 rounded-xl border border-rose-500/25 bg-slate-950/80 p-3.5 md:flex-row md:items-center md:justify-between"
              >
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="rounded-md bg-violet-500/20 px-2 py-1 font-mono text-[11px] font-semibold text-violet-200 ring-1 ring-violet-500/30">
                    {tx || 'Ledger Entry'}
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-500" />
                  <span className="rounded-md bg-slate-800 px-2 py-1 font-mono text-[11px] text-slate-200">
                    {sg.filename || sg.code}
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-slate-500" />
                  <span className="inline-flex items-center gap-1 rounded-md bg-rose-500/20 px-2.5 py-1 font-semibold text-rose-200 ring-1 ring-rose-500/40">
                    <Flame className="h-3.5 w-3.5 text-rose-400" /> {sg.label}
                  </span>
                </div>
                {tx && (
                  <button
                    onClick={() => onInspectEntry(tx)}
                    className="shrink-0 inline-flex items-center gap-1 rounded-lg bg-cyan-500/15 px-3 py-1.5 font-mono text-[11px] font-semibold text-cyan-200 ring-1 ring-cyan-500/30 transition hover:bg-cyan-500/30"
                  >
                    <ShieldCheck className="h-3.5 w-3.5" /> Verify Source →
                  </button>
                )}
              </div>
            );
          })}
          {data.smoking_guns.length === 0 && (
            <div className="rounded-lg border border-dashed border-slate-800 p-6 text-center text-xs text-slate-500">
              Fetch 1-unit PBC bundles on top leads to populate live cross-document proof chains.
            </div>
          )}
        </div>
      </div>

      {/* Detector Coverage Bar */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-5">
        <div className="mb-3 flex items-center gap-2 text-xs font-semibold tracking-wider text-slate-400 uppercase">
          <CheckCircle2 className="h-4 w-4 text-emerald-400" /> Zero-Cost Detector Lead Distribution
        </div>
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4 lg:grid-cols-6">
          {data.detector_breakdown.map((d) => (
            <div key={d.category} className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
              <div className="font-mono text-lg font-bold text-cyan-300">{d.count}</div>
              <div className="truncate text-[11px] text-slate-400">{d.category.replace(/_/g, ' ')}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
