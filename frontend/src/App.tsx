import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { BookOpen, CloudDownload, Database, LogOut, ShieldCheck } from 'lucide-react';
import { api, setAuthToken, setUnauthorizedHandler } from './api';
import { AuditorLogin } from './components/AuditorLogin';
import { LedgerStatsModal } from './components/LedgerStatsModal';
import { Step1Leads } from './components/Step1Leads';
import { Step2RequestPBC } from './components/Step2RequestPBC';
import { Step3InspectEvidence, type PersonAssessment } from './components/Step3InspectEvidence';
import { Step4Dossier } from './components/Step4Dossier';
import { UtilityDrawers } from './components/UtilityDrawers';
import {
  DEFAULT_INSPECT_ENTRY,
  buildUrl,
  getDocumentTitle,
  isPlainLeftClick,
  parseRoute,
  type DossierMode,
  type DrawerMode,
  type RouteState,
  type StepNum,
} from './router';
import type {
  AuditorUser,
  AuthConfig,
  DatasetName,
  Lead,
  NextRecommendedPull,
  OverviewData,
  StaffMember,
  SystemStatus,
} from './types';

const STEPS: { num: StepNum; label: string }[] = [
  { num: 1, label: 'Leads' },
  { num: 2, label: 'Request' },
  { num: 3, label: 'Inspect' },
  { num: 4, label: 'Dossiers' },
];

export const App: React.FC = () => {
  const [route, setRoute] = useState<RouteState>(() =>
    parseRoute(window.location.pathname, window.location.search),
  );
  const [lastInspectEntryId, setLastInspectEntryId] = useState<string>(
    () => parseRoute(window.location.pathname, window.location.search).inspectEntryId || DEFAULT_INSPECT_ENTRY,
  );

  const navigate = useCallback(
    (nextOrUpdater: RouteState | ((prev: RouteState) => RouteState), opts?: { replace?: boolean }) => {
      setRoute((prev) => {
        const next = typeof nextOrUpdater === 'function' ? nextOrUpdater(prev) : nextOrUpdater;
        if (next.inspectEntryId) {
          setLastInspectEntryId(next.inspectEntryId);
        }
        const targetUrl = buildUrl(next);
        const currentUrl = window.location.pathname + window.location.search;
        if (targetUrl !== currentUrl) {
          if (opts?.replace) {
            window.history.replaceState(null, '', targetUrl);
          } else {
            window.history.pushState(null, '', targetUrl);
          }
        }
        return next;
      });
    },
    [],
  );

  useEffect(() => {
    const initial = parseRoute(window.location.pathname, window.location.search);
    const canonical = buildUrl(initial);
    if (window.location.pathname + window.location.search !== canonical) {
      window.history.replaceState(null, '', canonical);
    }

    const onPopState = () => {
      const parsed = parseRoute(window.location.pathname, window.location.search);
      if (parsed.inspectEntryId) {
        setLastInspectEntryId(parsed.inspectEntryId);
      }
      setRoute(parsed);
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    document.title = getDocumentTitle(route);
  }, [route]);

  const dataset = route.dataset;
  const step = route.step;
  const drawer = route.drawer;
  const statsOpen = route.statsOpen;
  const directEntryId = route.directEntryId;
  const inspectEntryId = route.inspectEntryId || lastInspectEntryId || DEFAULT_INSPECT_ENTRY;
  const dossierMode = route.dossierMode;

  const [authLoading, setAuthLoading] = useState(true);
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null);
  const [auditor, setAuditor] = useState<AuditorUser | null>(null);

  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [categories, setCategories] = useState<Record<string, number>>({});
  const [nextPull, setNextPull] = useState<NextRecommendedPull | null>(null);
  const [staffList, setStaffList] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setAuditor(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [cfgRes, meRes] = await Promise.allSettled([api.auth.getConfig(), api.auth.me()]);
        if (!active) return;
        if (cfgRes.status === 'fulfilled') {
          setAuthConfig(cfgRes.value);
        }
        if (meRes.status === 'fulfilled' && meRes.value.authenticated) {
          setAuditor(meRes.value.user);
        } else {
          setAuditor(null);
        }
      } finally {
        if (active) setAuthLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const handleAuthenticated = useCallback((user: AuditorUser, accessToken: string) => {
    setAuthToken(accessToken);
    setAuditor(user);
    setError(null);
  }, []);

  const handleSignOut = async () => {
    try {
      await api.auth.logout();
    } catch {
      // clear local state regardless
    } finally {
      setAuthToken(null);
      setAuditor(null);
      setStatus(null);
      setOverview(null);
      setLeads([]);
    }
  };

  const [citedTxIds, setCitedTxIds] = useState<string[]>([]);
  const [pinnedDocIds, setPinnedDocIds] = useState<string[]>([]);
  const [assessments, setAssessments] = useState<Record<string, PersonAssessment>>({});

  const activeLead = useMemo<Lead | null>(() => {
    if (!route.leadId) return null;
    return leads.find((l) => l.lead_id === route.leadId) ?? null;
  }, [leads, route.leadId]);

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
        setNextPull(null);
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
      setNextPull(ld.next_recommended_pull ?? null);
      setStaffList(stf.staff);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!auditor) return;
    loadDataset(dataset);
  }, [auditor, dataset, loadDataset]);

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

  const makeStepRoute = (targetStep: StepNum, extra?: Partial<RouteState>): RouteState => ({
    dataset,
    step: targetStep,
    leadId: targetStep === 2 || targetStep === 3 ? route.leadId : null,
    directEntryId: targetStep === 2 ? route.directEntryId : null,
    inspectEntryId: targetStep === 3 ? inspectEntryId : null,
    docId: targetStep === 3 ? route.docId : null,
    dossierMode: targetStep === 4 ? (extra?.dossierMode ?? 'dossier') : 'dossier',
    drawer: null,
    statsOpen: false,
    ...extra,
  });

  const makeDatasetRoute = (ds: DatasetName): RouteState => ({
    dataset: ds,
    step: 1,
    leadId: null,
    directEntryId: null,
    inspectEntryId: null,
    docId: null,
    dossierMode: 'dossier',
    drawer: null,
    statsOpen: false,
  });

  const handleSpaLink = (next: RouteState) => (e: React.MouseEvent) => {
    if (!isPlainLeftClick(e)) return;
    e.preventDefault();
    navigate(next);
  };

  const handleSelectLead = (lead: Lead) => {
    resetCaseDraft();
    navigate(
      makeStepRoute(2, {
        leadId: lead.lead_id,
        directEntryId: null,
      }),
    );
  };

  const handleInspectCachedLead = (lead: Lead) => {
    const primary = lead.recommended_pbc_ids[0] || lead.all_transaction_ids[0];
    resetCaseDraft();
    if (primary) {
      setCitedTxIds([primary]);
      navigate(
        makeStepRoute(3, {
          leadId: lead.lead_id,
          directEntryId: null,
          inspectEntryId: primary,
          docId: null,
        }),
      );
    } else {
      navigate(
        makeStepRoute(2, {
          leadId: lead.lead_id,
          directEntryId: null,
        }),
      );
    }
  };

  const handleInvestigateDirectEntry = (entryId: string) => {
    resetCaseDraft();
    navigate(
      makeStepRoute(2, {
        leadId: null,
        directEntryId: entryId,
        inspectEntryId: entryId,
        drawer: null,
      }),
    );
  };

  const handleClearLead = (leadId: string, note: string) => {
    persistCleared({ ...clearedLeads, [leadId]: note });
    navigate(makeStepRoute(1, { leadId: null, directEntryId: null }));
  };

  const handleRestoreCleared = (leadId: string) => {
    const next = { ...clearedLeads };
    delete next[leadId];
    persistCleared(next);
  };

  const setDrawer = (nextDrawer: DrawerMode) => {
    navigate((prev) => ({ ...prev, drawer: nextDrawer, statsOpen: false }));
  };

  const setStatsOpen = (open: boolean) => {
    navigate((prev) => ({ ...prev, statsOpen: open, drawer: open ? null : prev.drawer }));
  };

  const handleDossierModeChange = (nextMode: DossierMode) => {
    navigate((prev) => ({ ...prev, step: 4, dossierMode: nextMode }));
  };

  const dsStatus = status?.datasets[dataset];
  const meteredUnits = dsStatus?.usage?.metered_units ?? overview?.usage?.metered_units ?? 0;
  const confirmedCount =
    dataset === 'final'
      ? (dsStatus?.accusations?.standing ?? overview?.accusations_summary?.total ?? 0)
      : (dsStatus?.accusations?.confirmed ?? overview?.accusations_summary?.confirmed ?? 0);
  const targetCulprits = dataset === 'practice' ? 6 : 20;

  const homeRoute = makeStepRoute(1, { leadId: null, directEntryId: null });
  const dossiersRoute = makeStepRoute(4, { dossierMode: 'dossier', leadId: null, directEntryId: null });

  if (authLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAFAF9] text-sm text-stone-500">
        Checking auditor session...
      </div>
    );
  }

  if (!auditor) {
    return <AuditorLogin authConfig={authConfig} onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="min-h-screen bg-[#FAFAF9] text-stone-900">
      {/* Calm, Minimal Header */}
      <header className="sticky top-0 z-40 border-b border-stone-200/80 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1360px] items-center justify-between gap-4 px-5">
          {/* Left: Brand + Dataset Toggle */}
          <div className="flex items-center gap-3">
            <a
              href={buildUrl(homeRoute)}
              onClick={handleSpaLink(homeRoute)}
              className="text-sm font-semibold tracking-tight text-stone-900"
            >
              ForensicPulse
            </a>
            <div className="flex rounded-md border border-stone-200 bg-stone-50 p-0.5 text-xs">
              {(['practice', 'final'] as DatasetName[]).map((ds) => {
                const dsRoute = makeDatasetRoute(ds);
                return (
                  <a
                    key={ds}
                    href={buildUrl(dsRoute)}
                    onClick={handleSpaLink(dsRoute)}
                    className={`rounded px-2 py-0.5 font-medium capitalize transition ${
                      dataset === ds ? 'bg-white text-stone-900 shadow-xs' : 'text-stone-500 hover:text-stone-800'
                    }`}
                  >
                    {ds}
                  </a>
                );
              })}
            </div>
          </div>

          {/* Center: Clean Step Navigation */}
          <nav className="hidden items-center gap-1 md:flex" aria-label="Investigation steps">
            {STEPS.map((s) => {
              const active = step === s.num;
              const target = makeStepRoute(s.num, s.num === 4 ? { dossierMode: 'dossier' } : undefined);
              return (
                <a
                  key={s.num}
                  href={buildUrl(target)}
                  onClick={handleSpaLink(target)}
                  aria-current={active ? 'page' : undefined}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm transition ${
                    active
                      ? 'bg-stone-900 font-medium text-white'
                      : 'text-stone-500 hover:bg-stone-100 hover:text-stone-900'
                  }`}
                >
                  <span className={`font-mono text-xs ${active ? 'text-stone-300' : 'text-stone-400'}`}>
                    {s.num}
                  </span>
                  <span>{s.label}</span>
                </a>
              );
            })}
          </nav>

          {/* Right: Goal Counter + Quiet Utility Drawers */}
          <div className="flex items-center gap-2">
            {(dsStatus?.usage || overview?.usage) && (
              <a
                href={buildUrl(dossiersRoute)}
                onClick={handleSpaLink(dossiersRoute)}
                title="Culprits confirmed vs. metered document units requested"
                className="hidden items-center gap-2 rounded-full border border-stone-200 bg-stone-50 px-3 py-1 text-xs font-medium text-stone-700 transition hover:border-stone-300 sm:inline-flex"
              >
                <span className="font-mono tabular-nums text-emerald-700">
                  {confirmedCount}/{targetCulprits} found
                </span>
                <span className="text-stone-300">·</span>
                <span className="font-mono tabular-nums text-stone-600">
                  {meteredUnits} {meteredUnits === 1 ? 'unit' : 'units'}
                </span>
              </a>
            )}

            <button
              onClick={() => setDrawer(drawer === 'ledger' ? null : 'ledger')}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                drawer === 'ledger'
                  ? 'border-stone-900 bg-stone-900 text-white'
                  : 'border-stone-200 bg-white text-stone-600 hover:border-stone-400 hover:text-stone-900'
              }`}
            >
              <Database className="h-3.5 w-3.5" />
              <span className="hidden lg:inline">Ledger</span>
            </button>

            <button
              onClick={() => setDrawer(drawer === 'records' ? null : 'records')}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                drawer === 'records'
                  ? 'border-stone-900 bg-stone-900 text-white'
                  : 'border-stone-200 bg-white text-stone-600 hover:border-stone-400 hover:text-stone-900'
              }`}
            >
              <BookOpen className="h-3.5 w-3.5" />
              <span className="hidden lg:inline">Records</span>
            </button>

            <div className="ml-1 flex items-center gap-1.5 border-l border-stone-200 pl-2">
              <span
                title={`Signed in as ${auditor.name} (${auditor.role})`}
                className="hidden items-center gap-1.5 rounded-full border border-stone-200 bg-stone-50 px-2.5 py-1 text-xs text-stone-700 xl:inline-flex"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-700" />
                <span className="max-w-[120px] truncate font-medium">{auditor.name}</span>
                <span className="rounded bg-stone-200/80 px-1 py-0.2 text-[10px] font-medium uppercase tracking-wide text-stone-600">
                  Auditor
                </span>
              </span>
              <button
                type="button"
                onClick={handleSignOut}
                title="Sign out"
                aria-label="Sign out"
                className="inline-flex items-center gap-1 rounded-lg border border-stone-200 bg-white px-2 py-1 text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Sign out</span>
              </button>
            </div>
          </div>
        </div>

        {/* Mobile Stepper */}
        <div className="flex justify-center gap-1 border-t border-stone-100 px-3 py-1.5 md:hidden">
          {STEPS.map((s) => {
            const target = makeStepRoute(s.num, s.num === 4 ? { dossierMode: 'dossier' } : undefined);
            return (
              <a
                key={s.num}
                href={buildUrl(target)}
                onClick={handleSpaLink(target)}
                aria-current={step === s.num ? 'page' : undefined}
                className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                  step === s.num ? 'bg-stone-900 text-white' : 'text-stone-500'
                }`}
              >
                {s.num}. {s.label}
              </a>
            );
          })}
        </div>
      </header>

      {/* Main Content */}
      <main className="px-5 py-6">
        {error && (
          <div className="mx-auto mb-5 max-w-5xl rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {!dsStatus?.ready && !loading ? (
          <div className="mx-auto mt-14 max-w-md rounded-xl border border-stone-200 bg-white p-8 text-center">
            <CloudDownload className="mx-auto h-8 w-8 text-stone-400" />
            <h2 className="mt-3 text-lg font-semibold text-stone-900">
              Sync <span className="uppercase">{dataset}</span> Engagement Files
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-stone-500">
              Download the free general ledger and company records to build the local index and prioritize leads at 0 units.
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
                dataset={dataset}
                overview={overview}
                leads={leads}
                categories={categories}
                nextPull={nextPull}
                clearedLeads={clearedLeads}
                confirmedCount={confirmedCount}
                targetCulprits={targetCulprits}
                loading={loading}
                onSelectLead={handleSelectLead}
                onInspectCachedLead={handleInspectCachedLead}
                onClearLead={handleClearLead}
                onRestoreCleared={handleRestoreCleared}
                onRefresh={() => loadDataset(dataset, true)}
                onOpenStats={() => setStatsOpen(true)}
                onOpenDossiers={() => navigate(dossiersRoute)}
              />
            )}

            {step === 2 && (
              <Step2RequestPBC
                dataset={dataset}
                lead={activeLead}
                directEntryId={directEntryId}
                onBack={() => navigate(makeStepRoute(1, { leadId: null, directEntryId: null }))}
                onClearLead={handleClearLead}
                onProceedToInspect={(primaryId, selectedIds) => {
                  setCitedTxIds((prev) => Array.from(new Set([...prev, ...selectedIds])));
                  navigate(
                    makeStepRoute(3, {
                      inspectEntryId: primaryId,
                      docId: null,
                    }),
                  );
                }}
                onPBCFetched={() => loadDataset(dataset, false)}
                onOpenRecords={() => setDrawer('records')}
              />
            )}

            {step === 3 && (
              <Step3InspectEvidence
                dataset={dataset}
                entryId={inspectEntryId}
                selectedDocId={route.docId}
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
                onSelectDoc={(docId) =>
                  navigate((prev) => ({ ...prev, step: 3, inspectEntryId, docId }))
                }
                onSwitchEntry={(id) =>
                  navigate(
                    makeStepRoute(3, {
                      inspectEntryId: id,
                      docId: null,
                    }),
                  )
                }
                onBackToLeads={() => navigate(homeRoute)}
                onBackToStep2={() =>
                  navigate(
                    makeStepRoute(2, {
                      leadId: route.leadId,
                      directEntryId: route.leadId ? null : inspectEntryId,
                    }),
                  )
                }
                onClearLead={handleClearLead}
                onProceedToVerdict={() => {
                  navigate(makeStepRoute(4, { dossierMode: 'draft' }));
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
                initialMode={dossierMode}
                onModeChange={handleDossierModeChange}
                onInspectEntry={(id) => {
                  navigate(
                    makeStepRoute(3, {
                      leadId: null,
                      inspectEntryId: id,
                      docId: null,
                    }),
                  );
                }}
                onAccusationsChanged={() => loadDataset(dataset, false)}
                onResetCaseDraft={resetCaseDraft}
              />
            )}
          </>
        )}
      </main>

      <UtilityDrawers
        dataset={dataset}
        mode={drawer}
        onClose={() => setDrawer(null)}
        onInvestigateEntry={handleInvestigateDirectEntry}
      />

      <LedgerStatsModal dataset={dataset} open={statsOpen} onClose={() => setStatsOpen(false)} />
    </div>
  );
};

export default App;
