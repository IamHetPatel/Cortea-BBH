import React, { useEffect, useMemo, useRef, useState } from 'react';
import { BookOpen, ChevronLeft, ChevronRight, Database, FileText, Search, X } from 'lucide-react';
import { api } from '../api';
import { buildSearchRegex } from '../searchTerms';
import { SearchMarks, scrollWithin } from './SearchMarks';
import type { DatasetName, LedgerEntry } from '../types';

interface Props {
  dataset: DatasetName;
  mode: 'ledger' | 'records' | null;
  /** Record opened by URL (deep link or file search); wins over the list's own selection. */
  record: string | null;
  recordFind: string | null;
  onSelectRecord: (path: string) => void;
  onClearRecordFind: () => void;
  onClose: () => void;
  onInvestigateEntry: (entryId: string) => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

const SOURCES = [
  '',
  'Accounts Payable',
  'Cash Disbursements',
  'Sales',
  'Cash Receipts',
  'Payroll',
  'Expense Claims',
  'General',
  'Inventory',
  'Bank',
  'Treasury',
  'Property',
];

const recordPath = (r: Record<string, string>) => r.path || r.Path || Object.values(r)[0] || '';

export const UtilityDrawers: React.FC<Props> = ({
  dataset,
  mode,
  record,
  recordFind,
  onSelectRecord,
  onClearRecordFind,
  onClose,
  onInvestigateEntry,
}) => {
  // Ledger state
  const [q, setQ] = useState('');
  const [source, setSource] = useState('');
  const [sort, setSort] = useState('amount_desc');
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [items, setItems] = useState<LedgerEntry[]>([]);
  const [loadingLedger, setLoadingLedger] = useState(false);
  const [ledgerError, setLedgerError] = useState<string | null>(null);
  const ledgerSeqRef = useRef(0);

  // Records state
  const [recQuery, setRecQuery] = useState('');
  const [records, setRecords] = useState<Record<string, string>[]>([]);
  const [selectedPath, setSelectedPath] = useState('');
  const [recContent, setRecContent] = useState<{ path: string; text: string } | null>(null);
  const [recError, setRecError] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);
  const contentRef = useRef<HTMLPreElement | null>(null);

  const activePath =
    record ||
    (records.some((r) => recordPath(r) === selectedPath) ? selectedPath : records[0] ? recordPath(records[0]) : '');
  const findRx = useMemo(() => buildSearchRegex(recordFind), [recordFind]);

  const searchLedger = (newOffset = 0) => {
    const seq = ++ledgerSeqRef.current;
    setLoadingLedger(true);
    setLedgerError(null);
    api
      .searchLedger(dataset, { q, source, sort, limit: 35, offset: newOffset })
      .then((res) => {
        if (seq !== ledgerSeqRef.current) return;
        setItems(res.items);
        setTotal(res.total);
        setOffset(res.offset);
      })
      .catch((e: any) => {
        if (seq !== ledgerSeqRef.current) return;
        // Never leave the previous dataset's rows on screen.
        setItems([]);
        setTotal(0);
        setOffset(0);
        setLedgerError(e.message);
      })
      .finally(() => {
        if (seq === ledgerSeqRef.current) setLoadingLedger(false);
      });
  };

  useEffect(() => {
    if (!mode) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [mode, onClose]);

  // Source and sort apply as soon as they change; the text box applies on Search / Enter.
  useEffect(() => {
    if (mode === 'ledger') searchLedger(0);
  }, [mode, dataset, source, sort]);

  useEffect(() => {
    if (mode !== 'records') return;
    let active = true;
    setRecords([]);
    api
      .getRecords(dataset)
      .then((res) => {
        if (active) setRecords(res.records);
      })
      .catch((e: any) => {
        if (active) setRecError(e.message);
      });
    return () => {
      active = false;
    };
  }, [mode, dataset]);

  useEffect(() => {
    if (mode !== 'records' || !activePath) return;
    let active = true;
    setSelectedPath(activePath);
    setRecContent(null);
    setRecError(null);
    api
      .readRecordFile(dataset, activePath)
      .then((res) => {
        if (active) setRecContent({ path: res.path, text: res.text });
      })
      .catch((e) => {
        if (active) setRecError(e.message);
      });
    return () => {
      active = false;
    };
  }, [mode, dataset, activePath]);

  // Bring the open file into view in the list, and the first search match into view in the text.
  useEffect(() => {
    const list = listRef.current;
    const item = list?.querySelector<HTMLElement>('[aria-current="true"]');
    if (list && item) scrollWithin(list, item, 'auto');
  }, [mode, activePath, records.length]);

  useEffect(() => {
    const box = contentRef.current;
    if (!box || !recContent) return;
    const mark = findRx ? box.querySelector<HTMLElement>('[data-search-mark]') : null;
    if (mark) scrollWithin(box, mark, 'auto');
    else box.scrollTop = 0;
  }, [mode, recContent, findRx]);

  if (!mode) return null;

  const filteredRecords = records.filter(
    (r) => !recQuery.trim() || JSON.stringify(r).toLowerCase().includes(recQuery.toLowerCase()),
  );

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-stone-900/25 backdrop-blur-[1px] animate-fp-backdrop" onClick={onClose}>
      <div
        className="flex h-full w-full max-w-4xl flex-col border-l border-stone-200 bg-white shadow-2xl animate-fp-drawer-right"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between border-b border-stone-200 px-6 py-4">
          <div className="flex items-center gap-2.5">
            {mode === 'ledger' ? (
              <Database className="h-4 w-4 text-stone-700" />
            ) : (
              <BookOpen className="h-4 w-4 text-stone-700" />
            )}
            <div>
              <h2 className="text-base font-semibold text-stone-900">
                {mode === 'ledger' ? 'General Ledger Explorer' : 'Company Records (Free Downloads)'}
              </h2>
              <p className="text-sm text-stone-500">
                {mode === 'ledger'
                  ? 'Zero-cost DuckDB search across every journal entry. Click any row to investigate.'
                  : 'Policies, disclosures, delegations, authority matrix, access rights & board papers (0 metered units).'}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            aria-label="Close drawer"
            className="rounded-lg p-1.5 text-stone-500 transition hover:bg-stone-100 hover:text-stone-900"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Drawer Body */}
        {mode === 'ledger' ? (
          <div className="flex flex-1 flex-col overflow-hidden p-5">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                searchLedger(0);
              }}
              className="flex flex-wrap gap-2"
            >
              <div className="relative flex-1 min-w-[220px]">
                <Search className="pointer-events-none absolute top-2.5 left-3 h-3.5 w-3.5 text-stone-400" />
                <input
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="Search entry ID, memo, vendor, employee, doc number..."
                  className="w-full rounded-lg border border-stone-300 bg-white py-2 pr-3 pl-9 text-sm text-stone-900 placeholder-stone-400 focus:border-stone-900 focus:outline-none"
                />
              </div>
              <select
                value={source}
                onChange={(e) => setSource(e.target.value)}
                className="rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-700 focus:border-stone-900 focus:outline-none"
              >
                {SOURCES.map((s) => (
                  <option key={s} value={s}>
                    {s || 'All Sources'}
                  </option>
                ))}
              </select>
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value)}
                className="rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-700 focus:border-stone-900 focus:outline-none"
              >
                <option value="amount_desc">Largest first</option>
                <option value="date_desc">Newest first</option>
                <option value="date_asc">Oldest first</option>
              </select>
              <button
                type="submit"
                className="rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-stone-800"
              >
                Search
              </button>
            </form>

            <div className="mt-3 flex items-center justify-between text-sm text-stone-500">
              <span className="tabular-nums">{total.toLocaleString()} matching entries</span>
              <div className="flex items-center gap-1.5">
                <button
                  disabled={offset === 0 || loadingLedger}
                  onClick={() => searchLedger(Math.max(0, offset - 35))}
                  className="rounded border border-stone-200 p-1 hover:bg-stone-50 disabled:opacity-35"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <span className="font-mono text-sm tabular-nums">
                  {total ? `${offset + 1}–${Math.min(offset + 35, total)}` : '0'}
                </span>
                <button
                  disabled={offset + 35 >= total || loadingLedger}
                  onClick={() => searchLedger(offset + 35)}
                  className="rounded border border-stone-200 p-1 hover:bg-stone-50 disabled:opacity-35"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            <div className="mt-3 flex-1 overflow-auto rounded-lg border border-stone-200">
              <table className="w-full text-left text-sm">
                <thead className="sticky top-0 border-b border-stone-200 bg-stone-50 text-sm font-medium text-stone-500">
                  <tr>
                    <th className="px-3 py-2.5">Entry</th>
                    <th className="px-3 py-2.5">Date</th>
                    <th className="px-3 py-2.5">Memo</th>
                    <th className="px-3 py-2.5 text-right">Amount</th>
                    <th className="px-3 py-2.5 text-right">PBC</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {items.map((item) => (
                    <tr
                      key={item.entry_id}
                      onClick={() => {
                        onInvestigateEntry(item.entry_id);
                        onClose();
                      }}
                      className="cursor-pointer transition hover:bg-stone-50"
                    >
                      <td className="px-3 py-2.5 font-mono text-sm font-medium text-stone-900">
                        {item.entry_id}
                      </td>
                      <td className="px-3 py-2.5 font-mono text-sm text-stone-500 tabular-nums">
                        {item.posting_date}
                      </td>
                      <td className="max-w-xs truncate px-3 py-2.5 text-stone-700">
                        <span className="mr-1.5 rounded bg-stone-100 px-1.5 py-0.5 text-xs text-stone-600">
                          {item.source}
                        </span>
                        {item.memo}
                      </td>
                      <td className="px-3 py-2.5 text-right font-mono text-sm font-medium text-stone-900 tabular-nums">
                        {fmtMoney(item.total_debit)}
                      </td>
                      <td className="px-3 py-2.5 text-right">
                        {item.pbc_cached ? (
                          <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-sm font-medium text-emerald-700">
                            Available
                          </span>
                        ) : (
                          <span className="font-mono text-sm text-stone-500">1 unit</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!loadingLedger && items.length === 0 && (
                <div className={`py-10 text-center text-sm ${ledgerError ? 'text-rose-800' : 'text-stone-500'}`}>
                  {ledgerError || 'No entries match this search.'}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="grid flex-1 grid-cols-12 overflow-hidden">
            <div className="col-span-4 flex flex-col border-r border-stone-200 bg-stone-50/50 p-3 overflow-hidden">
              <input
                value={recQuery}
                onChange={(e) => setRecQuery(e.target.value)}
                placeholder="Filter policies, disclosures..."
                className="mb-2.5 w-full rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-sm focus:border-stone-900 focus:outline-none"
              />
              <div ref={listRef} className="flex-1 space-y-0.5 overflow-y-auto">
                {filteredRecords.map((r, i) => {
                  const path = recordPath(r);
                  const active = activePath === path;
                  return (
                    <button
                      key={i}
                      aria-current={active ? 'true' : undefined}
                      onClick={() => {
                        setSelectedPath(path);
                        onSelectRecord(path);
                      }}
                      className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm transition ${
                        active
                          ? 'bg-stone-900 font-medium text-white'
                          : 'text-stone-700 hover:bg-stone-200/60'
                      }`}
                    >
                      <FileText className="h-3.5 w-3.5 shrink-0 opacity-60" />
                      <span className="truncate font-mono text-sm">{path}</span>
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="col-span-8 flex flex-col overflow-hidden p-5">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-stone-200 pb-2.5">
                <span className="min-w-0 break-all font-mono text-sm font-medium text-stone-900">
                  {activePath || 'Select a record'}
                </span>
                <div className="flex shrink-0 items-center gap-2">
                  {recordFind && (
                    <button
                      type="button"
                      onClick={onClearRecordFind}
                      aria-label="Clear search highlight"
                      className="inline-flex max-w-[220px] items-center gap-1 rounded-full bg-sky-100 px-2.5 py-0.5 text-sm font-medium text-sky-900 hover:bg-sky-200"
                    >
                      <span className="truncate">Search: {recordFind}</span>
                      <X className="h-3 w-3 shrink-0" />
                    </button>
                  )}
                  <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-sm font-medium text-emerald-700">
                    Free record · 0 units
                  </span>
                </div>
              </div>
              <pre
                ref={contentRef}
                className="flex-1 overflow-auto rounded-lg border border-stone-200 bg-stone-50 p-4 font-mono text-sm leading-relaxed whitespace-pre-wrap text-stone-800"
              >
                {recError ? (
                  recError
                ) : recContent?.text ? (
                  <SearchMarks text={recContent.text} pattern={findRx} />
                ) : activePath && !recContent ? (
                  'Loading record...'
                ) : (
                  'Select a file from the left list.'
                )}
              </pre>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
