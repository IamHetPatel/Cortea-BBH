import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  BarChart3,
  BookOpen,
  Command,
  Cpu,
  Database,
  FileSearch,
  FolderCheck,
  Monitor,
  Play,
  Search,
  Send,
  ShieldAlert,
  SlidersHorizontal,
  User,
  X,
} from 'lucide-react';
import { extractEntityName } from '../leadFormatter';
import type { Lead, StaffMember } from '../types';
import { ProofSlotsCompact } from './ProofSlotsBar';

interface Props {
  open: boolean;
  onClose: () => void;
  leads: Lead[];
  staffList: StaffMember[];
  presentationMode: boolean;
  onTogglePresentationMode: () => void;
  onStartGuidedDemo: () => void;
  onNavigateStep: (step: 1 | 2 | 3 | 4, opts?: { dossierMode?: 'dossier' | 'draft' }) => void;
  onOpenDrawer: (drawer: 'ledger' | 'records' | 'dev') => void;
  onOpenStats: () => void;
  onOpenSettings: () => void;
  onSelectLead: (lead: Lead) => void;
  onInspectEntry: (entryId: string, leadId?: string | null) => void;
}

/** Lightweight keyboard command palette (⌘K / Ctrl+K) adapted from Dev's editorial UI into ForensicPulse. */
export const CommandPalette: React.FC<Props> = ({
  open,
  onClose,
  leads,
  staffList,
  presentationMode,
  onTogglePresentationMode,
  onStartGuidedDemo,
  onNavigateStep,
  onOpenDrawer,
  onOpenStats,
  onOpenSettings,
  onSelectLead,
  onInspectEntry,
}) => {
  const [query, setQuery] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setQuery('');
      window.setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const q = query.trim().toLowerCase();

  const matchingLeads = useMemo(() => {
    if (!q) {
      return leads.filter((l) => l.engine_proof?.status === 'accusable').slice(0, 4);
    }
    return leads
      .filter((l) => {
        const hay = `${extractEntityName(l)} ${l.title} ${l.category} ${l.recommended_pbc_ids.join(' ')}`.toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 6);
  }, [leads, q]);

  const matchingStaff = useMemo(() => {
    if (!q) return [];
    return staffList
      .filter(
        (s) =>
          s.name.toLowerCase().includes(q) ||
          s.person_id.toLowerCase().includes(q) ||
          s.employee_no.toLowerCase().includes(q) ||
          s.title.toLowerCase().includes(q),
      )
      .slice(0, 5);
  }, [staffList, q]);

  const navActions = useMemo(() => {
    const items = [
      { id: 'step-1', label: '1. Leads Queue', hint: '0-unit triage', icon: ShieldAlert, run: () => onNavigateStep(1) },
      { id: 'step-2', label: '2. Request Gate', hint: '1-unit PBC', icon: Send, run: () => onNavigateStep(2) },
      { id: 'step-3', label: '3. Inspect Evidence', hint: 'Source docs', icon: FileSearch, run: () => onNavigateStep(3) },
      { id: 'step-4', label: '4. Filed Dossiers', hint: 'Conclusion → Source', icon: FolderCheck, run: () => onNavigateStep(4, { dossierMode: 'dossier' }) },
      { id: 'drawer-dev', label: 'Pipeline & 5-Slot Proof Engine', hint: '20 DuckDB + Het S1–S5 + KG', icon: Cpu, run: () => onOpenDrawer('dev') },
      { id: 'drawer-ledger', label: 'Ledger Explorer', hint: 'Search 1M+ rows', icon: Database, run: () => onOpenDrawer('ledger') },
      { id: 'drawer-records', label: 'Company Records', hint: 'Policies & disclosures', icon: BookOpen, run: () => onOpenDrawer('records') },
      { id: 'modal-stats', label: 'Ledger Statistics', hint: 'Trends & Benford', icon: BarChart3, run: onOpenStats },
      { id: 'modal-autonomy', label: 'Autonomy Settings', hint: 'Manual / Assisted / Auto', icon: SlidersHorizontal, run: onOpenSettings },
    ];
    if (!q) return items;
    return items.filter((i) => `${i.label} ${i.hint}`.toLowerCase().includes(q));
  }, [q, onNavigateStep, onOpenDrawer, onOpenStats, onOpenSettings]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-stone-900/35 px-4 pt-20 backdrop-blur-[1px]"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Command palette"
        className="w-full max-w-xl overflow-hidden rounded-xl border border-stone-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-stone-200 px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-stone-400" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to stage, lead, staff member, or tool..."
            className="w-full bg-transparent text-sm text-stone-900 placeholder-stone-400 focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close command palette"
            className="rounded p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[420px] overflow-y-auto p-2 space-y-3">
          {matchingLeads.length > 0 && (
            <div>
              <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                {q ? 'Matching Leads' : '5-Slot Engine Accusable Leads'}
              </div>
              <div className="space-y-0.5">
                {matchingLeads.map((lead) => {
                  const cachedEntry = lead.recommended_pbc_ids[0] || lead.all_transaction_ids[0];
                  const isCached = lead.cached_total_count > 0;
                  return (
                    <button
                      key={lead.lead_id}
                      type="button"
                      onClick={() => {
                        onClose();
                        if (isCached && cachedEntry) {
                          onInspectEntry(cachedEntry, lead.lead_id);
                        } else {
                          onSelectLead(lead);
                        }
                      }}
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition hover:bg-stone-100"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium text-stone-900">{extractEntityName(lead)}</div>
                        <div className="truncate text-[11px] text-stone-500">{lead.title}</div>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        {lead.engine_proof && (
                          <ProofSlotsCompact
                            slots={lead.engine_proof.slots}
                            vetoes={lead.engine_proof.vetoes}
                            status={lead.engine_proof.status}
                          />
                        )}
                        <span className="font-mono text-[10px] text-stone-400">
                          {isCached ? 'Inspect' : 'Request'}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {matchingStaff.length > 0 && (
            <div>
              <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                Staff Directory
              </div>
              <div className="space-y-0.5">
                {matchingStaff.map((s) => (
                  <div
                    key={s.person_id}
                    className="flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs text-stone-700"
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <User className="h-3.5 w-3.5 shrink-0 text-stone-400" />
                      <span className="truncate font-medium text-stone-900">{s.name}</span>
                      <span className="truncate text-[11px] text-stone-500">{s.title}</span>
                    </span>
                    <span className="shrink-0 font-mono text-[11px] text-stone-400">{s.person_id}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {navActions.length > 0 && (
            <div>
              <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                Navigate &amp; Tools
              </div>
              <div className="space-y-0.5">
                {navActions.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        onClose();
                        item.run();
                      }}
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-800 transition hover:bg-stone-100"
                    >
                      <span className="flex items-center gap-2">
                        <Icon className="h-3.5 w-3.5 text-stone-500" />
                        <span className="font-medium">{item.label}</span>
                      </span>
                      <span className="font-mono text-[11px] text-stone-400">{item.hint}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div>
            <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
              Demo &amp; Display
            </div>
            <div className="space-y-0.5">
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onStartGuidedDemo();
                }}
                className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-800 transition hover:bg-stone-100"
              >
                <span className="flex items-center gap-2">
                  <Play className="h-3.5 w-3.5 text-stone-600" />
                  <span className="font-medium">Start Guided 2-Minute Demo</span>
                </span>
                <span className="font-mono text-[11px] text-stone-400">6 beats</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  onClose();
                  onTogglePresentationMode();
                }}
                className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-800 transition hover:bg-stone-100"
              >
                <span className="flex items-center gap-2">
                  <Monitor className="h-3.5 w-3.5 text-stone-600" />
                  <span className="font-medium">
                    {presentationMode ? 'Exit' : 'Enter'} Presentation Mode (118% Judge Zoom)
                  </span>
                </span>
                <span className="font-mono text-[11px] text-stone-400">
                  {presentationMode ? 'ON' : 'OFF'}
                </span>
              </button>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-stone-100 bg-stone-50 px-4 py-2 text-[11px] text-stone-500">
          <span className="inline-flex items-center gap-1">
            <Command className="h-3 w-3" /> Press ⌘K / Ctrl+K anywhere
          </span>
          <span className="font-mono">Esc to close</span>
        </div>
      </div>
    </div>
  );
};
