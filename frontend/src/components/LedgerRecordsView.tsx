import React, { useEffect, useState } from 'react';
import { BookOpen, ChevronLeft, ChevronRight, Database, FileText, Search } from 'lucide-react';
import { api } from '../api';
import type { DatasetName, LedgerEntry } from '../types';

interface Props {
  dataset: DatasetName;
  onInspectEntry: (entryId: string) => void;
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

export const LedgerRecordsView: React.FC<Props> = ({ dataset, onInspectEntry }) => {
  const [subTab, setSubTab] = useState<'ledger' | 'records'>('ledger');

  // Ledger state
  const [q, setQ] = useState('');
  const [source, setSource] = useState('');
  const [preparer, setPreparer] = useState('');
  const [minAmount, setMinAmount] = useState('');
  const [sort, setSort] = useState('amount_desc');
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [items, setItems] = useState<LedgerEntry[]>([]);
  const [loadingLedger, setLoadingLedger] = useState(false);

  // Records state
  const [recQuery, setRecQuery] = useState('');
  const [records, setRecords] = useState<Record<string, string>[]>([]);
  const [selectedRecPath, setSelectedRecPath] = useState('');
  const [recContent, setRecContent] = useState<{ path: string; text: string; kind: string } | null>(null);

  const runLedgerSearch = (newOffset = 0) => {
    setLoadingLedger(true);
    api
      .searchLedger(dataset, {
        q,
        source,
        preparer,
        min_amount: minAmount,
        sort,
        limit: 40,
        offset: newOffset,
      })
      .then((res) => {
        setItems(res.items);
        setTotal(res.total);
        setOffset(res.offset);
      })
      .finally(() => setLoadingLedger(false));
  };

  useEffect(() => {
    runLedgerSearch(0);
    api.getRecords(dataset).then((res) => {
      setRecords(res.records);
      const firstPath = res.records[0]?.path || res.records[0]?.Path || Object.values(res.records[0] || {})[0];
      if (firstPath) loadRecord(firstPath);
    });
  }, [dataset]);

  const loadRecord = (path: string) => {
    setSelectedRecPath(path);
    api.readRecordFile(dataset, path).then((res) => setRecContent(res));
  };

  const filteredRecords = records.filter((r) => {
    if (!recQuery.trim()) return true;
    return JSON.stringify(r).toLowerCase().includes(recQuery.toLowerCase());
  });

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <button
          onClick={() => setSubTab('ledger')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
            subTab === 'ledger'
              ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
              : 'bg-slate-900 text-slate-400 hover:text-slate-200'
          }`}
        >
          <Database className="h-3.5 w-3.5" /> 1M-Row Ledger Explorer (DuckDB)
        </button>
        <button
          onClick={() => setSubTab('records')}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
            subTab === 'records'
              ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
              : 'bg-slate-900 text-slate-400 hover:text-slate-200'
          }`}
        >
          <BookOpen className="h-3.5 w-3.5" /> Free Company Records ({records.length})
        </button>
      </div>

      {subTab === 'ledger' ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 space-y-3">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              runLedgerSearch(0);
            }}
            className="grid grid-cols-1 gap-2 md:grid-cols-6"
          >
            <div className="relative md:col-span-2">
              <Search className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-slate-500" />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Search memo, doc#, entry#, account..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pr-3 pl-8 text-xs text-white focus:border-cyan-500 focus:outline-none"
              />
            </div>
            <select
              value={source}
              onChange={(e) => setSource(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
            >
              {SOURCES.map((s) => (
                <option key={s} value={s}>
                  {s || 'All Sources'}
                </option>
              ))}
            </select>
            <input
              value={preparer}
              onChange={(e) => setPreparer(e.target.value)}
              placeholder="Preparer name/ID"
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
            <input
              value={minAmount}
              onChange={(e) => setMinAmount(e.target.value)}
              placeholder="Min $ amount"
              type="number"
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
            />
            <div className="flex gap-1.5">
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value)}
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200"
              >
                <option value="amount_desc">Amount ↓</option>
                <option value="date_desc">Date ↓</option>
                <option value="date_asc">Date ↑</option>
                <option value="amount_asc">Amount ↑</option>
              </select>
              <button
                type="submit"
                className="rounded-lg bg-cyan-500/20 px-3 py-1.5 text-xs font-semibold text-cyan-200 ring-1 ring-cyan-500/40 hover:bg-cyan-500/30"
              >
                Query
              </button>
            </div>
          </form>

          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Matching entries: <strong className="text-white">{total.toLocaleString()}</strong>
            </span>
            <div className="flex items-center gap-2">
              <button
                disabled={offset === 0 || loadingLedger}
                onClick={() => runLedgerSearch(Math.max(0, offset - 40))}
                className="rounded border border-slate-700 bg-slate-800 p-1 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </button>
              <span className="font-mono text-[11px]">
                {offset + 1}–{Math.min(offset + 40, total)}
              </span>
              <button
                disabled={offset + 40 >= total || loadingLedger}
                onClick={() => runLedgerSearch(offset + 40)}
                className="rounded border border-slate-700 bg-slate-800 p-1 disabled:opacity-40"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-[10px] text-slate-500 uppercase">
                <tr>
                  <th className="py-2 pr-3">Entry ID</th>
                  <th className="py-2 pr-3">Date</th>
                  <th className="py-2 pr-3">Source</th>
                  <th className="py-2 pr-3">Memo</th>
                  <th className="py-2 pr-3">Preparer / Approver</th>
                  <th className="py-2 pr-3 text-right">Amount</th>
                  <th className="py-2 text-right">PBC</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {items.map((item) => (
                  <tr
                    key={item.entry_id}
                    onClick={() => onInspectEntry(item.entry_id)}
                    className="cursor-pointer transition hover:bg-slate-800/50"
                  >
                    <td className="py-2 pr-3 font-mono font-semibold text-cyan-300">{item.entry_id}</td>
                    <td className="py-2 pr-3 font-mono text-[11px] text-slate-400">{item.posting_date}</td>
                    <td className="py-2 pr-3">
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                        {item.source}
                      </span>
                    </td>
                    <td className="max-w-xs truncate py-2 pr-3 text-slate-200">{item.memo}</td>
                    <td className="py-2 pr-3 text-[11px] text-slate-400">
                      {item.preparer}
                      {item.approver ? ` → ${item.approver}` : ''}
                    </td>
                    <td className="py-2 pr-3 text-right font-mono font-semibold text-emerald-300">
                      {fmtMoney(item.total_debit)}
                    </td>
                    <td className="py-2 text-right">
                      {item.pbc_cached ? (
                        <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                          cached
                        </span>
                      ) : (
                        <span className="font-mono text-[10px] text-slate-500">1u</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-3 lg:col-span-4">
            <input
              value={recQuery}
              onChange={(e) => setRecQuery(e.target.value)}
              placeholder="Filter policies, disclosures, delegations..."
              className="mb-2.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white focus:border-cyan-500 focus:outline-none"
            />
            <div className="max-h-[540px] space-y-1 overflow-y-auto pr-1">
              {filteredRecords.map((r, i) => {
                const path = r.path || r.Path || r.file || Object.values(r)[0] || '';
                const desc = r.description || r.title || r.category || '';
                const active = selectedRecPath === path;
                return (
                  <button
                    key={i}
                    onClick={() => loadRecord(path)}
                    className={`flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                      active
                        ? 'bg-cyan-500/20 text-cyan-100 ring-1 ring-cyan-500/40'
                        : 'text-slate-300 hover:bg-slate-800/70'
                    }`}
                  >
                    <FileText className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-500" />
                    <div className="min-w-0">
                      <div className="truncate font-mono text-[11px]">{path}</div>
                      {desc && <div className="truncate text-[10px] text-slate-400">{desc}</div>}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/90 p-4 lg:col-span-8">
            <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-2">
              <span className="font-mono text-xs font-semibold text-cyan-300">
                {recContent?.path || 'Select a company record'}
              </span>
              <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                FREE COMPANY RECORD (0 UNITS)
              </span>
            </div>
            <pre className="max-h-[540px] overflow-auto rounded-lg bg-slate-950 p-4 font-mono text-xs leading-relaxed whitespace-pre-wrap text-slate-200">
              {recContent?.text || 'Select a file from the left sidebar.'}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
};
