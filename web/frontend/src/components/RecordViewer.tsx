import { useEffect, useState } from 'react';
import { FileText, AlertOctagon, ExternalLink, Search } from 'lucide-react';
import { apiGet, type DatasetName } from '../api/client';

export interface ViewerTarget {
  kind: 'pbc_html' | 'pbc_pdf' | 'pbc_csv' | 'pbc_image' | 'record_html' | 'record_csv' | 'record_pdf' | 'ledger';
  id: string;
  label: string;
  query?: string;
  tick?: string;
  ledgerEntry?: Record<string, any>;
}

interface RecordViewerProps {
  dataset: DatasetName;
  target: ViewerTarget | null;
}

export function RecordViewer({ dataset, target }: RecordViewerProps) {
  const [csvData, setCsvData] = useState<any>(null);
  const [pdfExcerpt, setPdfExcerpt] = useState<any>(null);
  const [vlmData, setVlmData] = useState<any>(null);
  const [customQuery, setCustomQuery] = useState(target?.query || '');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setCustomQuery(target?.query || '');
    setCsvData(null);
    setPdfExcerpt(null);
    setVlmData(null);
    if (!target) return;

    const load = async () => {
      setLoading(true);
      try {
        if (target.kind === 'pbc_csv') {
          setCsvData(await apiGet(`/api/render/csv/${dataset}/${target.id}`));
        } else if (target.kind === 'record_csv') {
          setCsvData(await apiGet(`/api/render/record-csv/${dataset}/${target.id}`));
        } else if (target.kind === 'pbc_pdf') {
          const q = encodeURIComponent(target.query || '');
          setPdfExcerpt(await apiGet(`/api/render/pdf-excerpt/${dataset}/${target.id}?q=${q}`));
        } else if (target.kind === 'pbc_image') {
          setVlmData(await apiGet(`/api/render/image-vlm/${dataset}/${target.id}`));
        }
      } catch {
        // Keep graceful UI
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [dataset, target?.kind, target?.id, target?.query, target?.tick]);

  if (!target) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-8 text-center text-slate-400">
        <FileText className="mb-3 h-10 w-10 stroke-1" />
        <div className="text-sm font-semibold text-slate-600">Universal Original Record Viewer</div>
        <div className="mt-1 max-w-xs text-xs">
          Click any tickmark badge <span className="rounded bg-rose-700 px-1 py-0.5 font-mono text-[10px] text-white">T1</span> on the Proof Spine or any artifact in the left tree to inspect the verified primary source.
        </div>
      </div>
    );
  }

  const activeQ = customQuery || target.query || '';
  const tick = target.tick || 'T1';
  const htmlUrl =
    target.kind === 'pbc_html'
      ? `/api/render/html/${dataset}/${target.id}?q=${encodeURIComponent(activeQ)}&tick=${encodeURIComponent(tick)}`
      : target.kind === 'record_html'
        ? `/api/render/record-html/${dataset}/${target.id}?q=${encodeURIComponent(activeQ)}&tick=${encodeURIComponent(tick)}`
        : null;

  return (
    <div className="flex h-full flex-col bg-white">
      {/* Top Viewer Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-[#FAF9F6] px-3 py-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase text-amber-300">
              {target.kind.replace('_', ' ')}
            </span>
            <span className="truncate text-xs font-bold text-slate-900">{target.label}</span>
          </div>
          <div className="truncate font-mono text-[10px] text-slate-500">{target.id}</div>
        </div>

        {(target.kind === 'pbc_html' || target.kind === 'record_html') && (
          <div className="flex items-center gap-1.5">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-1.5 h-3 w-3 text-slate-400" />
              <input
                value={customQuery}
                onChange={(e) => setCustomQuery(e.target.value)}
                placeholder="Highlight verbatim text..."
                className="w-48 rounded border border-slate-300 bg-white py-1 pl-6 pr-2 text-xs focus:border-blue-600 focus:outline-none"
              />
            </div>
            {htmlUrl && (
              <a
                href={htmlUrl}
                target="_blank"
                rel="noreferrer"
                className="rounded border border-slate-200 bg-white p-1 text-slate-600 hover:text-slate-900"
                title="Open highlighted record in new tab"
              >
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
            )}
          </div>
        )}
      </div>

      {/* Viewer Body */}
      <div className="flex-1 overflow-auto bg-[#E9E9EC]">
        {htmlUrl && (
          <iframe
            key={htmlUrl}
            src={htmlUrl}
            sandbox="allow-scripts"
            title={target.label}
            className="h-full w-full border-0 bg-[#E9E9EC]"
          />
        )}

        {(target.kind === 'pbc_pdf' || target.kind === 'record_pdf') && (
          <div className="flex h-full flex-col">
            {pdfExcerpt && (
              <div className="border-b border-amber-300 bg-amber-50 px-3 py-2 text-xs">
                <div className="font-bold text-amber-900">
                  Pinned `pdftotext -layout` Verbatim Excerpt
                  {target.tick && (
                    <span className="ml-2 rounded bg-rose-700 px-1.5 py-0.5 font-mono text-[10px] text-white">
                      {target.tick}
                    </span>
                  )}
                </div>
                {pdfExcerpt.matched_lines?.length > 0 ? (
                  <pre className="mt-1 max-h-24 overflow-auto whitespace-pre-wrap rounded bg-white p-2 font-mono text-[11px] text-slate-800 ring-1 ring-amber-200">
                    {pdfExcerpt.matched_lines.join('\n')}
                  </pre>
                ) : (
                  <pre className="mt-1 max-h-24 overflow-auto whitespace-pre-wrap rounded bg-white p-2 font-mono text-[11px] text-slate-700 ring-1 ring-amber-200">
                    {(pdfExcerpt.full_text || '').slice(0, 500)}
                  </pre>
                )}
              </div>
            )}
            <iframe
              src={
                target.kind === 'pbc_pdf'
                  ? `/api/render/pdf/${dataset}/${target.id}`
                  : `/api/render/record-pdf/${dataset}/${target.id}`
              }
              title={target.label}
              className="flex-1 border-0 bg-white"
            />
          </div>
        )}

        {(target.kind === 'pbc_csv' || target.kind === 'record_csv') && (
          <div className="min-h-full bg-white p-4">
            {loading && <div className="text-xs text-slate-500">Loading structured CSV...</div>}
            {csvData && (
              <div className="space-y-3">
                {/* Banner metadata */}
                {csvData.banner_pairs?.length > 0 && (
                  <div className="flex flex-wrap gap-2 rounded-md border border-slate-200 bg-[#FAF9F6] p-2.5 text-xs">
                    {csvData.banner_pairs.map(([k, v]: [string, string], idx: number) => (
                      <div key={idx} className="rounded border border-slate-200 bg-white px-2 py-0.5">
                        <span className="font-semibold text-slate-500">{k}:</span>{' '}
                        <span className="font-mono text-slate-900">{v}</span>
                      </div>
                    ))}
                  </div>
                )}

                {/* Bold Crimson Forensic Callout for None recorded sentinel */}
                {csvData.is_empty_sentinel && (
                  <div className="flex items-start gap-2.5 rounded-lg border-2 border-rose-500 bg-rose-50 p-3.5 text-rose-900">
                    <AlertOctagon className="mt-0.5 h-5 w-5 shrink-0 text-rose-700" />
                    <div>
                      <div className="text-xs font-extrabold uppercase tracking-wider">
                        PROBATIVE EMPTY REGISTER — &quot;None recorded&quot;
                      </div>
                      <div className="mt-0.5 text-xs">
                        This client register returned the synthetic empty sentinel row (`None recorded,-,-,-,-`), proving the absence of a disclosure, stores receipt, or log entry.
                      </div>
                    </div>
                  </div>
                )}

                {/* Table */}
                {csvData.headers?.length > 0 && (
                  <div className="overflow-x-auto rounded border border-slate-200">
                    <table className="w-full border-collapse text-left text-xs">
                      <thead className="bg-slate-100 text-[11px] uppercase text-slate-600">
                        <tr>
                          {csvData.headers.map((h: string) => (
                            <th key={h} className="border-b border-slate-200 px-2.5 py-2 font-semibold">
                              {h}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                        {csvData.rows.map((r: Record<string, string>, ri: number) => {
                          const rowStr = Object.values(r).join(' ').toLowerCase();
                          const hl = activeQ && rowStr.includes(activeQ.toLowerCase());
                          return (
                            <tr key={ri} className={hl ? 'bg-yellow-100 font-semibold' : 'hover:bg-slate-50'}>
                              {csvData.headers.map((h: string) => (
                                <td key={h} className="px-2.5 py-1.5 text-slate-800">
                                  {r[h]}
                                </td>
                              ))}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {target.kind === 'pbc_image' && (
          <div className="min-h-full space-y-4 bg-white p-4">
            <img
              src={`/api/render/image/${dataset}/${target.id}`}
              alt={target.label}
              className="mx-auto max-h-[55vh] rounded border border-slate-200 shadow-sm"
            />
            {vlmData && (
              <div className="rounded-lg border border-slate-200 bg-[#FAF9F6] p-3 text-xs">
                <div className="font-bold text-slate-900">VLM Extracted Fields (SHA-256 Cached)</div>
                <pre className="mt-2 overflow-auto rounded bg-white p-2 font-mono text-[11px] text-slate-800">
                  {JSON.stringify(vlmData.vlm_fields, null, 2)}
                </pre>
              </div>
            )}
          </div>
        )}

        {target.kind === 'ledger' && target.ledgerEntry && (
          <div className="min-h-full bg-white p-5">
            <div className="rounded-lg border border-slate-200 bg-[#FAF9F6] p-4 text-xs">
              <div className="flex items-center justify-between border-b border-slate-200 pb-2">
                <span className="font-mono text-sm font-bold text-slate-900">
                  {target.ledgerEntry.entry_number}
                </span>
                <span className="font-mono text-sm font-bold text-slate-900">
                  USD {Number(target.ledgerEntry.gross_amount).toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </span>
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-2">
                <div>
                  <dt className="text-[10px] uppercase text-slate-500">Posting Date</dt>
                  <dd className="font-mono font-semibold">{target.ledgerEntry.posting_date}</dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase text-slate-500">Source / Doc</dt>
                  <dd className="font-mono font-semibold">
                    {target.ledgerEntry.source} · {target.ledgerEntry.document_number}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase text-slate-500">Preparer (Ledger)</dt>
                  <dd className="font-semibold">
                    {target.ledgerEntry.preparer} {target.ledgerEntry.preparer_id ? `(${target.ledgerEntry.preparer_id})` : ''}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase text-slate-500">Approver (Ledger)</dt>
                  <dd className="font-semibold">
                    {target.ledgerEntry.approver || '—'} {target.ledgerEntry.approver_id ? `(${target.ledgerEntry.approver_id})` : ''}
                  </dd>
                </div>
                <div className="col-span-2">
                  <dt className="text-[10px] uppercase text-slate-500">Memo</dt>
                  <dd className="mt-0.5 rounded bg-white p-2 font-mono text-slate-800 ring-1 ring-slate-200">
                    {target.ledgerEntry.memo}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase text-slate-500">Debit Accounts</dt>
                  <dd className="font-mono text-[11px]">{(target.ledgerEntry.dr_accounts || []).join(', ')}</dd>
                </div>
                <div>
                  <dt className="text-[10px] uppercase text-slate-500">Credit Accounts</dt>
                  <dd className="font-mono text-[11px]">{(target.ledgerEntry.cr_accounts || []).join(', ')}</dd>
                </div>
              </dl>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
