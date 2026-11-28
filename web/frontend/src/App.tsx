import { useEffect, useState } from 'react';
import {
  apiGet,
  apiPost,
  type AutoClearedItem,
  type DatasetName,
  type LeadItem,
  type SummaryResponse,
} from './api/client';
import { TopAuditRibbon } from './components/TopAuditRibbon';
import { PbcPreflightDrawer } from './components/PbcPreflightDrawer';
import { LeadTriageBoard } from './views/LeadTriageBoard';
import { CaseWorkpaper } from './views/CaseWorkpaper';
import { AccusationLedger } from './views/AccusationLedger';

export default function App() {
  const [dataset, setDataset] = useState<DatasetName>('practice');
  const [activeView, setActiveView] = useState<'triage' | 'workpaper' | 'accusations'>('triage');
  const [summary, setSummary] = useState<SummaryResponse | null>(null);
  const [leads, setLeads] = useState<LeadItem[]>([]);
  const [cleared, setCleared] = useState<AutoClearedItem[]>([]);
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(null);
  const [previewCaseId, setPreviewCaseId] = useState<string | null>(null);
  const [humanGate, setHumanGate] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);

  // Slide-over PBC Pre-Flight Drawer state
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTx, setDrawerTx] = useState('');
  const [drawerLeadId, setDrawerLeadId] = useState<string | null>(null);
  const [drawerRationale, setDrawerRationale] = useState('');

  const loadAll = async (ds: DatasetName = dataset) => {
    try {
      const [sum, ld, cl] = await Promise.all([
        apiGet<SummaryResponse>(`/api/ui/${ds}/summary`),
        apiGet<{ leads: LeadItem[] }>(`/api/ui/${ds}/leads`),
        apiGet<{ items: AutoClearedItem[] }>(`/api/ui/${ds}/cleared`),
      ]);
      setSummary(sum);
      setLeads(ld.leads);
      setCleared(cl.items);
      if (!selectedLeadId && ld.leads.length > 0) {
        const firstInteresting = ld.leads.find((x) => x.evidence_tier === 'A') || ld.leads[0];
        setSelectedLeadId(firstInteresting.lead_id);
      }
    } catch {
      // Backend might still be initializing
    }
  };

  useEffect(() => {
    setSelectedLeadId(null);
    loadAll(dataset);
  }, [dataset]);

  const handleSyncUsage = async () => {
    setSyncing(true);
    try {
      await apiPost(`/api/ui/${dataset}/usage/sync`);
      await loadAll(dataset);
    } finally {
      setSyncing(false);
    }
  };

  const openProbeDrawer = (tx: string, leadId: string | null, rationale: string) => {
    setDrawerTx(tx);
    setDrawerLeadId(leadId);
    setDrawerRationale(rationale);
    setDrawerOpen(true);
  };

  return (
    <div className="min-h-screen bg-[#FAF9F6] text-slate-900">
      <TopAuditRibbon
        dataset={dataset}
        onDatasetChange={setDataset}
        activeView={activeView}
        onViewChange={setActiveView}
        summary={summary}
        humanGate={humanGate}
        onToggleHumanGate={() => setHumanGate((v) => !v)}
        onOpenPbcDrawer={() => openProbeDrawer('', selectedLeadId, 'Targeted b=1 forensic probe')}
        onSyncUsage={handleSyncUsage}
        syncing={syncing}
      />

      {activeView === 'triage' && (
        <LeadTriageBoard
          summary={summary}
          leads={leads}
          clearedItems={cleared}
          onOpenCase={(lid) => {
            setSelectedLeadId(lid);
            setActiveView('workpaper');
          }}
          onProbeLead={(tx, lid, rat) => openProbeDrawer(tx, lid, rat)}
        />
      )}

      {activeView === 'workpaper' && (
        <CaseWorkpaper
          dataset={dataset}
          leadId={selectedLeadId}
          onProbeTx={(tx, lid, rat) => openProbeDrawer(tx, lid, rat)}
          onOpenAccusationPreview={(cid) => {
            setPreviewCaseId(cid);
            setActiveView('accusations');
          }}
          refreshNonce={refreshNonce}
        />
      )}

      {activeView === 'accusations' && (
        <AccusationLedger
          dataset={dataset}
          previewCaseId={previewCaseId}
          onRefreshAll={() => {
            loadAll(dataset);
            setRefreshNonce((n) => n + 1);
          }}
        />
      )}

      <PbcPreflightDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        dataset={dataset}
        initialTx={drawerTx}
        leadId={drawerLeadId}
        initialRationale={drawerRationale}
        onCompleted={() => {
          loadAll(dataset);
          setRefreshNonce((n) => n + 1);
        }}
      />
    </div>
  );
}
