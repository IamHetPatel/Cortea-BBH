import React, { useCallback, useEffect, useState } from 'react';
import { BookOpen, CloudDownload, Database } from 'lucide-react';
import { api } from './api';
import { LedgerStatsModal } from './components/LedgerStatsModal';
import { Step1Leads } from './components/Step1Leads';
import { Step2RequestPBC } from './components/Step2RequestPBC';
import { Step3InspectEvidence, type PersonAssessment } from './components/Step3InspectEvidence';
import { Step4Dossier } from './components/Step4Dossier';
import { UtilityDrawers } from './components/UtilityDrawers';
import type { DatasetName, Lead, OverviewData, StaffMember, SystemStatus } from './types';

type StepNum = 1 | 2 | 3 | 4;

const STEPS: { num: StepNum; label: string; hint: string }[] = [
  { num: 1, label: 'Leads', hint: '0 units' },
  { num: 2, label: 'Request Documents', hint: '1 unit gate' },
  { num: 3, label: 'Inspect Evidence', hint: 'Verify' },
  { num: 4, label: 'Dossier', hint: 'Verdict' },
];

export const App: React.FC = () => {
  const [dataset, setDataset] = useState<DatasetName>('practice');
  const [step, setStep] = useState<StepNum>(1);
  const [drawer, setDrawer] = useState<'ledger' | 'records' | null>(null);
  const [statsOpen, setStatsOpen] = useState(false);

  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [categories, setCategories] = useState<Record<string, number>>({});
  const [staffList, setStaffList] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Active Investigation Case State (carried smoothly across steps 1 -> 2 -> 3 -> 4)
  const [activeLead, setActiveLead] = useState<Lead | null>(null);
  const [directEntryId, setDirectEntryId] = useState<string | null>(null);
  const [inspectEntryId, setInspectEntryId] = useState<string>('GJ-2025-0010262');
  const [citedTxIds, setCitedTxIds] = useState<string[]>([]);
  const [pinnedDocIds, setPinnedDocIds] = useState<string[]>([]);
  const [assessments, setAssessments] = useState<Record<string, PersonAssessment>>({});
  const [dossierInitialMode, setDossierInitialMode] = useState<'dossier' | 'draft'>('dossier');

  // Persisted cleared-innocent leads per dataset
  const storageKey = `forensicpulse_cleared_${dataset}`;
  const [clearedLeads, setClearedLeads] = useState<Record<string, string>>({});

  useEffect(() => {
    try {
      const saved = localStorage.getItem(storageKey);
      setClearedLeads(saved ? JSON.parse(saved) : {});
    } catch {
      setClearedLeads({});
    }
  }, [storageKey]);

  const persistCleared = (next: Record<string, string>) => {
    setClearedLeads(next);
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
    } catch {
      // ignore storage errors
    }
  };

  const loadDataset = useCallback(async (ds: DatasetName, refreshLeads = false) => {
    setLoading(true);
    setError(null);
    try {
      const st = await api.getStatus();
      setStatus(st);
      if (!st.datasets[ds]?.ready) {
        setOverview(null);
        setLeads([]);
        setCategories({});
        setStaffList([]);
        return;
      }
      const [ov, ld, stf] = await Promise.all([
        api.getOverview(ds),
        api.getLeads(ds, { refresh: refreshLeads }),
        api.getStaff(ds),
      ]);
      setOverview(ov);
      setLeads(ld.leads);
      setCategories(ld.categories);
      setStaffList(stf.staff);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDataset(dataset);
  }, [dataset, loadDataset]);

  const handleSync = async () => {
    setSyncing(true);
    setError(null);
    try {
      await api.syncDataset(dataset, false);
      await loadDataset(dataset, true);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSyncing(false);
    }
  };

  const resetCaseDraft = () => {
    setCitedTxIds([]);
    setPinnedDocIds([]);
    setAssessments({});
  };

  const handleSelectLead = (lead: Lead) => {
    setActiveLead(lead);
    setDirectEntryId(null);
    resetCaseDraft();
    setStep(2);
  };

  const handleInvestigateDirectEntry = (entryId: string) => {
    setActiveLead(null);
    setDirectEntryId(entryId);
    setInspectEntryId(entryId);
    resetCaseDraft();
    setStep(2);
  };

  const handleClearLead = (leadId: string, note: string) => {
    persistCleared({ ...clearedLeads, [leadId]: note });
    setActiveLead(null);
    setStep(1);
  };

  const handleRestoreCleared = (leadId: string) => {
    const next = { ...clearedLeads };
    delete next[leadId];
    persistCleared(next);
  };

  const dsStatus = status?.datasets[dataset];
  const meteredUnits = dsStatus?.usage?.metered_units ?? overview?.usage?.metered_units ?? 0;
  const confirmedCount = dsStatus?.accusations?.confirmed ?? overview?.accusations_summary?.confirmed ?? 0;

  return (
    <div className="min-h-screen bg-[#FAFAF9] text-stone-900">
      {/* Minimalist Top Bar */}
      <header className="sticky top-0 z-40 border-b border-stone-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-[1380px] items-center justify-between gap-4 px-5">
          {/* Brand + Engagement */}
          <div className="flex items-center gap-3">
            <button
              onClick={() => setStep(1)}
              className="text-base font-semibold tracking-tight text-stone-900"
            >
              ForensicPulse
            </button>
            <span className="hidden text-stone-300 sm:inline">/</span>
            <span className="hidden text-sm text-stone-500 sm:inline">
              {overview ? overview.company_name : 'Audit Clue Workspace'}
            </span>
          </div>

          {/* Clean 4-Step Progress Stepper */}
          <nav className="hidden items-center gap-1 md:flex" aria-label="Investigation steps">
            {STEPS.map((s) => {
              const active = step === s.num;
              const completed = step > s.num;
              return (
                <button
                  key={s.num}
                  onClick={() => {
                    if (s.num === 4) setDossierInitialMode('dossier');
                    setStep(s.num);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm transition ${
                    active
                      ? 'bg-stone-900 font-medium text-white'
                      : completed
                        ? 'text-stone-800 hover:bg-stone-100'
                        : 'text-stone-500 hover:bg-stone-100 hover:text-stone-800'
                  }`}
                >
                  <span
                    className={`font-mono text-xs ${
                      active ? 'text-stone-300' : 'text-stone-400'
                    }`}
                  >
                    {s.num}
                  </span>
                  <span>{s.label}</span>
                </button>
              );
            })}
          </nav>

          {/* Right: Dataset + Quiet Metered Counter + Utility Drawers */}
          <div className="flex items-center gap-2.5">
            <div className="flex rounded-lg border border-stone-200 bg-stone-50 p-0.5 text-sm">
              {(['practice', 'final'] as DatasetName[]).map((ds) => (
                <button
                  key={ds}
                  onClick={() => {
                    setDataset(ds);
                    setStep(1);
                    setActiveLead(null);
                  }}
                  className={`rounded-md px-2.5 py-0.5 font-medium capitalize transition ${
                    dataset === ds ? 'bg-white text-stone-900 shadow-xs' : 'text-stone-500 hover:text-stone-800'
                  }`}
                >
                  {ds}
                </button>
              ))}
            </div>

            <div
              title="Total metered document request units used"
              className="hidden items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1 font-mono text-sm text-stone-700 tabular-nums sm:flex"
            >
              <span>{meteredUnits} {meteredUnits === 1 ? 'unit' : 'units'}</span>
              <span className="text-stone-300">·</span>
              <span className="text-emerald-700">{confirmedCount} confirmed</span>
            </div>

            <button
              onClick={() => setDrawer('ledger')}
              className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-sm font-medium text-stone-700 transition hover:border-stone-400"
            >
              <Database className="h-3.5 w-3.5 text-stone-500" />
              <span className="hidden lg:inline">Ledger</span>
            </button>
            <button
              onClick={() => setDrawer('records')}
              className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2.5 py-1 text-sm font-medium text-stone-700 transition hover:border-stone-400"
            >
              <BookOpen className="h-3.5 w-3.5 text-stone-500" />
              <span className="hidden lg:inline">Records</span>
            </button>
          </div>
        </div>

        {/* Mobile Stepper */}
        <div className="flex justify-center gap-1 border-t border-stone-100 px-3 py-1.5 md:hidden">
          {STEPS.map((s) => (
            <button
              key={s.num}
              onClick={() => setStep(s.num)}
              className={`rounded-full px-2.5 py-1 text-sm font-medium ${
                step === s.num ? 'bg-stone-900 text-white' : 'text-stone-500'
              }`}
            >
              {s.num}. {s.label}
            </button>
          ))}
        </div>
      </header>

      {/* Main Content */}
      <main className="px-5 py-7">
        {error && (
          <div className="mx-auto mb-5 max-w-5xl rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {!dsStatus?.ready && !loading ? (
          <div className="mx-auto mt-12 max-w-lg rounded-xl border border-stone-200 bg-white p-8 text-center">
            <CloudDownload className="mx-auto h-8 w-8 text-stone-400" />
            <h2 className="mt-3 text-lg font-semibold text-stone-900">
              Sync <span className="uppercase">{dataset}</span> Engagement Files
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-stone-600">
              Download the free general ledger and company records zip, build the local DuckDB index, and prepare zero-cost triage leads.
            </p>
            <button
              onClick={handleSync}
              disabled={syncing}
              className="mt-5 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white hover:bg-stone-800 disabled:opacity-40"
            >
              {syncing ? 'Downloading & Indexing...' : `Download ${dataset.toUpperCase()} Files (Free)`}
            </button>
          </div>
        ) : (
          <>
            {step === 1 && (
              <Step1Leads
                overview={overview}
                leads={leads}
                categories={categories}
                clearedLeads={clearedLeads}
                loading={loading}
                onSelectLead={handleSelectLead}
                onInspectCachedLead={(lead) => {
                  const primary = lead.recommended_pbc_ids[0] || lead.all_transaction_ids[0];
                  setActiveLead(lead);
                  setDirectEntryId(null);
                  resetCaseDraft();
                  if (primary) {
                    setInspectEntryId(primary);
                    setCitedTxIds([primary]);
                    setStep(3);
                  } else {
                    setStep(2);
                  }
                }}
                onClearLead={handleClearLead}
                onRestoreCleared={handleRestoreCleared}
                onRefresh={() => loadDataset(dataset, true)}
                onOpenStats={() => setStatsOpen(true)}
              />
            )}

            {step === 2 && (
              <Step2RequestPBC
                dataset={dataset}
                lead={activeLead}
                directEntryId={directEntryId}
                onBack={() => setStep(1)}
                onClearLead={handleClearLead}
                onProceedToInspect={(primaryId, selectedIds) => {
                  setInspectEntryId(primaryId);
                  setCitedTxIds((prev) => Array.from(new Set([...prev, ...selectedIds])));
                  setStep(3);
                }}
                onPBCFetched={() => loadDataset(dataset, false)}
                onOpenRecords={() => setDrawer('records')}
              />
            )}

            {step === 3 && (
              <Step3InspectEvidence
                dataset={dataset}
                entryId={inspectEntryId}
                activeLead={activeLead}
                staffList={staffList}
                pinnedDocIds={pinnedDocIds}
                citedTxIds={citedTxIds}
                assessments={assessments}
                onTogglePinDoc={(docId) =>
                  setPinnedDocIds((prev) =>
                    prev.includes(docId) ? prev.filter((d) => d !== docId) : [...prev, docId],
                  )
                }
                onAddCitedTx={(txId) =>
                  setCitedTxIds((prev) => (prev.includes(txId) ? prev : [...prev, txId]))
                }
                onUpdateAssessment={(pid, patch) =>
                  setAssessments((prev) => ({ ...prev, [pid]: patch }))
                }
                onSwitchEntry={(id) => setInspectEntryId(id)}
                onBackToStep2={() => setStep(2)}
                onClearLead={handleClearLead}
                onProceedToVerdict={() => {
                  setDossierInitialMode('draft');
                  setStep(4);
                }}
              />
            )}

            {step === 4 && (
              <Step4Dossier
                dataset={dataset}
                staffList={staffList}
                initialTxIds={citedTxIds}
                initialDocIds={pinnedDocIds}
                assessments={assessments}
                initialMode={dossierInitialMode}
                onInspectEntry={(id) => {
                  setInspectEntryId(id);
                  setStep(3);
                }}
                onAccusationsChanged={() => loadDataset(dataset, false)}
                onResetCaseDraft={resetCaseDraft}
              />
            )}
          </>
        )}
      </main>

      {/* Slide-Over Utility Drawers (Ledger Search & Free Company Records) */}
      <UtilityDrawers
        dataset={dataset}
        mode={drawer}
        onClose={() => setDrawer(null)}
        onInvestigateEntry={handleInvestigateDirectEntry}
      />

      {/* Initial CSV Statistics Modal */}
      <LedgerStatsModal dataset={dataset} open={statsOpen} onClose={() => setStatsOpen(false)} />
    </div>
  );
};

export default App;
