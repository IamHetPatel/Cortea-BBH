import React, { useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { CATEGORY_LABELS, expandShorthand, extractEntityName } from '../leadFormatter';
import type { DatasetName, Lead, NextRecommendedPull, OverviewData } from '../types';

interface Props {
  dataset: DatasetName;
  overview: OverviewData | null;
  leads: Lead[];
  categories: Record<string, number>;
  nextPull: NextRecommendedPull | null;
  clearedLeads: Record<string, string>;
  confirmedCount: number;
  targetCulprits: number;
  loading: boolean;
  onSelectLead: (lead: Lead) => void;
  onInspectCachedLead: (lead: Lead) => void;
  onClearLead: (leadId: string, note: string) => void;
  onRestoreCleared: (leadId: string) => void;
  onRefresh: () => void;
  onOpenStats: () => void;
  onOpenDossiers: () => void;
}

type StatusTab = 'review' | 'fraud' | 'cleared' | 'all';

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n || 0);

const fmtInt = (n: number) => new Intl.NumberFormat('en-US').format(n || 0);

function getEffectiveBucket(lead: Lead, isUserCleared: boolean): 'review' | 'fraud' | 'cleared' {
  if (isUserCleared || lead.resolution_status === 'cleared_by_evidence') return 'cleared';
  if (lead.resolution_status === 'confirmed_culprit') return 'fraud';
  const hasDisclosure = Boolean(lead.declared_disclosure && lead.declared_disclosure.length > 0);
  if (!hasDisclosure && (lead.resolution_status === 'smoking_gun_ready' || lead.smoking_guns.length > 0)) {
    return 'fraud';
  }
  return 'review';
}

export const Step1Leads: React.FC<Props> = ({
  dataset,
  overview,
  leads,
  categories,
  nextPull,
  clearedLeads,
  confirmedCount,
  targetCulprits,
  loading,
  onSelectLead,
  onInspectCachedLead,
  onClearLead,
  onRestoreCleared,
  onRefresh,
  onOpenStats,
  onOpenDossiers,
}) => {
  const [statusTab, setStatusTab] = useState<StatusTab>('review');
  const [selectedCategory, setSelectedCategory] = useState('');
  const [search, setSearch] = useState('');
  const [expandedLeadId, setExpandedLeadId] = useState<string | null>(null);

  const counts = useMemo(() => {
    let review = 0;
    let fraud = 0;
    let cleared = 0;
    leads.forEach((l) => {
      const bucket = getEffectiveBucket(l, Boolean(clearedLeads[l.lead_id]));
      if (bucket === 'review') review += 1;
      else if (bucket === 'fraud') fraud += 1;
      else cleared += 1;
    });
    return { review, fraud, cleared, all: leads.length };
  }, [leads, clearedLeads]);

  // Spotlight: prioritize an unconfirmed, undisclosed smoking-gun lead (0 extra units!), otherwise Goal Complete or VoI next 1-unit request
  const readyToAccuseLead = useMemo(
    () =>
      leads.find(
        (l) =>
          !clearedLeads[l.lead_id] &&
          !(l.declared_disclosure && l.declared_disclosure.length > 0) &&
          l.resolution_status === 'smoking_gun_ready',
      ) ?? null,
    [leads, clearedLeads],
  );

  const recommendedLead = useMemo(() => {
    if (!nextPull) return null;
    const found = leads.find((l) => l.lead_id === nextPull.lead_id);
    if (!found || clearedLeads[found.lead_id]) return null;
    return found;
  }, [leads, nextPull, clearedLeads]);

  const visibleLeads = useMemo(() => {
    const q = search.trim().toLowerCase();
    return leads
      .filter((l) => {
        const isUserCleared = Boolean(clearedLeads[l.lead_id]);
        const bucket = getEffectiveBucket(l, isUserCleared);
        if (statusTab !== 'all' && bucket !== statusTab) return false;
        if (selectedCategory && l.category !== selectedCategory) return false;
        if (q) {
          const hay = `${extractEntityName(l)} ${l.title} ${l.description} ${l.category}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => {
        // Order pending review leads by VoI score (ask for less!) then base score
        if (statusTab === 'review') {
          const va = a.voi_score ?? a.score;
          const vb = b.voi_score ?? b.score;
          if (vb !== va) return vb - va;
        }
        // In Fraud tab, put unconfirmed smoking guns before confirmed cases
        if (statusTab === 'fraud') {
          const ra = a.resolution_status === 'smoking_gun_ready' ? 1 : 0;
          const rb = b.resolution_status === 'smoking_gun_ready' ? 1 : 0;
          if (rb !== ra) return rb - ra;
        }
        return b.score - a.score || b.materiality - a.materiality;
      });
  }, [leads, clearedLeads, statusTab, selectedCategory, search]);

  const allTargetsFound = confirmedCount >= targetCulprits;

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Compact Goal Header */}
      <div className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-semibold tracking-tight text-stone-900">
            {overview?.company_name || 'Investigation Queue'}
          </h1>
          <div className="flex items-center gap-2">
            <button
              onClick={onOpenStats}
              className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900"
            >
              <BarChart3 className="h-3.5 w-3.5" /> Ledger Stats
            </button>
            <button
              onClick={onRefresh}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900 disabled:opacity-40"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
            </button>
          </div>
        </div>
        <p className="text-sm text-stone-500">
          Find the people behind the fraud, prove it from source documents, and spend as few units as possible.
          {overview && (
            <span className="ml-1.5 font-mono text-xs text-stone-400">
              ({fmtInt(overview.total_entries)} entries screened → {leads.length} leads at 0 units)
            </span>
          )}
        </p>
      </div>

      {/* Primary Spotlight Card: "What Should I Do Next?" */}
      {readyToAccuseLead ? (
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-rose-200 bg-rose-50/60 px-5 py-4">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex items-center gap-2 text-xs font-semibold tracking-wide text-rose-700 uppercase">
              <AlertCircle className="h-3.5 w-3.5" />
              Evidence Proves Fraud · 0 Extra Units Needed
            </div>
            <div className="text-base font-semibold text-stone-900">
              {extractEntityName(readyToAccuseLead)}
              <span className="ml-2 text-sm font-normal text-stone-600">
                · {CATEGORY_LABELS[readyToAccuseLead.category] || readyToAccuseLead.category}
              </span>
            </div>
            <p className="text-sm text-stone-700 line-clamp-1">
              {readyToAccuseLead.smoking_guns[0]?.label || expandShorthand(readyToAccuseLead.description)}
            </p>
          </div>
          <button
            onClick={() => onInspectCachedLead(readyToAccuseLead)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-stone-800"
          >
            Inspect &amp; Draft Verdict <ArrowRight className="h-4 w-4" />
          </button>
        </section>
      ) : allTargetsFound ? (
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-emerald-200 bg-emerald-50/60 px-5 py-4">
          <div className="min-w-0 flex-1 space-y-0.5">
            <div className="flex items-center gap-2 text-xs font-semibold tracking-wide text-emerald-800 uppercase">
              <CheckCircle2 className="h-3.5 w-3.5" />
              Goal Complete on {dataset} · {confirmedCount} of {targetCulprits} Culprits Confirmed
            </div>
            <p className="text-sm text-emerald-950/80">
              All {targetCulprits} target cases have been proven and filed. Walk through each dossier from conclusion back to source documents, or inspect any remaining lead below.
            </p>
          </div>
          <button
            onClick={onOpenDossiers}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-emerald-800 px-4 py-2 text-sm font-medium text-white transition hover:bg-emerald-900"
          >
            Review Filed Dossiers <ArrowRight className="h-4 w-4" />
          </button>
        </section>
      ) : recommendedLead && nextPull ? (
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-stone-200 bg-white px-5 py-4 shadow-xs">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2 text-xs font-semibold tracking-wide text-stone-500 uppercase">
              <Sparkles className="h-3.5 w-3.5 text-amber-600" />
              Next Recommended Request · 1 Metered Unit
              <span className="font-mono font-normal text-stone-400">({nextPull.entry_id})</span>
            </div>
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="text-base font-semibold text-stone-900">
                {extractEntityName(recommendedLead)}
              </span>
              <span className="text-xs text-stone-500">
                {CATEGORY_LABELS[recommendedLead.category] || recommendedLead.category}
              </span>
              <span className="font-mono text-xs font-medium text-stone-700 tabular-nums">
                {fmtMoney(recommendedLead.materiality)}
              </span>
            </div>
            <p className="text-sm text-stone-600 line-clamp-1">
              {expandShorthand(recommendedLead.description)}
            </p>
          </div>
          <button
            onClick={() => onSelectLead(recommendedLead)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-stone-800"
          >
            Review &amp; Request (1 unit) <ArrowRight className="h-4 w-4" />
          </button>
        </section>
      ) : null}

      {/* Single-Row Minimal Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Clean Status Tabs */}
        <div className="flex rounded-lg border border-stone-200 bg-white p-0.5 text-xs">
          {(
            [
              ['review', 'To Review', counts.review],
              ['fraud', 'Fraud Found', counts.fraud],
              ['cleared', 'Cleared', counts.cleared],
              ['all', 'All', counts.all],
            ] as [StatusTab, string, number][]
          ).map(([key, label, count]) => (
            <button
              key={key}
              onClick={() => setStatusTab(key)}
              className={`rounded-md px-3 py-1.5 font-medium transition ${
                statusTab === key
                  ? 'bg-stone-900 text-white'
                  : 'text-stone-600 hover:text-stone-900'
              }`}
            >
              {label}
              <span className={`ml-1.5 font-mono ${statusTab === key ? 'text-stone-300' : 'text-stone-400'}`}>
                {count}
              </span>
            </button>
          ))}
        </div>

        {/* Search + Clean Category Dropdown */}
        <div className="flex flex-1 items-center justify-end gap-2 sm:flex-initial">
          <div className="relative w-full sm:w-56">
            <Search className="pointer-events-none absolute top-2 left-2.5 h-3.5 w-3.5 text-stone-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter leads..."
              className="w-full rounded-lg border border-stone-200 bg-white py-1.5 pr-3 pl-8 text-xs text-stone-900 placeholder-stone-400 focus:border-stone-900 focus:outline-none"
            />
          </div>

          <div className="relative">
            <select
              aria-label="Filter by category"
              value={selectedCategory}
              onChange={(e) => setSelectedCategory(e.target.value)}
              className="appearance-none rounded-lg border border-stone-200 bg-white py-1.5 pr-7 pl-2.5 text-xs text-stone-700 focus:border-stone-900 focus:outline-none"
            >
              <option value="">All categories ({leads.length})</option>
              {Object.entries(categories)
                .sort((a, b) => b[1] - a[1])
                .map(([cat, count]) => (
                  <option key={cat} value={cat}>
                    {CATEGORY_LABELS[cat] || cat.replace(/_/g, ' ')} ({count})
                  </option>
                ))}
            </select>
            <ChevronDown className="pointer-events-none absolute top-2 right-2 h-3.5 w-3.5 text-stone-400" />
          </div>
        </div>
      </div>

      {/* Scannable Editorial Lead List */}
      <div className="overflow-hidden rounded-xl border border-stone-200 bg-white">
        {loading && leads.length === 0 ? (
          <div className="py-16 text-center text-sm text-stone-500">Screening general ledger...</div>
        ) : visibleLeads.length === 0 ? (
          <div className="py-16 text-center text-sm text-stone-500">
            No leads in this view.
            {(search || selectedCategory) && (
              <button
                onClick={() => {
                  setSearch('');
                  setSelectedCategory('');
                }}
                className="ml-2 font-medium text-stone-900 underline underline-offset-2"
              >
                Reset filters
              </button>
            )}
          </div>
        ) : (
          <div className="divide-y divide-stone-100">
            {visibleLeads.map((lead) => {
              const entityName = extractEntityName(lead);
              const catLabel = CATEGORY_LABELS[lead.category] || lead.category.replace(/_/g, ' ');
              const cleanDesc = expandShorthand(lead.description);
              const userClearNote = clearedLeads[lead.lead_id];
              const isCleared = Boolean(userClearNote) || lead.resolution_status === 'cleared_by_evidence';
              const isConfirmed = lead.resolution_status === 'confirmed_culprit';
              const isSmokingGun = lead.resolution_status === 'smoking_gun_ready' || lead.smoking_guns.length > 0;
              const docsReady = lead.cached_total_count > 0 || (lead.uncached_rec_cost === 0 && lead.cached_rec_count > 0);
              const hasDisclosure = Boolean(lead.declared_disclosure && lead.declared_disclosure.length > 0);
              const expanded = expandedLeadId === lead.lead_id;
              const isTopRecommended = nextPull?.lead_id === lead.lead_id && !isCleared && !isConfirmed;

              const dotColor = isConfirmed
                ? 'bg-emerald-600'
                : isSmokingGun
                  ? 'bg-rose-600'
                  : isCleared
                    ? 'bg-stone-300'
                    : docsReady
                      ? 'bg-amber-500'
                      : 'bg-stone-400';

              return (
                <div key={lead.lead_id} className="transition hover:bg-stone-50/70">
                  <div className="flex items-center justify-between gap-4 px-4 py-3.5">
                    {/* Left: Expandable summary */}
                    <button
                      type="button"
                      onClick={() => setExpandedLeadId(expanded ? null : lead.lead_id)}
                      className="flex min-w-0 flex-1 items-start gap-3 text-left"
                    >
                      <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${dotColor}`} />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="truncate text-sm font-semibold text-stone-900">{entityName}</span>
                          <span className="text-xs text-stone-500">{catLabel}</span>
                          {isTopRecommended && (
                            <span className="rounded bg-stone-900 px-1.5 py-0.5 text-[11px] font-medium text-white">
                              Top pick
                            </span>
                          )}
                          {hasDisclosure && (
                            <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
                              Disclosed
                            </span>
                          )}
                        </div>
                        <p className="mt-0.5 truncate text-xs text-stone-500">
                          {isSmokingGun && lead.smoking_guns[0]
                            ? lead.smoking_guns[0].label
                            : cleanDesc}
                        </p>
                      </div>
                      <span className="mt-1 hidden text-stone-300 sm:inline">
                        {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                      </span>
                    </button>

                    {/* Right: Amount + Status + Single Action */}
                    <div className="flex shrink-0 items-center gap-3">
                      <span className="hidden w-24 text-right font-mono text-xs font-medium text-stone-700 tabular-nums sm:inline">
                        {fmtMoney(lead.materiality)}
                      </span>

                      <span
                        className={`hidden w-28 text-center rounded-full px-2.5 py-0.5 text-xs font-medium md:inline-block ${
                          isConfirmed
                            ? 'bg-emerald-50 text-emerald-800'
                            : isSmokingGun
                              ? 'bg-rose-50 text-rose-800'
                              : isCleared
                                ? 'bg-stone-100 text-stone-600'
                                : docsReady
                                  ? 'bg-amber-50 text-amber-800'
                                  : 'bg-stone-100 text-stone-600'
                        }`}
                      >
                        {isConfirmed
                          ? 'Confirmed'
                          : isSmokingGun
                            ? 'Fraud found'
                            : isCleared
                              ? 'Cleared'
                              : docsReady
                                ? 'Docs ready'
                                : '1 unit'}
                      </span>

                      <button
                        type="button"
                        onClick={() => (docsReady ? onInspectCachedLead(lead) : onSelectLead(lead))}
                        className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                          docsReady
                            ? 'border border-stone-300 bg-white text-stone-900 hover:border-stone-900'
                            : 'bg-stone-900 text-white hover:bg-stone-800'
                        }`}
                      >
                        {docsReady ? 'Inspect' : 'Request'}
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>

                  {/* Clean Inline Expansion (Replaces Giant Blocking Modal!) */}
                  {expanded && (
                    <div className="border-t border-stone-100 bg-stone-50/60 px-9 py-3.5 text-xs text-stone-600 space-y-2.5">
                      <p className="leading-relaxed text-stone-700">{cleanDesc}</p>

                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-stone-500">
                        <span>
                          Entries: <strong className="font-mono text-stone-700">{lead.all_transaction_ids.length}</strong>
                        </span>
                        {lead.recommended_pbc_ids[0] && (
                          <span>
                            1st pull: <strong className="font-mono text-stone-700">{lead.recommended_pbc_ids[0]}</strong>
                          </span>
                        )}
                        {lead.voi_reason && (
                          <span className="text-stone-500">· {lead.voi_reason}</span>
                        )}
                      </div>

                      {hasDisclosure && (
                        <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-amber-900">
                          <strong>Disclosure on file:</strong> {lead.declared_disclosure![0].employee_raw} declared{' '}
                          {lead.declared_disclosure![0].supplier_name} on {lead.declared_disclosure![0].filed_on} (
                          {lead.declared_disclosure![0].nature}).
                        </div>
                      )}

                      {userClearNote && (
                        <div className="flex items-center justify-between rounded-md border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-emerald-900">
                          <span>
                            <strong>Cleared note:</strong> {userClearNote}
                          </span>
                          <button
                            type="button"
                            onClick={() => onRestoreCleared(lead.lead_id)}
                            className="inline-flex items-center gap-1 font-medium text-stone-700 hover:text-stone-900"
                          >
                            <RotateCcw className="h-3 w-3" /> Restore
                          </button>
                        </div>
                      )}

                      {!isCleared && !isConfirmed && (
                        <div className="flex items-center justify-between pt-1">
                          <button
                            type="button"
                            onClick={() =>
                              onClearLead(
                                lead.lead_id,
                                hasDisclosure
                                  ? 'Cleared: disclosed interest on company register'
                                  : 'Cleared as legitimate without requesting documents',
                              )
                            }
                            className="inline-flex items-center gap-1 text-stone-500 hover:text-emerald-800"
                          >
                            <ShieldCheck className="h-3.5 w-3.5" /> Mark as cleared (0 units)
                          </button>
                          <button
                            type="button"
                            onClick={() => onSelectLead(lead)}
                            className="font-medium text-stone-700 hover:text-stone-900"
                          >
                            Choose entry in Request Gate →
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
