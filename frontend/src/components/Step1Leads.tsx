import React, { useMemo, useState } from 'react';
import {
  ArrowRight,
  ChevronDown,
  ChevronRight,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
} from 'lucide-react';
import { CATEGORY_LABELS, expandShorthand, extractEntityName } from '../leadFormatter';
import type {
  AccusationProposal,
  AutonomySettings,
  DatasetName,
  Lead,
  NextRecommendedPull,
  OverviewData,
} from '../types';
import { AutopilotCard } from './AutopilotCard';
import { EvidenceChainThread } from './EvidenceChainThread';
import { InfoTooltip } from './InfoTooltip';
import { ProofSlotsCompact } from './ProofSlotsBar';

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
  autonomySettings: AutonomySettings;
  onOpenSettings: () => void;
  onSelectLead: (lead: Lead) => void;
  onInspectCachedLead: (lead: Lead) => void;
  onInspectEntry: (entryId: string, leadId?: string | null) => void;
  onClearLead: (leadId: string, note: string) => void;
  onClearLeadSilent: (leadId: string, note: string) => void;
  onRestoreCleared: (leadId: string) => void;
  onRefresh: () => void;
  onDataChanged: () => Promise<void> | void;
  onRecordSessionAccusation?: (accusationId?: string) => void;
  onRecordSessionRequest?: (txIds: string[]) => void;
  onEditProposalInDraft: (proposal: AccusationProposal) => void;
  onOpenDossiers: () => void;
}

type StatusTab = 'review' | 'fraud' | 'cleared' | 'all';

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(n || 0);

const fmtInt = (n: number) => new Intl.NumberFormat('en-US').format(n || 0);

/** Unrounded, so the list order matches the server's "Top pick" order; round only for display. */
function getLeadPriority(lead: Lead): number {
  if (lead.resolution_status === 'confirmed_culprit' || lead.resolution_status === 'filed_standing') return 100;
  if (lead.engine_proof?.status === 'accusable') return 99;
  if (lead.engine_proof?.status === 'vetoed') return 5;
  if (lead.declared_disclosure && lead.declared_disclosure.length > 0) {
    return Math.min(35, Math.max(10, Math.round((lead.score || 40) * 0.35)));
  }
  const raw = lead.voi_score ?? lead.score ?? 50;
  return Math.min(98, Math.max(12, raw));
}

function getEffectiveBucket(lead: Lead, isUserCleared: boolean): 'review' | 'fraud' | 'cleared' {
  if (isUserCleared || lead.resolution_status === 'cleared_by_evidence') return 'cleared';
  if (lead.resolution_status === 'confirmed_culprit' || lead.resolution_status === 'filed_standing') return 'fraud';
  if (lead.proof_complete) return 'fraud';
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
  autonomySettings,
  onOpenSettings,
  onSelectLead,
  onInspectCachedLead,
  onInspectEntry,
  onClearLead,
  onClearLeadSilent,
  onRestoreCleared,
  onRefresh,
  onDataChanged,
  onRecordSessionAccusation,
  onRecordSessionRequest,
  onEditProposalInDraft,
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
        if (statusTab === 'review') {
          const pa = getLeadPriority(a);
          const pb = getLeadPriority(b);
          if (pb !== pa) return pb - pa;
        }
        if (statusTab === 'fraud') {
          const ra = a.resolution_status === 'smoking_gun_ready' ? 1 : 0;
          const rb = b.resolution_status === 'smoking_gun_ready' ? 1 : 0;
          if (rb !== ra) return rb - ra;
        }
        return b.score - a.score || b.materiality - a.materiality;
      });
  }, [leads, clearedLeads, statusTab, selectedCategory, search]);

  const allTargetsConfirmed = dataset === 'practice' && confirmedCount >= targetCulprits;

  // Only these fraud-bucket leads are actually linked to an API-confirmed accusation
  const confirmedLeadCount = useMemo(
    () => leads.filter((l) => l.resolution_status === 'confirmed_culprit' && !clearedLeads[l.lead_id]).length,
    [leads, clearedLeads],
  );

  // Distinct API-confirmed accusations linked in the Fraud Leads bucket
  const confirmedAccusationCount = useMemo(() => {
    const ids = new Set<string>();
    leads.forEach((l) => {
      if (l.resolution_status === 'confirmed_culprit' && l.matched_accusation?.accusation_id) {
        ids.add(l.matched_accusation.accusation_id);
      }
    });
    return ids.size || confirmedCount;
  }, [leads, confirmedCount]);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Compact Goal Header */}
      <div className="space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-semibold tracking-tight text-stone-900">
            {overview?.company_name || 'Investigation Queue'}
          </h1>
          <div className="flex items-center gap-2">
            <InfoTooltip
              align="right"
              position="bottom"
              content="Re-runs local anomaly detectors and lead rankings against already-held documents, and syncs latest accusations and unit usage (0 metered units spent)."
            >
              <button
                onClick={onRefresh}
                disabled={loading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900 disabled:opacity-40"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
              </button>
            </InfoTooltip>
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

      {/* Unified Autonomy / Proposal Control Card (Manual | Assisted | Full Autopilot) */}
      <AutopilotCard
        dataset={dataset}
        settings={autonomySettings}
        clearedLeadIds={Object.keys(clearedLeads)}
        allTargetsConfirmed={allTargetsConfirmed}
        confirmedCount={confirmedCount}
        targetCulprits={targetCulprits}
        leads={leads}
        onOpenSettings={onOpenSettings}
        onDataChanged={onDataChanged}
        onRecordSessionAccusation={onRecordSessionAccusation}
        onRecordSessionRequest={onRecordSessionRequest}
        onClearLeadSilent={onClearLeadSilent}
        onInspectEntry={onInspectEntry}
        onOpenRequestGate={onSelectLead}
        onEditProposalInDraft={onEditProposalInDraft}
        onOpenDossiers={onOpenDossiers}
      />

      {/* Single-Row Minimal Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Clean Status Tabs */}
        <div className="flex rounded-lg border border-stone-200 bg-white p-0.5 text-xs">
          {(
            [
              ['review', 'To Review', counts.review],
              ['fraud', 'Fraud Leads', counts.fraud],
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
      <div className="rounded-xl border border-stone-200 bg-white">
        {statusTab === 'fraud' && confirmedLeadCount > 0 && counts.fraud !== confirmedAccusationCount && (
          <div className="border-b border-stone-100 bg-stone-50/70 px-4 py-2 text-xs text-stone-600 rounded-t-xl">
            Showing <strong className="font-medium text-stone-800">{counts.fraud} fraud leads</strong>:{' '}
            {confirmedLeadCount} linked across{' '}
            <strong className="font-medium text-emerald-800">
              {confirmedAccusationCount} API-confirmed {confirmedAccusationCount === 1 ? 'accusation' : 'accusations'}
            </strong>
            {counts.fraud > confirmedLeadCount && `, ${counts.fraud - confirmedLeadCount} not confirmed`} (a single
            culprit can generate multiple leads, e.g. two ghost employees under one person).
          </div>
        )}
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
          <div key={statusTab} className="divide-y divide-stone-100 animate-fp-tab-in">
            {visibleLeads.map((lead, idx) => {
              const entityName = extractEntityName(lead);
              const catLabel = CATEGORY_LABELS[lead.category] || lead.category.replace(/_/g, ' ');
              const cleanDesc = expandShorthand(lead.description);
              const userClearNote = clearedLeads[lead.lead_id];
              const hasDisclosure = Boolean(lead.declared_disclosure && lead.declared_disclosure.length > 0);
              const isCleared = Boolean(userClearNote) || lead.resolution_status === 'cleared_by_evidence';
              const isConfirmed =
                lead.resolution_status === 'confirmed_culprit' &&
                lead.matched_accusation?.correct === true;
              const isFiledStanding = lead.resolution_status === 'filed_standing';
              const isSmokingGun =
                !isCleared &&
                !isConfirmed &&
                !isFiledStanding &&
                !hasDisclosure &&
                (lead.resolution_status === 'smoking_gun_ready' || lead.smoking_guns.length > 0);
              const docsReady = lead.cached_total_count > 0 || (lead.uncached_rec_cost === 0 && lead.cached_rec_count > 0);
              const expanded = expandedLeadId === lead.lead_id;
              const isTopRecommended =
                nextPull?.lead_id === lead.lead_id && !isCleared && !isConfirmed && !isFiledStanding;

              const isProven = Boolean(lead.proof_complete) && !isCleared && !isConfirmed && !isFiledStanding;
              const proofPerson = lead.engine_proof?.status === 'accusable' ? lead.engine_proof.person : null;
              const proofIsAboutSomeoneElse =
                Boolean(proofPerson?.id?.startsWith('p-')) &&
                proofPerson?.id !== (lead.involved_entities?.person_id || lead.involved_entities?.preparer_id);
              const linkedPersonName =
                lead.matched_accusation?.name || (proofIsAboutSomeoneElse ? proofPerson?.name || proofPerson?.id || '' : '');
              const proofEntry = isProven ? lead.proof_entries_held?.[0] : undefined;
              const showLinkedPerson =
                Boolean(linkedPersonName) &&
                linkedPersonName.toLowerCase() !== entityName.toLowerCase();

              const dotColor = isConfirmed
                ? 'bg-emerald-600'
                : isFiledStanding
                  ? 'bg-stone-700'
                  : isSmokingGun || isProven
                    ? 'bg-rose-600'
                    : isCleared
                      ? 'bg-stone-300'
                      : docsReady
                        ? 'bg-amber-500'
                        : 'bg-stone-400';

              const statusTooltip = isConfirmed
                ? `Confirmed by Audit Clue API (correct: true) — linked to accusation against ${lead.matched_accusation?.name}${lead.matched_accusation?.employee_id ? ` (#${lead.matched_accusation.employee_id})` : ''}. Multiple leads can map to one confirmed person.`
                : isFiledStanding
                  ? `Submitted to the Audit Clue API for ${lead.matched_accusation?.name || 'this case'} (standing, not yet graded). Only accusations returning correct: true are marked Confirmed.`
                  : isProven
                    ? `Proof complete for ${proofPerson?.name || 'this person'}: all five proof boxes ticked on documents already held, no veto. No more units needed — inspect the proof and file. Not yet submitted or confirmed by the API.`
                    : isSmokingGun
                      ? 'Local cross-document checks found strong fraud indicators; not yet submitted or confirmed by the API.'
                      : null;

              return (
                <div
                  key={lead.lead_id}
                  style={{ animationDelay: `${Math.min(idx * 22, 260)}ms` }}
                  className={`fp-row-hover animate-fp-fade-up ${isCleared ? 'fp-cleared-retract' : ''}`}
                >
                  <div className="flex items-center justify-between gap-4 px-4 py-3.5">
                    {/* Left: Expandable summary */}
                    <button
                      type="button"
                      onClick={() => setExpandedLeadId(expanded ? null : lead.lead_id)}
                      className="flex min-w-0 flex-1 items-start gap-3 text-left"
                    >
                      <span
                        className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${dotColor} ${
                          isSmokingGun || isTopRecommended ? 'animate-fp-radar' : ''
                        }`}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="truncate text-sm font-semibold text-stone-900">{entityName}</span>
                          <span className="text-xs text-stone-500">{catLabel}</span>
                          {showLinkedPerson && (
                            <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-600">
                              → {linkedPersonName}
                            </span>
                          )}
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
                          {lead.engine_proof &&
                            (lead.engine_proof.status === 'accusable' || lead.engine_proof.status === 'vetoed') && (
                              <InfoTooltip
                                align="left"
                                content={
                                  lead.engine_proof.status === 'accusable'
                                    ? `5-Slot Proof Engine: all 5/5 proof slots (S1–S5) filled with 0 vetoes (${lead.engine_proof.score_db > 0 ? '+' : ''}${lead.engine_proof.score_db.toFixed(1)} dB).`
                                    : `5-Slot Proof Engine: vetoed by an exculpatory control or explanation (${lead.engine_proof.slots_filled}/5 slots).`
                                }
                              >
                                <span tabIndex={0} className="inline-flex cursor-help">
                                  <ProofSlotsCompact
                                    slots={lead.engine_proof.slots}
                                    vetoes={lead.engine_proof.vetoes}
                                    status={lead.engine_proof.status}
                                  />
                                </span>
                              </InfoTooltip>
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

                    {/* Right: Scammer Chance + Amount + Status + Single Action */}
                    <div className="flex shrink-0 items-center gap-3">
                      {!isConfirmed && !isFiledStanding && !isCleared && !isProven && !isSmokingGun && (
                        <span
                          title="Ranking score: how much one document request here is expected to tell us (highest first, to spend the fewest units). It is not a probability."
                          className={`rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold tabular-nums ${
                            Math.round(getLeadPriority(lead)) >= 85
                              ? 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                              : Math.round(getLeadPriority(lead)) >= 65
                                ? 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                                : 'bg-stone-100 text-stone-600'
                          }`}
                        >
                          priority {Math.round(getLeadPriority(lead))}
                        </span>
                      )}
                      <span className="hidden w-24 text-right font-mono text-xs font-medium text-stone-700 tabular-nums sm:inline">
                        {fmtMoney(lead.materiality)}
                      </span>

                      {statusTooltip ? (
                        <InfoTooltip align="right" content={statusTooltip}>
                          <span
                            tabIndex={0}
                            className={`hidden w-28 cursor-help text-center rounded-full px-2.5 py-0.5 text-xs font-medium md:inline-block ${
                              isConfirmed
                                ? 'bg-emerald-50 text-emerald-800 underline decoration-emerald-400/70 decoration-dotted underline-offset-2'
                                : isFiledStanding
                                  ? 'bg-stone-100 text-stone-800 underline decoration-stone-400/70 decoration-dotted underline-offset-2'
                                  : 'bg-rose-50 text-rose-800'
                            }`}
                          >
                            {isConfirmed ? 'Confirmed' : isFiledStanding ? 'Filed' : isProven ? 'Proven' : 'Evidence ready'}
                          </span>
                        </InfoTooltip>
                      ) : (
                        <span
                          className={`hidden w-28 text-center rounded-full px-2.5 py-0.5 text-xs font-medium md:inline-flex md:items-center md:justify-center md:gap-1 ${
                            isCleared
                              ? 'bg-stone-100 text-stone-600'
                              : docsReady
                                ? 'bg-amber-50 text-amber-800'
                                : 'bg-stone-100 text-stone-600'
                          }`}
                        >
                          {isCleared && (
                            <ShieldCheck className="h-3.5 w-3.5 text-emerald-700 fp-shield-settle" aria-hidden="true" />
                          )}
                          {isCleared ? 'Cleared' : docsReady ? 'Docs ready' : '1 unit'}
                        </span>
                      )}

                      <button
                        type="button"
                        onClick={() =>
                          proofEntry
                            ? onInspectEntry(proofEntry, lead.lead_id)
                            : docsReady
                              ? onInspectCachedLead(lead)
                              : onSelectLead(lead)
                        }
                        className={`inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                          docsReady || proofEntry
                            ? 'border border-stone-300 bg-white text-stone-900 hover:border-stone-900'
                            : 'bg-stone-900 text-white hover:bg-stone-800'
                        }`}
                      >
                        {proofEntry ? 'Inspect proof' : docsReady ? 'Inspect' : 'Request'}
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>

                  {/* Clean Inline Expansion (Replaces Giant Blocking Modal!) */}
                  {expanded && (
                    <div className="border-t border-stone-100 bg-stone-50/60 px-9 py-3.5 text-xs text-stone-600 space-y-2.5 animate-fp-expand">
                      <EvidenceChainThread
                        personLabel={linkedPersonName || entityName}
                        entries={
                          lead.recommended_pbc_ids?.length
                            ? lead.recommended_pbc_ids
                            : lead.all_transaction_ids
                        }
                        documents={
                          lead.smoking_guns.length > 0
                            ? lead.smoking_guns.map((sg) => sg.label)
                            : lead.free_records_refs || []
                        }
                        cleared={isCleared}
                        onClickEntry={(eid) => onInspectEntry(eid, lead.lead_id)}
                      />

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

                      {lead.engine_proof && (
                        <div className="flex flex-wrap items-center gap-2 rounded-md border border-stone-200 bg-white px-3 py-2 text-stone-700">
                          <span className="font-medium text-stone-800">5-Slot Engine:</span>
                          <ProofSlotsCompact
                            slots={lead.engine_proof.slots}
                            vetoes={lead.engine_proof.vetoes}
                            status={lead.engine_proof.status}
                          />
                          <span className="font-mono text-[11px] text-stone-500">
                            {lead.engine_proof.score_db > 0 ? '+' : ''}
                            {lead.engine_proof.score_db.toFixed(1)} dB · {lead.engine_proof.act}
                          </span>
                          {lead.engine_proof.next_empty_slot && lead.engine_proof.status === 'open' && (
                            <span className="text-[11px] text-stone-500">
                              · Next slot: <strong className="font-mono text-stone-700">{lead.engine_proof.next_empty_slot}</strong>
                            </span>
                          )}
                        </div>
                      )}

                      {hasDisclosure && (
                        <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-amber-900">
                          <strong>Disclosure on file:</strong> {lead.declared_disclosure![0].employee_raw} declared{' '}
                          {lead.declared_disclosure![0].supplier_name} on {lead.declared_disclosure![0].filed_on} (
                          {lead.declared_disclosure![0].nature}).
                        </div>
                      )}

                      <div className="fp-cleared-grid" data-open={isCleared ? 'true' : 'false'}>
                        <div>
                          {isCleared && (
                            <div className="flex items-center justify-between gap-2 rounded-md border border-emerald-200/80 bg-emerald-50/60 px-3 py-2 text-emerald-950">
                              <span className="inline-flex items-start gap-2">
                                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700 fp-shield-settle" />
                                <span>
                                  <strong>Why not them:</strong>{' '}
                                  {userClearNote ||
                                    lead.voi_reason ||
                                    'Cleared by exculpatory source evidence — no knowing fraud indicated.'}
                                </span>
                              </span>
                              {userClearNote && (
                                <button
                                  type="button"
                                  onClick={() => onRestoreCleared(lead.lead_id)}
                                  className="inline-flex shrink-0 items-center gap-1 font-medium text-stone-700 hover:text-stone-900"
                                >
                                  <RotateCcw className="h-3 w-3" /> Restore
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      </div>

                      {!isCleared && !isConfirmed && !isFiledStanding && (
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
