import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  CloudDownload,
  Database,
  Eye,
  Gavel,
  Microscope,
  Network,
  Presentation,
  ShieldAlert,
  Zap,
} from 'lucide-react';
import { api } from './api';
import { CasePresentationView } from './components/CasePresentationView';
import { EntityGraphView } from './components/EntityGraphView';
import { GlassBoxView } from './components/GlassBoxView';
import { LedgerRecordsView } from './components/LedgerRecordsView';
import { TriageView } from './components/TriageView';
import { WorkbenchView } from './components/WorkbenchView';
import type { DatasetName, Lead, OverviewData, SystemStatus } from './types';

type TabKey = 'triage' | 'glassbox' | 'workbench' | 'graph' | 'ledger' | 'cases';

export const App: React.FC = () => {
  const [dataset, setDataset] = useState<DatasetName>('practice');
  const [tab, setTab] = useState<TabKey>('triage');
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [categories, setCategories] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const [activeEntryId, setActiveEntryId] = useState<string>('GJ-2025-0010262');
  const [graphTxFilter, setGraphTxFilter] = useState<string>('');
  const [presentationMode, setPresentationMode] = useState<boolean>(true);
  const [draftSeed, setDraftSeed] = useState<{
    personId?: string;
    transactionIds: string[];
    documentIds: string[];
  } | null>(null);

  const loadDatasetState = useCallback(
    async (ds: DatasetName, refreshLeads = false) => {
      setLoading(true);
      setBannerError(null);
      try {
        const st = await api.getStatus();
        setStatus(st);
        if (!st.datasets[ds]?.ready) {
          setOverview(null);
          setLeads([]);
          setCategories({});
          return;
        }
        const [ov, ld] = await Promise.all([
          api.getOverview(ds),
          api.getLeads(ds, { refresh: refreshLeads }),
        ]);
        setOverview(ov);
        setLeads(ld.leads);
        setCategories(ld.categories);
      } catch (e: any) {
        setBannerError(e.message);
      } finally {
        setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    loadDatasetState(dataset);
  }, [dataset, loadDatasetState]);

  const handleSync = async () => {
    setSyncing(true);
    setBannerError(null);
    try {
      await api.syncDataset(dataset, false);
      await loadDatasetState(dataset, true);
    } catch (e: any) {
      setBannerError(e.message);
    } finally {
      setSyncing(false);
    }
  };

  const handleInspectEntry = (entryId: string) => {
    setActiveEntryId(entryId);
    setTab('workbench');
  };

  const handleOpenGraphForTx = (txIds: string[]) => {
    setGraphTxFilter(txIds.slice(0, 10).join(','));
    setTab('graph');
  };

  const handleStartCaseFromLead = (lead: Lead) => {
    setDraftSeed({
      personId: lead.involved_entities?.person_id || undefined,
      transactionIds: lead.all_transaction_ids.slice(0, 12),
      documentIds: [],
    });
    setPresentationMode(false);
    setTab('cases');
  };

  const handleAddToCase = (txId: string, docIds: string[], personHint?: string) => {
    setDraftSeed({
      personId: personHint,
      transactionIds: [txId],
      documentIds: docIds,
    });
    setPresentationMode(false);
    setTab('cases');
  };

  const dsStatus = status?.datasets[dataset];
  const meteredUnits = dsStatus?.usage?.metered_units ?? overview?.usage?.metered_units ?? 0;
  const confirmedCount = dsStatus?.accusations?.confirmed ?? overview?.accusations_summary?.confirmed ?? 0;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Persistent Top Command Bar */}
      <header className="sticky top-0 z-40 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3">
          {/* Brand + Company */}
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-500 to-indigo-600 shadow-lg shadow-cyan-500/20">
              <Activity className="h-5 w-5 text-white" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-bold tracking-tight text-white">ForensicPulse</span>
                <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-300">
                  AUDIT CLUE
                </span>
              </div>
              <div className="text-[11px] text-slate-400">
                {overview ? `${overview.company_name} (${overview.company_code})` : 'Cortea Forensic Investigation Workbench'}
              </div>
            </div>
          </div>

          {/* Dataset Switcher + Live Efficiency Gauges */}
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex rounded-lg border border-slate-800 bg-slate-900 p-0.5 text-xs">
              {(['practice', 'final'] as DatasetName[]).map((ds) => (
                <button
                  key={ds}
                  onClick={() => setDataset(ds)}
                  className={`rounded-md px-3 py-1 font-semibold capitalize transition ${
                    dataset === ds
                      ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {ds}
                  {status?.datasets[ds]?.ready && (
                    <span className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-emerald-400" />
                  )}
                </button>
              ))}
            </div>

            {!dsStatus?.ready && (
              <button
                onClick={handleSync}
                disabled={syncing}
                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-50"
              >
                <CloudDownload className="h-3.5 w-3.5" />
                {syncing ? `Syncing ${dataset}...` : `Sync ${dataset.toUpperCase()} Data`}
              </button>
            )}

            <div className="flex items-center gap-1.5 rounded-lg border border-amber-500/30 bg-amber-950/20 px-2.5 py-1.5 text-xs">
              <Zap className="h-3.5 w-3.5 text-amber-400" />
              <span className="font-mono font-bold text-amber-300">{meteredUnits}</span>
              <span className="text-[11px] text-amber-200/70">PBC units</span>
            </div>

            <div className="flex items-center gap-1.5 rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-2.5 py-1.5 text-xs">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
              <span className="font-mono font-bold text-emerald-300">{confirmedCount}</span>
              <span className="text-[11px] text-emerald-200/70">confirmed</span>
            </div>

            <button
              onClick={() => {
                setPresentationMode(true);
                setTab('cases');
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                tab === 'cases' && presentationMode
                  ? 'bg-emerald-500 text-slate-950'
                  : 'border border-emerald-500/40 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25'
              }`}
            >
              <Presentation className="h-3.5 w-3.5" /> Presentation Mode
            </button>
          </div>
        </div>

        {/* Navigation Tabs */}
        <nav className="mx-auto flex max-w-[1440px] gap-1 overflow-x-auto px-4 pb-2">
          {(
            [
              ['triage', 'Triage & Leads', ShieldAlert],
              ['glassbox', 'Glass-Box X-Ray', Eye],
              ['workbench', 'Investigation Workbench', Microscope],
              ['graph', 'Entity Link Graph', Network],
              ['ledger', 'Ledger & Records', Database],
              ['cases', 'Cases & Presentation', Gavel],
            ] as const
          ).map(([key, label, Icon]) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                tab === key
                  ? 'bg-slate-800 text-cyan-200 ring-1 ring-slate-700'
                  : 'text-slate-400 hover:bg-slate-900 hover:text-slate-200'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          ))}
        </nav>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1440px] px-4 py-5">
        {bannerError && (
          <div className="mb-4 rounded-xl border border-rose-500/40 bg-rose-950/30 px-4 py-3 text-xs text-rose-200">
            {bannerError}
          </div>
        )}

        {!dsStatus?.ready && !loading ? (
          <div className="mx-auto max-w-xl rounded-2xl border border-slate-800 bg-slate-900/90 p-8 text-center">
            <CloudDownload className="mx-auto h-10 w-10 text-cyan-400" />
            <h2 className="mt-3 text-lg font-bold text-white">
              Dataset <span className="font-mono uppercase text-cyan-300">{dataset}</span> is not synced locally yet
            </h2>
            <p className="mt-2 text-xs leading-relaxed text-slate-400">
              When the Final dataset releases (Sunday 09:00), click below to download the free general ledger (~1M lines) and company records, build the local DuckDB analytical index in seconds, and automatically run all 17 zero-cost forensic detectors.
            </p>
            <button
              onClick={handleSync}
              disabled={syncing}
              className="mt-5 inline-flex items-center gap-2 rounded-xl bg-cyan-600 px-5 py-2.5 text-xs font-bold text-white transition hover:bg-cyan-500 disabled:opacity-50"
            >
              <CloudDownload className="h-4 w-4" />
              {syncing ? 'Downloading & Indexing in DuckDB...' : `Download & Index ${dataset.toUpperCase()} Dataset`}
            </button>
          </div>
        ) : (
          <>
            {tab === 'triage' && (
              <TriageView
                dataset={dataset}
                overview={overview}
                leads={leads}
                categories={categories}
                loading={loading}
                onRefresh={() => loadDatasetState(dataset, true)}
                onInspectEntry={handleInspectEntry}
                onOpenGraphForTx={handleOpenGraphForTx}
                onStartCaseFromLead={handleStartCaseFromLead}
              />
            )}

            {tab === 'glassbox' && (
              <GlassBoxView dataset={dataset} onInspectEntry={handleInspectEntry} />
            )}

            {tab === 'workbench' && (
              <WorkbenchView
                dataset={dataset}
                entryId={activeEntryId}
                onSelectEntry={(id) => setActiveEntryId(id)}
                onPBCFetched={() => loadDatasetState(dataset, false)}
                onAddToCase={handleAddToCase}
              />
            )}

            {tab === 'graph' && (
              <EntityGraphView
                dataset={dataset}
                initialTxFilter={graphTxFilter}
                onInspectEntry={handleInspectEntry}
              />
            )}

            {tab === 'ledger' && (
              <LedgerRecordsView dataset={dataset} onInspectEntry={handleInspectEntry} />
            )}

            {tab === 'cases' && (
              <CasePresentationView
                dataset={dataset}
                presentationMode={presentationMode}
                onTogglePresentation={setPresentationMode}
                draftSeed={draftSeed}
                onInspectEntry={handleInspectEntry}
                onAccusationsChanged={() => loadDatasetState(dataset, false)}
              />
            )}
          </>
        )}
      </main>
    </div>
  );
};
export default App;
