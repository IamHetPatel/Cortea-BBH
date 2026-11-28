import { ShieldCheck, RefreshCw, SearchCode, FileCheck2, LayoutList, Lock, Sparkles } from 'lucide-react';
import type { DatasetName, SummaryResponse } from '../api/client';

interface TopAuditRibbonProps {
  dataset: DatasetName;
  onDatasetChange: (d: DatasetName) => void;
  activeView: 'triage' | 'workpaper' | 'accusations';
  onViewChange: (v: 'triage' | 'workpaper' | 'accusations') => void;
  summary: SummaryResponse | null;
  humanGate: boolean;
  onToggleHumanGate: () => void;
  onOpenPbcDrawer: () => void;
  onSyncUsage: () => void;
  syncing: boolean;
}

export function TopAuditRibbon({
  dataset,
  onDatasetChange,
  activeView,
  onViewChange,
  summary,
  humanGate,
  onToggleHumanGate,
  onOpenPbcDrawer,
  onSyncUsage,
  syncing,
}: TopAuditRibbonProps) {
  const used = summary?.budget.metered_units ?? 0;
  const cap = summary?.budget.budget_cap ?? (dataset === 'practice' ? 22 : 110);
  const saved = summary?.budget.cache_hits_saved ?? 0;
  const pct = Math.min(100, Math.round((used / Math.max(cap, 1)) * 100));

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex max-w-[1680px] flex-wrap items-center justify-between gap-3 px-4 py-2.5">
        {/* Brand + Dataset Switcher */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded bg-slate-900 text-xs font-bold tracking-wider text-amber-300">
              TM
            </div>
            <div>
              <div className="text-sm font-bold tracking-tight text-slate-900">TICKMARK</div>
              <div className="text-[11px] text-slate-500">Forensic Audit Workbench</div>
            </div>
          </div>

          <div className="ml-2 flex rounded-md border border-slate-200 bg-slate-50 p-0.5 text-xs font-semibold">
            <button
              onClick={() => onDatasetChange('practice')}
              className={`rounded px-2.5 py-1 transition ${
                dataset === 'practice'
                  ? 'bg-blue-700 text-white shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              PRACTICE
            </button>
            <button
              onClick={() => onDatasetChange('final')}
              className={`rounded px-2.5 py-1 transition ${
                dataset === 'final'
                  ? 'bg-rose-700 text-white shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              FINAL
            </button>
          </div>
        </div>

        {/* Navigation Views */}
        <nav className="flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 p-1 text-xs font-medium">
          <button
            onClick={() => onViewChange('triage')}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 transition ${
              activeView === 'triage'
                ? 'bg-white text-slate-900 shadow-xs ring-1 ring-slate-200'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <LayoutList className="h-3.5 w-3.5" />
            1. Lead Triage
          </button>
          <button
            onClick={() => onViewChange('workpaper')}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 transition ${
              activeView === 'workpaper'
                ? 'bg-white text-slate-900 shadow-xs ring-1 ring-slate-200'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <SearchCode className="h-3.5 w-3.5" />
            2. Case Workpaper
          </button>
          <button
            onClick={() => onViewChange('accusations')}
            className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 transition ${
              activeView === 'accusations'
                ? 'bg-white text-slate-900 shadow-xs ring-1 ring-slate-200'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <FileCheck2 className="h-3.5 w-3.5" />
            3. Accusation Ledger
            {summary && summary.progress.accusations_submitted > 0 && (
              <span className="ml-1 rounded-full bg-emerald-100 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800">
                {summary.progress.accusations_correct}/{summary.progress.accusations_submitted}
              </span>
            )}
          </button>
        </nav>

        {/* Live PBC Unit Budget Meter & Controls */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2.5 rounded-md border border-slate-200 bg-[#FAF9F6] px-3 py-1.5">
            <div>
              <div className="flex items-center gap-2 text-[11px] font-semibold text-slate-700">
                <span>PBC Units:</span>
                <span className="font-mono text-slate-900">
                  {used} / {cap}u
                </span>
                <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[10px] text-emerald-800">
                  {saved}u Cached
                </span>
              </div>
              <div className="mt-1 h-1.5 w-40 overflow-hidden rounded-full bg-slate-200">
                <div
                  className={`h-full transition-all ${
                    pct >= 85 ? 'bg-rose-600' : pct >= 60 ? 'bg-amber-500' : 'bg-blue-600'
                  }`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
            <button
              onClick={onSyncUsage}
              disabled={syncing}
              title="Sync live GET /usage from server"
              className="rounded p-1 text-slate-500 hover:bg-slate-200 hover:text-slate-900"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncing ? 'animate-spin' : ''}`} />
            </button>
          </div>

          <button
            onClick={onToggleHumanGate}
            className={`flex items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-xs font-semibold transition ${
              humanGate
                ? 'border-emerald-300 bg-emerald-50 text-emerald-900'
                : 'border-amber-300 bg-amber-50 text-amber-900'
            }`}
            title="Human Gate requires manual review before every metered PBC or accusation call"
          >
            {humanGate ? <Lock className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
            {humanGate ? 'Human Gate' : 'Guided Assist'}
          </button>

          <button
            onClick={onOpenPbcDrawer}
            className="flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white shadow-xs hover:bg-slate-800"
          >
            <ShieldCheck className="h-3.5 w-3.5 text-amber-300" />
            PBC Gate (b=1)
          </button>
        </div>
      </div>
    </header>
  );
}
