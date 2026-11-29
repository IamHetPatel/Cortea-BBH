import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  BarChart3,
  BookOpen,
  Cpu,
  Database,
  FileSearch,
  FileText,
  FolderCheck,
  Monitor,
  Search,
  Send,
  ShieldAlert,
  SlidersHorizontal,
  User,
  X,
} from 'lucide-react';
import { api } from '../api';
import { extractEntityName } from '../leadFormatter';
import { buildSearchRegex, parseSearchTerms } from '../searchTerms';
import type {
  DatasetName,
  DocumentSearchHit,
  FileSearchResponse,
  Lead,
  RecordSearchHit,
  StaffMember,
} from '../types';
import { ProofSlotsCompact } from './ProofSlotsBar';
import { SearchMarks } from './SearchMarks';

const SEARCH_DEBOUNCE_MS = 150;
const GROUP_TITLE_CLASS = 'px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase';

interface Props {
  open: boolean;
  onClose: () => void;
  dataset: DatasetName;
  /** null searches every retrieved document; a list limits document results to those entries. */
  searchTxIds: string[] | null;
  onOpenDocument: (hit: DocumentSearchHit, query: string) => void;
  onOpenRecord: (hit: RecordSearchHit, query: string) => void;
  leads: Lead[];
  staffList: StaffMember[];
  presentationMode: boolean;
  onTogglePresentationMode: () => void;
  onNavigateStep: (step: 1 | 2 | 3 | 4, opts?: { dossierMode?: 'dossier' | 'draft' }) => void;
  onOpenDrawer: (drawer: 'ledger' | 'records' | 'dev') => void;
  onOpenStats: () => void;
  onOpenSettings: () => void;
  onSelectLead: (lead: Lead) => void;
  onInspectEntry: (entryId: string, leadId?: string | null) => void;
  onSelectStaff: (personId: string) => void;
}

/** Lightweight keyboard command palette (⌘K / Ctrl+K) adapted from Dev's editorial UI into Vouch. */
export const CommandPalette: React.FC<Props> = ({
  open,
  onClose,
  dataset,
  searchTxIds,
  onOpenDocument,
  onOpenRecord,
  leads,
  staffList,
  presentationMode,
  onTogglePresentationMode,
  onNavigateStep,
  onOpenDrawer,
  onOpenStats,
  onOpenSettings,
  onSelectLead,
  onInspectEntry,
  onSelectStaff,
}) => {
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [fileResult, setFileResult] = useState<{
    query: string;
    dataset: DatasetName;
    scope: string[] | null;
    data: FileSearchResponse;
  } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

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

  const trimmed = query.trim();
  const fileQuery = parseSearchTerms(trimmed).length > 0 ? trimmed : '';

  useEffect(() => {
    setSearchError(null);
    if (!open || !fileQuery) {
      setFileResult(null);
      setSearching(false);
      return;
    }
    let active = true;
    setSearching(true);
    const timer = window.setTimeout(() => {
      api
        .searchFiles(dataset, { q: fileQuery, tx_ids: searchTxIds })
        .then((data) => {
          if (active) setFileResult({ query: fileQuery, dataset, scope: searchTxIds, data });
        })
        .catch((e) => {
          if (!active) return;
          setFileResult(null);
          setSearchError(e.message);
        })
        .finally(() => {
          if (active) setSearching(false);
        });
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [open, fileQuery, dataset, searchTxIds]);

  // Results may trail the query while typing, but never cross a dataset or a change of search scope.
  const files =
    fileResult && fileResult.dataset === dataset && fileResult.scope === searchTxIds ? fileResult : null;
  const filePattern = useMemo(() => buildSearchRegex(files?.query), [files?.query]);
  const documentHits = files?.data.documents.hits ?? [];
  const recordHits = files?.data.records.hits ?? [];

  useEffect(() => {
    setActiveIndex(0);
  }, [query, files]);

  const navActions = useMemo(() => {
    const items = [
      { id: 'step-1', label: '1. Leads Queue', hint: '0-unit triage', icon: ShieldAlert, run: () => onNavigateStep(1) },
      { id: 'step-2', label: '2. Request Gate', hint: '1-unit PBC', icon: Send, run: () => onNavigateStep(2) },
      { id: 'step-3', label: '3. Inspect Evidence', hint: 'Source docs', icon: FileSearch, run: () => onNavigateStep(3) },
      { id: 'step-4', label: '4. Filed Dossiers', hint: 'Conclusion → Source', icon: FolderCheck, run: () => onNavigateStep(4, { dossierMode: 'dossier' }) },
      { id: 'drawer-dev', label: 'Pipeline & 5-Slot Proof Engine', hint: '20 DuckDB + Het S1–S5 + KG', icon: Cpu, run: () => onOpenDrawer('dev') },
      { id: 'drawer-ledger', label: 'Ledger Explorer', hint: 'Search all entries', icon: Database, run: () => onOpenDrawer('ledger') },
      { id: 'drawer-records', label: 'Company Records', hint: 'Policies & disclosures', icon: BookOpen, run: () => onOpenDrawer('records') },
      { id: 'modal-stats', label: 'Ledger Statistics', hint: 'Trends & Benford', icon: BarChart3, run: onOpenStats },
      { id: 'modal-autonomy', label: 'Autonomy Settings', hint: 'Manual / Assisted / Auto', icon: SlidersHorizontal, run: onOpenSettings },
    ];
    if (!q) return items;
    return items.filter((i) => `${i.label} ${i.hint}`.toLowerCase().includes(q));
  }, [q, onNavigateStep, onOpenDrawer, onOpenStats, onOpenSettings]);

  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    if (activeIndex === 0) list.scrollTop = 0;
    else list.querySelector(`[data-row-index="${activeIndex}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex]);

  if (!open) return null;

  const openLead = (lead: Lead) => {
    const cachedEntry = lead.cached_entry_ids?.[0] || lead.recommended_pbc_ids[0] || lead.all_transaction_ids[0];
    if (lead.cached_total_count > 0 && cachedEntry) {
      onInspectEntry(cachedEntry, lead.lead_id);
    } else {
      onSelectLead(lead);
    }
  };

  // Every clickable row in on-screen order, so that the arrow keys and Enter follow what the auditor sees.
  const rowActions: (() => void)[] = [
    ...matchingLeads.map((lead) => () => openLead(lead)),
    ...documentHits.map((hit) => () => onOpenDocument(hit, files!.query)),
    ...recordHits.map((hit) => () => onOpenRecord(hit, files!.query)),
    ...matchingStaff.map((s) => () => onSelectStaff(s.person_id)),
    ...navActions.map((item) => item.run),
    onTogglePresentationMode,
  ];
  const documentStart = matchingLeads.length;
  const recordStart = documentStart + documentHits.length;
  const staffStart = recordStart + recordHits.length;
  const navStart = staffStart + matchingStaff.length;
  const presentationIndex = navStart + navActions.length;
  const selectedIndex = Math.min(activeIndex, rowActions.length - 1);

  const runRow = (index: number) => {
    const run = rowActions[index];
    if (!run) return;
    onClose();
    run();
  };

  const rowProps = (index: number) => ({
    type: 'button' as const,
    'data-row-index': index,
    'aria-selected': index === selectedIndex,
    onClick: () => runRow(index),
    onMouseMove: () => setActiveIndex(index),
  });
  const rowClass = (index: number) =>
    `flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-800 transition ${
      index === selectedIndex ? 'bg-stone-100' : ''
    }`;

  const onInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const step = e.key === 'ArrowDown' ? 1 : -1;
      setActiveIndex((selectedIndex + step + rowActions.length) % rowActions.length);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      runRow(selectedIndex);
    } else if (e.key === 'Escape') {
      // Close only the palette, not a drawer that is open underneath it.
      e.preventDefault();
      e.stopPropagation();
      onClose();
    }
  };

  const noFileMatch =
    files && files.query === fileQuery && files.data.documents.total + files.data.records.total === 0;

  const fileGroupTitle = (title: string, shown: number, total: number) => (
    <div className={`flex items-center justify-between gap-2 ${GROUP_TITLE_CLASS}`}>
      <span>{title}</span>
      <span className="font-mono font-medium normal-case tabular-nums">
        {total > shown ? `${shown} of ${total} · refine to narrow` : total}
      </span>
    </div>
  );

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-stone-900/35 px-4 pt-20 backdrop-blur-[1px] animate-fp-backdrop"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-label="Command palette"
        className="w-full max-w-2xl overflow-hidden rounded-xl border border-stone-200 bg-white shadow-2xl animate-fp-modal-pop"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-stone-200 px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-stone-400" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onInputKeyDown}
            maxLength={200}
            placeholder="Search file names & contents, leads, staff, or tools..."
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

        <div ref={listRef} className="max-h-[min(520px,62vh)] overflow-y-auto p-2 space-y-3">
          {matchingLeads.length > 0 && (
            <div>
              <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                {q ? 'Matching Leads' : '5-Slot Engine Accusable Leads'}
              </div>
              <div className="space-y-0.5">
                {matchingLeads.map((lead, i) => {
                  const isCached = lead.cached_total_count > 0;
                  return (
                    <button key={lead.lead_id} {...rowProps(i)} className={rowClass(i)}>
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

          {documentHits.length > 0 && (
            <div role="group" aria-label="Documents">
              {fileGroupTitle('Documents', documentHits.length, files!.data.documents.total)}
              <div className="space-y-0.5">
                {documentHits.map((hit, i) => (
                  <button key={hit.document_id} {...rowProps(documentStart + i)} className={rowClass(documentStart + i)}>
                    <FileText className="h-3.5 w-3.5 shrink-0 self-start mt-0.5 text-stone-400" />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-mono font-medium text-stone-900">
                          <SearchMarks text={hit.filename} pattern={filePattern} />
                        </span>
                        <span className="shrink-0 font-mono text-[10px] text-stone-400">
                          {hit.transaction_ids[0]}
                          {hit.transaction_ids.length > 1 && ` +${hit.transaction_ids.length - 1}`}
                        </span>
                      </div>
                      <div className="truncate text-[11px] text-stone-500">
                        {hit.snippet ? <SearchMarks text={hit.snippet} pattern={filePattern} /> : 'Matched in file details'}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {recordHits.length > 0 && (
            <div role="group" aria-label="Company records">
              {fileGroupTitle('Company Records', recordHits.length, files!.data.records.total)}
              <div className="space-y-0.5">
                {recordHits.map((hit, i) => (
                  <button key={hit.path} {...rowProps(recordStart + i)} className={rowClass(recordStart + i)}>
                    <BookOpen className="h-3.5 w-3.5 shrink-0 self-start mt-0.5 text-stone-400" />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-mono font-medium text-stone-900">
                          <SearchMarks text={hit.path} pattern={filePattern} />
                        </span>
                        <span className="shrink-0 text-[10px] text-stone-400">Free record</span>
                      </div>
                      <div className="truncate text-[11px] text-stone-500">
                        <span className="font-medium text-stone-600">
                          <SearchMarks text={hit.title} pattern={filePattern} />
                        </span>
                        {hit.snippet && hit.snippet.toLowerCase() !== hit.title.toLowerCase() && (
                          <>
                            {' · '}
                            <SearchMarks text={hit.snippet} pattern={filePattern} />
                          </>
                        )}
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {fileQuery && (searching || searchError || noFileMatch) && (
            <div role="status" className="px-2.5 text-[11px]">
              {searchError ? (
                <span className="text-rose-700">File search failed: {searchError}</span>
              ) : searching ? (
                <span className="text-stone-400">Searching files…</span>
              ) : (
                <span className="text-stone-500">
                  No file names or contents match <span className="font-mono text-stone-700">{fileQuery}</span>
                  {searchTxIds && ' in company records or this session’s documents'}.
                </span>
              )}
            </div>
          )}

          {matchingStaff.length > 0 && (
            <div>
              <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                Staff Directory
              </div>
              <div className="space-y-0.5">
                {matchingStaff.map((s, i) => (
                  <button key={s.person_id} {...rowProps(staffStart + i)} className={rowClass(staffStart + i)}>
                    <span className="flex items-center gap-2 min-w-0">
                      <User className="h-3.5 w-3.5 shrink-0 text-stone-400" />
                      <span className="truncate font-medium text-stone-900">{s.name}</span>
                      <span className="truncate text-[11px] text-stone-500">{s.title}</span>
                    </span>
                    <span className="shrink-0 font-mono text-[11px] text-stone-400">{s.person_id}</span>
                  </button>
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
                {navActions.map((item, i) => {
                  const Icon = item.icon;
                  return (
                    <button key={item.id} {...rowProps(navStart + i)} className={rowClass(navStart + i)}>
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
              Display
            </div>
            <div className="space-y-0.5">
              <button {...rowProps(presentationIndex)} className={rowClass(presentationIndex)}>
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

        <div className="flex items-center justify-between gap-3 border-t border-stone-100 bg-stone-50 px-4 py-2 text-[11px] text-stone-500">
          <span className="shrink-0">⌘K / Ctrl+K · ↑↓ Enter · Esc</span>
          <span className="truncate">
            File search: 0 units ·{' '}
            {searchTxIds ? 'documents limited to this session’s requests' : 'retrieved documents + free records'}
          </span>
        </div>
      </div>
    </div>
  );
};
