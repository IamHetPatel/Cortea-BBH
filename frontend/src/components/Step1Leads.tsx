import React, { useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Boxes,
  CalendarClock,
  CheckCircle2,
  Copy,
  EyeOff,
  FileSearch,
  FileSpreadsheet,
  FileWarning,
  Landmark,
  PackageX,
  Receipt,
  RotateCcw,
  Search,
  ShieldAlert,
  TrendingUp,
  UserX,
  X,
  Zap,
} from 'lucide-react';
import { CATEGORY_LABELS, formatLeadDetails } from '../leadFormatter';
import type { Lead, OverviewData } from '../types';

interface Props {
  overview: OverviewData | null;
  leads: Lead[];
  categories: Record<string, number>;
  clearedLeads: Record<string, string>;
  loading: boolean;
  onSelectLead: (lead: Lead) => void;
  onInspectCachedLead: (lead: Lead) => void;
  onClearLead: (leadId: string, note: string) => void;
  onRestoreCleared: (leadId: string) => void;
  onRefresh: () => void;
  onOpenStats: () => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n || 0);

function CategoryIcon({ category, className = 'h-4 w-4' }: { category: string; className?: string }) {
  switch (category) {
    case 'ghost_payroll':
    case 'payroll_anomaly':
      return <UserX className={className} />;
    case 'fictitious_receipt':
      return <PackageX className={className} />;
    case 'duplicate_payment':
      return <Copy className={className} />;
    case 'doa_violation':
      return <ShieldAlert className={className} />;
    case 'expense_anomaly':
      return <Receipt className={className} />;
    case 'rush_payment':
      return <Zap className={className} />;
    case 'period_end_revenue':
      return <CalendarClock className={className} />;
    case 'unusual_journal':
      return <Landmark className={className} />;
    case 'inventory_shrinkage':
      return <Boxes className={className} />;
    case 'price_drift':
      return <TrendingUp className={className} />;
    case 'expense_capitalization':
      return <FileSpreadsheet className={className} />;
    case 'unknown_vendor':
      return <FileWarning className={className} />;
    default:
      return <FileSearch className={className} />;
  }
}

export const Step1Leads: React.FC<Props> = ({
  overview,
  leads,
  categories,
  clearedLeads,
  loading,
  onSelectLead,
  onInspectCachedLead,
  onClearLead,
  onRestoreCleared,
  onRefresh,
  onOpenStats,
}) => {
  const [search, setSearch] = useState('');
  const [selectedCat, setSelectedCat] = useState('');
  const [showCleared, setShowCleared] = useState(false);
  const [modalLead, setModalLead] = useState<Lead | null>(null);
  const [showClearInput, setShowClearInput] = useState(false);
  const [clearNote, setClearNote] = useState('');

  const clearedCount = Object.keys(clearedLeads).length;
  const openCount = Math.max(0, leads.length - clearedCount);

  const enrichedLeads = useMemo(() => {
    const q = search.trim().toLowerCase();
    return leads
      .map((lead) => ({ lead, formatted: formatLeadDetails(lead) }))
      .filter(({ lead, formatted }) => {
        const isCleared = Boolean(clearedLeads[lead.lead_id]);
        if (showCleared ? !isCleared : isCleared) return false;
        if (selectedCat && lead.category !== selectedCat) return false;
        if (
          q &&
          !(formatted.entityName + ' ' + formatted.categoryLabel + ' ' + formatted.cleanDescription)
            .toLowerCase()
            .includes(q)
        ) {
          return false;
        }
        return true;
      });
  }, [leads, clearedLeads, showCleared, selectedCat, search]);

  const activeModalFormatted = useMemo(
    () => (modalLead ? formatLeadDetails(modalLead) : null),
    [modalLead],
  );

  const reductionPct = overview?.total_lines
    ? (((overview.total_lines - leads.length) / overview.total_lines) * 100).toFixed(2)
    : '99.9';

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* 1. Prominent Processing Funnel Banner: Initial Rows -> Leads Flagged */}
      <div className="rounded-2xl border border-stone-200 bg-white p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-sm font-medium tracking-wide text-stone-500 uppercase">
              Stage 1 of 4 · Ledger Screening Summary
            </p>
            <h1 className="mt-1 text-3xl font-semibold tracking-tight text-stone-900">
              {overview ? (
                <>
                  <span className="font-mono tabular-nums">{openCount}</span> open leads distilled from{' '}
                  <span className="font-mono tabular-nums">{overview.total_lines.toLocaleString()}</span> ledger rows
                </>
              ) : (
                'Review flagged leads'
              )}
            </h1>
            <p className="mt-1 text-base text-stone-600">
              {reductionPct}% of raw journal lines were screened out automatically at zero document request cost. Select any card below to inspect the chain of clues before requesting supporting records.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={onOpenStats}
              className="inline-flex items-center gap-1.5 rounded-lg border border-stone-300 bg-white px-3.5 py-2 text-sm font-medium text-stone-900 transition hover:border-stone-900"
            >
              <BarChart3 className="h-3.5 w-3.5 text-stone-600" />
              Initial CSV Statistics
            </button>
            <button
              onClick={onRefresh}
              disabled={loading}
              className="rounded-lg border border-stone-200 bg-stone-50 px-3.5 py-2 text-sm font-medium text-stone-700 transition hover:border-stone-400 hover:bg-white disabled:opacity-40"
            >
              {loading ? 'Screening ledger...' : 'Re-run screening'}
            </button>
          </div>
        </div>

        {/* Visual 3-Step Screening Strip */}
        {overview && (
          <div className="mt-5 grid grid-cols-1 gap-3 border-t border-stone-100 pt-5 sm:grid-cols-3">
            <button
              type="button"
              onClick={onOpenStats}
              className="group flex items-center justify-between rounded-xl border border-transparent bg-stone-50 px-4 py-3 text-left transition hover:border-stone-300 hover:bg-stone-100/80"
            >
              <div>
                <div className="flex items-center gap-1.5 text-sm text-stone-500">
                  <span>Initial ledger rows processed</span>
                  <span className="font-medium text-stone-700 underline-offset-2 group-hover:underline">
                    View statistics
                  </span>
                </div>
                <div className="mt-0.5 font-mono text-2xl font-semibold text-stone-900 tabular-nums">
                  {overview.total_lines.toLocaleString()}
                </div>
              </div>
              <ArrowRight className="hidden h-4 w-4 text-stone-300 sm:block" />
            </button>

            <div className="flex items-center justify-between rounded-xl bg-stone-50 px-4 py-3">
              <div>
                <div className="text-sm text-stone-500">Distinct journal entries grouped</div>
                <div className="mt-0.5 font-mono text-2xl font-semibold text-stone-900 tabular-nums">
                  {overview.total_entries.toLocaleString()}
                </div>
              </div>
              <ArrowRight className="hidden h-4 w-4 text-stone-300 sm:block" />
            </div>

            <div className="flex items-center justify-between rounded-xl border border-stone-900/10 bg-stone-900 px-4 py-3 text-white">
              <div>
                <div className="text-sm text-stone-300">Actionable leads flagged (zero units)</div>
                <div className="mt-0.5 font-mono text-2xl font-semibold tabular-nums">
                  {leads.length}{' '}
                  <span className="font-sans text-sm font-normal text-stone-300">
                    ({clearedCount} cleared · {overview.accusations_summary.confirmed} confirmed)
                  </span>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* 2. Quiet Search & Category Filter Row */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="pointer-events-none absolute top-2.5 left-3.5 h-4 w-4 text-stone-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by person, supplier, or issue category..."
              className="w-full rounded-xl border border-stone-200 bg-white py-2.5 pr-4 pl-10 text-base text-stone-900 placeholder-stone-400 focus:border-stone-900 focus:outline-none"
            />
          </div>
          <button
            onClick={() => setShowCleared((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-xl border px-3.5 py-2.5 text-sm font-medium transition ${
              showCleared
                ? 'border-stone-900 bg-stone-900 text-white'
                : 'border-stone-200 bg-white text-stone-600 hover:border-stone-400 hover:text-stone-900'
            }`}
          >
            <EyeOff className="h-3.5 w-3.5" />
            Cleared leads ({clearedCount})
          </button>
        </div>

        <div className="flex flex-wrap gap-1.5">
          <button
            onClick={() => setSelectedCat('')}
            className={`rounded-full px-3 py-1 text-sm font-medium transition ${
              selectedCat === ''
                ? 'bg-stone-900 text-white'
                : 'border border-stone-200 bg-white text-stone-600 hover:border-stone-400'
            }`}
          >
            All categories
          </button>
          {Object.entries(categories)
            .sort((a, b) => b[1] - a[1])
            .map(([cat, count]) => (
              <button
                key={cat}
                onClick={() => setSelectedCat(selectedCat === cat ? '' : cat)}
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm font-medium transition ${
                  selectedCat === cat
                    ? 'bg-stone-900 text-white'
                    : 'border border-stone-200 bg-white text-stone-600 hover:border-stone-400'
                }`}
              >
                <CategoryIcon category={cat} className="h-3 w-3 opacity-75" />
                {CATEGORY_LABELS[cat] || cat}
                <span className="opacity-60">{count}</span>
              </button>
            ))}
        </div>
      </div>

      {/* 3. Minimalist Lead Card Grid (Icon + Name + Category — No Text Clutter!) */}
      {enrichedLeads.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-14 text-center text-base text-stone-500">
          {showCleared
            ? 'No leads have been marked as cleared yet.'
            : 'No leads match your current filter.'}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {enrichedLeads.slice(0, 48).map(({ lead, formatted }) => {
            const isCached = lead.uncached_rec_cost === 0 && lead.cached_rec_count > 0;
            const hasEvidenceMatch = lead.smoking_guns.length > 0;
            const hasDisclosure = Boolean(lead.declared_disclosure && lead.declared_disclosure.length > 0);
            const clearNote = clearedLeads[lead.lead_id];

            return (
              <div
                key={lead.lead_id}
                onClick={() => {
                  setShowClearInput(false);
                  setClearNote('');
                  setModalLead(lead);
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    setModalLead(lead);
                  }
                }}
                className="group flex cursor-pointer flex-col justify-between rounded-2xl border border-stone-200 bg-white p-5 transition duration-150 hover:-translate-y-0.5 hover:border-stone-400 hover:shadow-md"
              >
                <div>
                  {/* Icon + Status Dot */}
                  <div className="flex items-start justify-between gap-3">
                    <div
                      className={`flex h-10 w-10 items-center justify-center rounded-xl border transition ${
                        hasEvidenceMatch
                          ? 'border-rose-200 bg-rose-50 text-rose-700'
                          : hasDisclosure
                            ? 'border-amber-200 bg-amber-50 text-amber-800'
                            : 'border-stone-200 bg-stone-50 text-stone-700 group-hover:border-stone-900 group-hover:bg-stone-900 group-hover:text-white'
                      }`}
                    >
                      <CategoryIcon category={lead.category} className="h-5 w-5" />
                    </div>

                    <div className="flex flex-col items-end gap-1">
                      {hasEvidenceMatch && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-sm font-medium text-rose-700">
                          <AlertCircle className="h-3 w-3" /> Evidence match
                        </span>
                      )}
                      {!hasEvidenceMatch && hasDisclosure && (
                        <span className="rounded-full bg-amber-50 px-3 py-1 text-sm font-medium text-amber-800">
                          Disclosed interest
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Clean Entity Name as Title + Category */}
                  <h3 className="mt-4 truncate text-lg font-semibold tracking-tight text-stone-900">
                    {formatted.entityName}
                  </h3>
                  <p className="mt-0.5 text-sm font-medium text-stone-500">{formatted.categoryLabel}</p>
                </div>

                {/* Quiet Minimal Footer */}
                <div className="mt-5 flex items-center justify-between border-t border-stone-100 pt-3">
                  <span className="font-mono text-sm font-medium text-stone-700 tabular-nums">
                    {fmtMoney(lead.materiality)}
                  </span>
                  {showCleared ? (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onRestoreCleared(lead.lead_id);
                      }}
                      className="inline-flex items-center gap-1 text-sm font-medium text-stone-600 hover:text-stone-900"
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> Re-open
                    </button>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-sm font-medium text-stone-400 transition group-hover:text-stone-900">
                      View clues <ArrowRight className="h-3.5 w-3.5" />
                    </span>
                  )}
                </div>

                {clearNote && (
                  <div className="mt-2 truncate text-sm text-emerald-700">
                    Cleared: {clearNote}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* 4. Almost-Fullscreen Lead Detail Popup (Chain of Events Stepper + Categorized Clues) */}
      {modalLead && activeModalFormatted && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-stone-900/45 p-3 backdrop-blur-[2px] sm:p-6"
          onClick={() => setModalLead(null)}
        >
          <div
            className="flex h-[90vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-stone-200 bg-[#FAFAF9] shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Popup Header */}
            <div className="flex items-start justify-between gap-4 border-b border-stone-200 bg-white px-7 py-5">
              <div className="flex items-center gap-4">
                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl border border-stone-200 bg-stone-50 text-stone-900">
                  <CategoryIcon category={modalLead.category} className="h-6 w-6" />
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-stone-100 px-2.5 py-0.5 text-sm font-medium text-stone-700">
                      {activeModalFormatted.categoryLabel}
                    </span>
                    <span className="font-mono text-sm font-semibold text-stone-900 tabular-nums">
                      {fmtMoney(modalLead.materiality)}
                    </span>
                    <span className="text-sm text-stone-500">
                      · {modalLead.all_transaction_ids.length}{' '}
                      {modalLead.all_transaction_ids.length === 1 ? 'related entry' : 'related entries'}
                    </span>
                  </div>
                  <h2 className="mt-1 text-3xl font-semibold tracking-tight text-stone-900">
                    {activeModalFormatted.entityName}
                  </h2>
                </div>
              </div>

              <button
                onClick={() => setModalLead(null)}
                aria-label="Close lead details"
                className="rounded-xl p-2 text-stone-400 transition hover:bg-stone-100 hover:text-stone-900"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {/* Popup Scrollable Body */}
            <div className="flex-1 space-y-6 overflow-y-auto px-7 py-6">
              {/* Section A: Chain of Events Stepper */}
              <section className="rounded-2xl border border-stone-200 bg-white p-6">
                <div className="mb-5">
                  <p className="text-sm font-semibold tracking-wide text-stone-500 uppercase">
                    How This Lead Surfaced
                  </p>
                  <h3 className="mt-0.5 text-lg font-semibold text-stone-900">
                    Chain of Events Leading to This Assumption
                  </h3>
                </div>

                {/* Horizontal Stepper on Desktop, Vertical on Mobile */}
                <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
                  {activeModalFormatted.eventChain.map((stepItem, i) => {
                    const isVerified = stepItem.status === 'verified';
                    const isCaution = stepItem.status === 'caution';
                    const isPending = stepItem.status === 'pending';

                    return (
                      <div key={stepItem.stepNumber} className="relative flex flex-col">
                        {/* Connector Line */}
                        {i < activeModalFormatted.eventChain.length - 1 && (
                          <div className="pointer-events-none absolute top-4 left-9 hidden h-px w-[calc(100%-2rem)] bg-stone-200 md:block" />
                        )}

                        <div className="flex items-center gap-2.5">
                          <div
                            className={`relative z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold ${
                              isVerified
                                ? 'bg-emerald-700 text-white'
                                : isCaution
                                  ? 'bg-amber-100 text-amber-900 ring-1 ring-amber-300'
                                  : isPending
                                    ? 'border border-dashed border-stone-300 bg-white text-stone-500'
                                    : 'bg-stone-900 text-white'
                            }`}
                          >
                            {isVerified ? (
                              <CheckCircle2 className="h-4 w-4" />
                            ) : isCaution ? (
                              <AlertTriangle className="h-4 w-4" />
                            ) : (
                              stepItem.stepNumber
                            )}
                          </div>
                          <span className="text-sm font-medium text-stone-400 uppercase">
                            Step {stepItem.stepNumber}
                          </span>
                        </div>

                        <div className="mt-3 flex-1 rounded-xl border border-stone-200/80 bg-stone-50/70 p-3.5">
                          <div className="text-sm font-semibold text-stone-900">{stepItem.title}</div>
                          <p className="mt-1.5 text-sm leading-relaxed text-stone-600">{stepItem.detail}</p>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>

              {/* Section B: Categorized Clues */}
              <section className="space-y-3">
                <div>
                  <p className="text-sm font-semibold tracking-wide text-stone-500 uppercase">
                    Structured Clues
                  </p>
                  <h3 className="mt-0.5 text-lg font-semibold text-stone-900">
                    All Clues Grouped by Category
                  </h3>
                </div>

                <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                  {activeModalFormatted.clueGroups.map((group) => (
                    <div
                      key={group.category}
                      className="rounded-2xl border border-stone-200 bg-white p-5 space-y-3"
                    >
                      <div className="border-b border-stone-100 pb-2.5 text-sm font-semibold tracking-wide text-stone-900 uppercase">
                        {group.category}
                      </div>
                      <ul className="space-y-2.5">
                        {group.clues.map((clue, idx) => (
                          <li key={idx} className="flex items-start gap-2 text-sm leading-relaxed text-stone-700">
                            <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-stone-400" />
                            <span>{clue}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              </section>

              {/* Section C: Sample Ledger Entry Numbers */}
              {modalLead.all_transaction_ids.length > 0 && (
                <section className="rounded-2xl border border-stone-200 bg-white p-5">
                  <div className="text-sm font-semibold tracking-wide text-stone-500 uppercase">
                    Linked General Ledger Entries
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {modalLead.all_transaction_ids.slice(0, 14).map((entryId) => {
                      const isRec = modalLead.recommended_pbc_ids.includes(entryId);
                      return (
                        <span
                          key={entryId}
                          className={`rounded-lg border px-2.5 py-1 font-mono text-sm ${
                            isRec
                              ? 'border-stone-900 bg-stone-900 text-white'
                              : 'border-stone-200 bg-stone-50 text-stone-700'
                          }`}
                        >
                          {entryId}
                          {isRec && <span className="ml-1.5 font-sans text-xs opacity-80">(recommended)</span>}
                        </span>
                      );
                    })}
                    {modalLead.all_transaction_ids.length > 14 && (
                      <span className="self-center text-sm text-stone-500">
                        and {modalLead.all_transaction_ids.length - 14} additional entries
                      </span>
                    )}
                  </div>
                </section>
              )}
            </div>

            {/* Popup Action Footer */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-stone-200 bg-white px-7 py-4">
              <div>
                {!showClearInput ? (
                  <button
                    onClick={() => setShowClearInput(true)}
                    className="rounded-lg border border-stone-200 px-3.5 py-2 text-sm font-medium text-stone-600 transition hover:border-emerald-400 hover:text-emerald-800"
                  >
                    Mark lead as cleared (innocent)
                  </button>
                ) : (
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      value={clearNote}
                      onChange={(e) => setClearNote(e.target.value)}
                      placeholder="Brief reason why this lead is legitimate..."
                      className="w-64 rounded-lg border border-stone-300 px-3 py-1.5 text-sm focus:border-stone-900 focus:outline-none"
                    />
                    <button
                      onClick={() => {
                        onClearLead(modalLead.lead_id, clearNote.trim() || 'Cleared after clue review');
                        setModalLead(null);
                      }}
                      className="rounded-lg bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800"
                    >
                      Confirm clear
                    </button>
                    <button
                      onClick={() => setShowClearInput(false)}
                      className="text-sm text-stone-500 hover:text-stone-900"
                    >
                      Cancel
                    </button>
                  </div>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2.5">
                {modalLead.uncached_rec_cost === 0 && modalLead.cached_rec_count > 0 && (
                  <button
                    onClick={() => {
                      const target = modalLead;
                      setModalLead(null);
                      onInspectCachedLead(target);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-4 py-2.5 text-base font-medium text-stone-900 transition hover:border-stone-900"
                  >
                    Inspect documents directly
                  </button>
                )}
                <button
                  onClick={() => {
                    const target = modalLead;
                    setModalLead(null);
                    onSelectLead(target);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-stone-900 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-stone-800"
                >
                  Continue to Stage 2: Request Documents <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
