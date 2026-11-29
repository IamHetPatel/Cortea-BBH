import React, { useEffect, useState } from 'react';
import {
  BarChart3,
  Calendar,
  CheckCircle2,
  FileSpreadsheet,
  Scale,
  ShieldAlert,
  Users,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { DatasetName, NearThresholdBand } from '../types';

interface Props {
  dataset: DatasetName;
  open: boolean;
  onClose: () => void;
}

interface StatsPayload {
  dataset: string;
  file_size_bytes: number;
  core: {
    total_lines: number;
    total_entries: number;
    distinct_accounts: number;
    distinct_sources: number;
    distinct_document_numbers: number;
    active_posting_days: number;
    min_date: string;
    max_date: string;
    total_debits: number;
    total_credits: number;
    balance_difference: number;
    is_balanced: boolean;
  };
  people: {
    distinct_unique_people_in_csv: number;
    distinct_human_preparers: number;
    distinct_human_approvers: number;
    distinct_all_preparers_including_system: number;
    staff_directory_total: number;
    system_entries: number;
    manual_entries: number;
    auto_matched_entries: number;
    manually_approved_entries: number;
    self_approved_entries: number;
    top_preparers: { name: string; person_id: string; entry_count: number; total_amount: number }[];
    top_approvers: { name: string; person_id: string; entry_count: number; total_amount: number }[];
  };
  amounts_and_signals: {
    average_lines_per_entry: number;
    maximum_lines_in_entry: number;
    average_entry_amount: number;
    median_entry_amount: number;
    percentile_95_amount: number;
    minimum_entry_amount: number;
    maximum_entry_amount: number;
    weekend_entries: number;
    round_dollar_entries: number;
    /** Legacy practice-era fields; only used when near_threshold_bands is missing. */
    entries_just_under_500?: number;
    entries_just_under_5000?: number;
    entries_just_under_25000?: number;
    /** Bands built from the limits parsed out of this dataset's own policy files. */
    near_threshold_bands?: NearThresholdBand[];
    largest_operating_entry: {
      entry_id: string;
      posting_date: string;
      source: string;
      memo: string;
      amount: number;
    } | null;
    busiest_posting_day: {
      date: string;
      entry_count: number;
      total_amount: number;
    } | null;
  };
  sources: {
    source: string;
    line_count: number;
    entry_count: number;
    total_debit: number;
    human_preparers: number;
  }[];
  day_of_week: { day: string; entry_count: number; total_amount: number }[];
  monthly: { month: string; entry_count: number; total_amount: number }[];
  benford: { digit: number; count: number; observed_percent: number; expected_percent: number }[];
  reference_records: {
    staff_directory: number;
    suppliers: number;
    customers: number;
    disclosures: number;
    delegations: number;
    access_rights: number;
    record_files: number;
  };
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

// Whole dollars without decimals, cents only when the limit has them (e.g. $4,500 or $22,499.50).
const fmtLimit = (n: number) =>
  new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: Number.isInteger(n) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(n || 0);

const BAND_SOURCE_NOTE: Record<string, string> = {
  inferred: 'Limit inferred from the ledger, not read from a policy file.',
  default: 'No limit found in the policy files; a default value is used.',
};

const fmtCompactMoney = (n: number) =>
  new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    notation: 'compact',
    maximumFractionDigits: 1,
  }).format(n || 0);

export const LedgerStatsModal: React.FC<Props> = ({ dataset, open, onClose }) => {
  const [stats, setStats] = useState<StatsPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getStatistics(dataset)
      .then((res) => {
        if (active) setStats(res);
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [dataset, open]);

  if (!open) return null;

  const maxSourceLines = stats ? Math.max(1, ...stats.sources.map((s) => s.line_count)) : 1;
  const maxDowEntries = stats ? Math.max(1, ...stats.day_of_week.map((d) => d.entry_count)) : 1;
  const maxMonthlyEntries = stats ? Math.max(1, ...stats.monthly.map((m) => m.entry_count)) : 1;
  const humanPct = stats
    ? ((stats.people.manual_entries / Math.max(1, stats.core.total_entries)) * 100).toFixed(1)
    : '0';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/45 p-3 backdrop-blur-[2px] sm:p-6 animate-fp-backdrop"
      onClick={onClose}
    >
      <div
        className="flex h-[90vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-stone-200 bg-[#FAFAF9] shadow-2xl animate-fp-modal-pop"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-stone-200 bg-white px-7 py-5">
          <div className="flex items-center gap-3.5">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-stone-200 bg-stone-50 text-stone-900">
              <BarChart3 className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-medium tracking-wide text-stone-500 uppercase">
                Initial General Ledger CSV · Zero-Cost Profile
              </p>
              <h2 className="mt-0.5 text-2xl font-semibold tracking-tight text-stone-900">
                Ledger Statistics and Forensic Baseline
              </h2>
            </div>
          </div>

          <button
            onClick={onClose}
            aria-label="Close statistics"
            className="rounded-xl p-2 text-stone-400 transition hover:bg-stone-100 hover:text-stone-900"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 space-y-6 overflow-y-auto px-7 py-6">
          {loading && (
            <div className="py-20 text-center text-base text-stone-500">
              Calculating live statistics across the initial ledger file...
            </div>
          )}

          {error && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
              {error}
            </div>
          )}

          {!loading && stats && (
            <>
              {/* 1. Headline Metrics Strip */}
              <section className="grid grid-cols-2 gap-3.5 md:grid-cols-4 animate-fp-fade-up">
                <div className="rounded-xl border border-stone-200 bg-white p-4 fp-card-interactive">
                  <div className="flex items-center justify-between text-sm text-stone-500">
                    <span>Initial CSV rows</span>
                    <FileSpreadsheet className="h-4 w-4 text-stone-400" />
                  </div>
                  <div className="mt-1.5 font-mono text-3xl font-semibold text-stone-900 tabular-nums">
                    {stats.core.total_lines.toLocaleString()}
                  </div>
                  <div className="mt-1 text-sm text-stone-500">
                    {stats.core.total_entries.toLocaleString()} journal entries ({stats.amounts_and_signals.average_lines_per_entry} average lines each)
                  </div>
                </div>

                <div className="rounded-xl border border-stone-200 bg-white p-4 fp-card-interactive">
                  <div className="flex items-center justify-between text-sm text-stone-500">
                    <span>Unique people in CSV</span>
                    <Users className="h-4 w-4 text-stone-400" />
                  </div>
                  <div className="mt-1.5 font-mono text-3xl font-semibold text-stone-900 tabular-nums">
                    {stats.people.distinct_unique_people_in_csv}
                  </div>
                  <div className="mt-1 text-sm text-stone-500">
                    Out of {stats.people.staff_directory_total} staff in directory ({stats.people.distinct_human_preparers} preparers, {stats.people.distinct_human_approvers} approvers)
                  </div>
                </div>

                <div className="rounded-xl border border-stone-200 bg-white p-4 fp-card-interactive">
                  <div className="flex items-center justify-between text-sm text-stone-500">
                    <span>Accounting balance check</span>
                    <Scale className="h-4 w-4 text-stone-400" />
                  </div>
                  <div className="mt-1.5 flex items-center gap-1.5 font-mono text-3xl font-semibold text-emerald-700 tabular-nums">
                    <CheckCircle2 className="h-5 w-5" />
                    {stats.core.is_balanced ? 'Balanced' : fmtMoney(stats.core.balance_difference)}
                  </div>
                  <div className="mt-1 text-sm text-stone-500">
                    Total debits {fmtCompactMoney(stats.core.total_debits)} across {stats.core.distinct_accounts} accounts
                  </div>
                </div>

                <div className="rounded-xl border border-stone-200 bg-white p-4 fp-card-interactive">
                  <div className="flex items-center justify-between text-sm text-stone-500">
                    <span>Posting dates</span>
                    <Calendar className="h-4 w-4 text-stone-400" />
                  </div>
                  <div className="mt-1.5 font-mono text-3xl font-semibold text-stone-900 tabular-nums">
                    {stats.core.active_posting_days} days
                  </div>
                  <div className="mt-1 text-sm text-stone-500">
                    Days with postings, {stats.core.min_date} through {stats.core.max_date} ({stats.core.distinct_document_numbers.toLocaleString()} document numbers)
                  </div>
                </div>
              </section>

              {/* 2. People & Automation Breakdown + Forensic Signals */}
              <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {/* People & Control Mix */}
                <div className="rounded-2xl border border-stone-200 bg-white p-5 space-y-4">
                  <div>
                    <h3 className="text-base font-semibold text-stone-900">
                      Human Activity, Automation, and Approval Controls
                    </h3>
                    <p className="mt-0.5 text-sm text-stone-500">
                      Separating automated system postings from human-entered and self-approved entries.
                    </p>
                  </div>

                  <div className="grid grid-cols-2 gap-3 text-sm">
                    <div className="rounded-xl bg-stone-50 p-3">
                      <div className="text-stone-500">Automated system entries</div>
                      <div className="mt-1 font-mono text-lg font-semibold text-stone-900 tabular-nums">
                        {stats.people.system_entries.toLocaleString()}
                      </div>
                      <div className="text-sm text-stone-500">
                        {(100 - Number(humanPct)).toFixed(1)}% of all entries
                      </div>
                    </div>
                    <div className="rounded-xl bg-stone-50 p-3">
                      <div className="text-stone-500">Human-prepared entries</div>
                      <div className="mt-1 font-mono text-lg font-semibold text-stone-900 tabular-nums">
                        {stats.people.manual_entries.toLocaleString()}
                      </div>
                      <div className="text-sm text-stone-500">{humanPct}% of all entries</div>
                    </div>
                    <div className="rounded-xl bg-stone-50 p-3">
                      <div className="text-stone-500">Manually approved entries</div>
                      <div className="mt-1 font-mono text-lg font-semibold text-stone-900 tabular-nums">
                        {stats.people.manually_approved_entries.toLocaleString()}
                      </div>
                      <div className="text-sm text-stone-500">
                        {stats.people.auto_matched_entries.toLocaleString()} auto-matched with blank approver
                      </div>
                    </div>
                    <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3">
                      <div className="text-amber-900">Self-approved entries</div>
                      <div className="mt-1 font-mono text-lg font-semibold text-amber-900 tabular-nums">
                        {stats.people.self_approved_entries.toLocaleString()}
                      </div>
                      <div className="text-sm text-amber-800">
                        Preparer and approver are the same person
                      </div>
                    </div>
                  </div>

                  {/* Top Preparers & Approvers */}
                  <div className="grid grid-cols-1 gap-4 border-t border-stone-100 pt-4 sm:grid-cols-2">
                    <div>
                      <div className="mb-2 text-sm font-semibold text-stone-700">Most Active Human Preparers</div>
                      <div className="space-y-1.5 text-sm">
                        {stats.people.top_preparers.slice(0, 5).map((p) => (
                          <div key={p.person_id || p.name} className="flex items-center justify-between gap-2">
                            <span className="truncate text-stone-700">{p.name}</span>
                            <span className="shrink-0 font-mono text-sm text-stone-500 tabular-nums">
                              {p.entry_count.toLocaleString()} entries
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="mb-2 text-sm font-semibold text-stone-700">Most Active Approvers</div>
                      <div className="space-y-1.5 text-sm">
                        {stats.people.top_approvers.slice(0, 5).map((p) => (
                          <div key={p.person_id || p.name} className="flex items-center justify-between gap-2">
                            <span className="truncate text-stone-700">{p.name}</span>
                            <span className="shrink-0 font-mono text-sm text-stone-500 tabular-nums">
                              {p.entry_count.toLocaleString()} entries
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>

                {/* Forensic Signals & Interesting Facts */}
                <div className="rounded-2xl border border-stone-200 bg-white p-5 space-y-4">
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="text-base font-semibold text-stone-900">
                        Distribution, Thresholds, and Forensic Signals
                      </h3>
                      <p className="mt-0.5 text-sm text-stone-500">
                        Useful baseline numbers that inform anomaly screening.
                      </p>
                    </div>
                    <ShieldAlert className="h-4 w-4 text-stone-400" />
                  </div>

                  <div className="grid grid-cols-2 gap-3 text-sm">
                    <div className="rounded-xl bg-stone-50 p-3">
                      <div className="text-stone-500">Median entry amount</div>
                      <div className="mt-1 font-mono text-lg font-semibold text-stone-900 tabular-nums">
                        {fmtMoney(stats.amounts_and_signals.median_entry_amount)}
                      </div>
                      <div className="text-sm text-stone-500">
                        Average {fmtMoney(stats.amounts_and_signals.average_entry_amount)} · 95th percentile{' '}
                        {fmtMoney(stats.amounts_and_signals.percentile_95_amount)}
                      </div>
                    </div>

                    <div className="rounded-xl bg-stone-50 p-3">
                      <div className="text-stone-500">Weekend postings</div>
                      <div className="mt-1 font-mono text-lg font-semibold text-stone-900 tabular-nums">
                        {stats.amounts_and_signals.weekend_entries.toLocaleString()}
                      </div>
                      <div className="text-sm text-stone-500">
                        Entries dated Saturday or Sunday
                      </div>
                    </div>

                    <div className="rounded-xl bg-stone-50 p-3">
                      <div className="text-stone-500">Exact round-dollar entries</div>
                      <div className="mt-1 font-mono text-lg font-semibold text-stone-900 tabular-nums">
                        {stats.amounts_and_signals.round_dollar_entries.toLocaleString()}
                      </div>
                      <div className="text-sm text-stone-500">
                        Whole-dollar entries of $100 or more
                      </div>
                    </div>

                    <div className="rounded-xl bg-stone-50 p-3">
                      <div className="text-stone-500">Near policy limits</div>
                      {Array.isArray(stats.amounts_and_signals.near_threshold_bands) ? (
                        stats.amounts_and_signals.near_threshold_bands.length > 0 ? (
                          <>
                            <ul
                              className="mt-1 space-y-0.5 text-sm"
                              title="Entries from the lower amount up to, but not including, each policy limit"
                            >
                              {[...stats.amounts_and_signals.near_threshold_bands]
                                .sort((a, b) => a.threshold - b.threshold)
                                .map((band) => (
                                  <li key={band.key} className="flex items-baseline gap-1.5 text-stone-600">
                                    <span className="min-w-12 shrink-0 text-right font-mono font-semibold text-stone-900 tabular-nums">
                                      {band.entries.toLocaleString()}
                                    </span>
                                    <span className="whitespace-nowrap tabular-nums">
                                      {fmtLimit(band.band_low)}–{fmtLimit(band.threshold)}
                                      {band.source !== 'parsed' && (
                                        <span
                                          title={BAND_SOURCE_NOTE[band.source] || 'Limit not read from a policy file.'}
                                          className="cursor-help text-stone-500"
                                        >
                                          *
                                        </span>
                                      )}
                                    </span>
                                  </li>
                                ))}
                            </ul>
                            {stats.amounts_and_signals.near_threshold_bands.some((b) => b.source !== 'parsed') && (
                              <div className="mt-1 text-[11px] text-stone-500">
                                * Limit not read from a policy file (
                                {Array.from(
                                  new Set(
                                    stats.amounts_and_signals.near_threshold_bands
                                      .filter((b) => b.source !== 'parsed')
                                      .map((b) => b.source),
                                  ),
                                ).join(', ')}
                                )
                              </div>
                            )}
                          </>
                        ) : (
                          <div className="mt-1 text-sm text-stone-500">No policy limits found in the records.</div>
                        )
                      ) : (
                        <>
                          <div className="mt-1 font-mono text-sm font-semibold text-stone-900 tabular-nums">
                            {stats.amounts_and_signals.entries_just_under_500 ?? 0} under $500 ·{' '}
                            {stats.amounts_and_signals.entries_just_under_5000 ?? 0} under $5,000
                          </div>
                          <div className="mt-0.5 text-sm text-stone-500">
                            {stats.amounts_and_signals.entries_just_under_25000 ?? 0} between $22,000 and $24,999
                          </div>
                        </>
                      )}
                    </div>
                  </div>

                  {/* Notable Records */}
                  <div className="space-y-2 border-t border-stone-100 pt-3 text-sm">
                    {stats.amounts_and_signals.largest_operating_entry && (
                      <div className="flex items-start justify-between gap-3 rounded-lg bg-stone-50 px-3 py-2">
                        <div className="min-w-0">
                          <span className="font-medium text-stone-900">Largest operating entry: </span>
                          <span className="font-mono text-stone-700">
                            {stats.amounts_and_signals.largest_operating_entry.entry_id}
                          </span>
                          <div className="truncate text-sm text-stone-500">
                            {stats.amounts_and_signals.largest_operating_entry.posting_date} ·{' '}
                            {stats.amounts_and_signals.largest_operating_entry.memo}
                          </div>
                        </div>
                        <span className="shrink-0 font-mono font-semibold text-stone-900 tabular-nums">
                          {fmtMoney(stats.amounts_and_signals.largest_operating_entry.amount)}
                        </span>
                      </div>
                    )}

                    {stats.amounts_and_signals.busiest_posting_day && (
                      <div className="flex items-center justify-between rounded-lg bg-stone-50 px-3 py-2">
                        <span>
                          <strong className="text-stone-900">Busiest posting date:</strong>{' '}
                          <span className="font-mono text-stone-700">
                            {stats.amounts_and_signals.busiest_posting_day.date}
                          </span>
                        </span>
                        <span className="font-mono font-semibold text-stone-900 tabular-nums">
                          {stats.amounts_and_signals.busiest_posting_day.entry_count.toLocaleString()} entries
                        </span>
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2 pt-1 text-sm text-stone-600">
                      <span className="rounded-full bg-stone-100 px-2.5 py-0.5">
                        {stats.reference_records.suppliers} suppliers
                      </span>
                      <span className="rounded-full bg-stone-100 px-2.5 py-0.5">
                        {stats.reference_records.customers} customers
                      </span>
                      <span className="rounded-full bg-stone-100 px-2.5 py-0.5">
                        {stats.reference_records.disclosures} disclosures
                      </span>
                      <span className="rounded-full bg-stone-100 px-2.5 py-0.5">
                        {stats.reference_records.delegations} written delegations
                      </span>
                      <span className="rounded-full bg-stone-100 px-2.5 py-0.5">
                        {stats.reference_records.access_rights} system access rights
                      </span>
                      <span className="rounded-full bg-stone-100 px-2.5 py-0.5">
                        {stats.reference_records.record_files} free company files
                      </span>
                    </div>
                  </div>
                </div>
              </section>

              {/* 3. Source Ledger Breakdown + Benford's Law First-Digit Analysis */}
              <section className="grid grid-cols-1 gap-4 lg:grid-cols-12">
                <div className="rounded-2xl border border-stone-200 bg-white p-5 lg:col-span-7">
                  <h3 className="text-base font-semibold text-stone-900">Rows and Volume by Source Ledger</h3>
                  <p className="mt-0.5 text-sm text-stone-500">
                    Distribution of all {stats.core.total_lines.toLocaleString()} CSV rows across the {stats.core.distinct_sources} accounting sub-ledgers.
                  </p>
                  <div className="mt-4 space-y-2.5">
                    {stats.sources.map((s) => (
                      <div key={s.source} className="space-y-1 text-sm">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium text-stone-800">{s.source}</span>
                          <span className="font-mono text-sm text-stone-500 tabular-nums">
                            {s.line_count.toLocaleString()} rows · {s.entry_count.toLocaleString()} entries ·{' '}
                            {fmtCompactMoney(s.total_debit)}
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-stone-100">
                          <div
                            style={{ width: `${Math.max(2, (s.line_count / maxSourceLines) * 100)}%` }}
                            className="h-2 rounded-full bg-stone-800"
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Benford's Law First-Digit Test */}
                <div className="rounded-2xl border border-stone-200 bg-white p-5 lg:col-span-5">
                  <h3 className="text-base font-semibold text-stone-900">Benford’s Law Leading-Digit Check</h3>
                  <p className="mt-0.5 text-sm text-stone-500">
                    Observed leading digit of positive entry amounts (dark) compared with theoretical Benford expectation (light).
                  </p>
                  <div className="mt-5 flex h-44 items-end gap-2">
                    {stats.benford.map((b, idx) => (
                      <div key={b.digit} className="flex flex-1 flex-col items-center gap-1">
                        <div className="flex h-36 w-full items-end justify-center gap-0.5">
                          <div
                            title={`Digit ${b.digit} observed: ${b.observed_percent}% (${b.count.toLocaleString()} entries)`}
                            style={{
                              height: `${Math.max(4, (b.observed_percent / 36) * 100)}%`,
                              animationDelay: `${idx * 45}ms`,
                            }}
                            className="w-2.5 rounded-t bg-stone-900 animate-fp-bar-y transition-colors hover:bg-stone-700"
                          />
                          <div
                            title={`Digit ${b.digit} expected: ${b.expected_percent}%`}
                            style={{
                              height: `${Math.max(4, (b.expected_percent / 36) * 100)}%`,
                              animationDelay: `${idx * 45 + 60}ms`,
                            }}
                            className="w-2 rounded-t bg-stone-300 animate-fp-bar-y"
                          />
                        </div>
                        <span className="font-mono text-sm font-medium text-stone-700">{b.digit}</span>
                        <span className="font-mono text-xs text-stone-400">{b.observed_percent}%</span>
                      </div>
                    ))}
                  </div>
                </div>
              </section>

              {/* 4. Monthly Entry Volume + Day of Week */}
              <section className="grid grid-cols-1 gap-4 lg:grid-cols-12 animate-fp-fade-up" style={{ animationDelay: '120ms' }}>
                <div className="rounded-2xl border border-stone-200 bg-white p-5 lg:col-span-7">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-base font-semibold text-stone-900">Monthly Entry Activity</h3>
                      <p className="mt-0.5 text-sm text-stone-500">
                        Journal entry count per calendar month across the engagement period.
                      </p>
                    </div>
                    <span className="shrink-0 rounded-full bg-stone-100 px-2.5 py-0.5 font-mono text-[11px] text-stone-600 tabular-nums">
                      Peak: {maxMonthlyEntries.toLocaleString()}
                    </span>
                  </div>

                  {/* Chart with explicit Y-axis (Entries), dashed gridlines, animated bars, and X-axis (Calendar Month) */}
                  <div className="mt-5 flex items-stretch gap-2">
                    <div className="flex items-center">
                      <span className="-rotate-90 whitespace-nowrap font-mono text-[10px] font-medium tracking-wide text-stone-400 uppercase">
                        Entries
                      </span>
                    </div>
                    {/* Y-Axis ticks */}
                    <div className="flex h-40 w-12 shrink-0 flex-col justify-between pb-5 text-right font-mono text-[11px] text-stone-400 tabular-nums">
                      <span>{maxMonthlyEntries.toLocaleString()}</span>
                      <span>{Math.round(maxMonthlyEntries * 0.5).toLocaleString()}</span>
                      <span>0</span>
                    </div>

                    {/* Plot area with Y-axis line, gridlines, bars, and X-axis baseline */}
                    <div className="flex flex-1 flex-col">
                      <div className="relative flex h-36 items-end gap-1.5 border-b border-l border-stone-300 px-2 pt-1">
                        {/* Horizontal dashed gridlines */}
                        <div className="pointer-events-none absolute inset-x-0 top-0 border-t border-dashed border-stone-200/80" />
                        <div className="pointer-events-none absolute inset-x-0 top-1/2 border-t border-dashed border-stone-200/80" />
                        {stats.monthly.map((m, idx) => (
                          <div key={m.month} className="group relative flex h-full flex-1 flex-col items-center justify-end">
                            <span className="pointer-events-none mb-0.5 hidden font-mono text-[10px] text-stone-600 tabular-nums group-hover:block">
                              {m.entry_count.toLocaleString()}
                            </span>
                            <div
                              title={`${m.month}: ${m.entry_count.toLocaleString()} entries (${fmtCompactMoney(m.total_amount)})`}
                              style={{
                                height: `${Math.max(6, (m.entry_count / maxMonthlyEntries) * 100)}%`,
                                animationDelay: `${idx * 45}ms`,
                              }}
                              className="w-full max-w-[28px] rounded-t bg-stone-800 animate-fp-bar-y transition-colors hover:bg-stone-600"
                            />
                          </div>
                        ))}
                      </div>
                      {/* X-Axis month ticks */}
                      <div className="mt-1.5 flex gap-1.5 px-2">
                        {stats.monthly.map((m) => (
                          <span
                            key={m.month}
                            className="flex-1 text-center font-mono text-[11px] text-stone-500 tabular-nums"
                          >
                            {m.month.slice(2)}
                          </span>
                        ))}
                      </div>
                      <div className="mt-1.5 text-center font-mono text-[10px] font-medium tracking-wide text-stone-400 uppercase">
                        Calendar Month (YY-MM)
                      </div>
                    </div>
                  </div>
                </div>

                <div className="rounded-2xl border border-stone-200 bg-white p-5 lg:col-span-5">
                  <h3 className="text-base font-semibold text-stone-900">Entries by Day of Week</h3>
                  <p className="mt-0.5 text-sm text-stone-500">
                    Posting cadence across weekdays (helps detect off-schedule runs and weekend entries).
                  </p>
                  <div className="mt-4 space-y-2.5">
                    {stats.day_of_week.map((d, idx) => (
                      <div key={d.day} className="flex items-center gap-3 text-sm">
                        <span className="w-24 text-stone-700">{d.day}</span>
                        <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-stone-100">
                          <div
                            style={{
                              width: `${Math.max(2, (d.entry_count / maxDowEntries) * 100)}%`,
                              animationDelay: `${idx * 55}ms`,
                            }}
                            className="h-2.5 rounded-full bg-stone-800 animate-fp-bar-x"
                          />
                        </div>
                        <span className="w-20 text-right font-mono text-sm text-stone-600 tabular-nums">
                          {d.entry_count.toLocaleString()}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
