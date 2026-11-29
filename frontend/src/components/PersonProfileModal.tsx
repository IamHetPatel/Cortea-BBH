import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  ArrowUpRight,
  Building2,
  ExternalLink,
  FileText,
  GitBranch,
  KeyRound,
  Landmark,
  MapPin,
  ShieldAlert,
  User,
  Users,
  X,
} from 'lucide-react';
import { api } from '../api';
import type { DatasetName, PersonProfile } from '../types';
import { ProofSlotsCompact } from './ProofSlotsBar';

interface Props {
  dataset: DatasetName;
  personId: string | null;
  onClose: () => void;
  onInspectEntry?: (entryId: string, docId?: string | null) => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

export const PersonProfileModal: React.FC<Props> = ({ dataset, personId, onClose, onInspectEntry }) => {
  const [activePersonId, setActivePersonId] = useState<string | null>(personId);
  const [profile, setProfile] = useState<PersonProfile | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<'overview' | 'docs' | 'entries'>('overview');
  const [previewDocId, setPreviewDocId] = useState<string | null>(null);
  const [previewHtml, setPreviewHtml] = useState<string | null>(null);

  useEffect(() => {
    setActivePersonId(personId);
  }, [personId]);

  useEffect(() => {
    if (!activePersonId) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [activePersonId, onClose]);

  useEffect(() => {
    if (!activePersonId) {
      setProfile(null);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    setPreviewDocId(null);
    setPreviewHtml(null);
    setTab('overview');
    api
      .getPersonProfile(dataset, activePersonId)
      .then((res) => {
        if (!active) return;
        setProfile(res);
        if (res.extracted_profile?.personnel_doc_id) {
          setPreviewDocId(res.extracted_profile.personnel_doc_id);
        } else if (res.documents.length > 0) {
          setPreviewDocId(res.documents[0].document_id);
        }
      })
      .catch((e: any) => {
        if (active) setError(e.message || 'Failed to load person profile.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [dataset, activePersonId]);

  const previewDoc = profile?.documents.find((d) => d.document_id === previewDocId) ?? null;

  useEffect(() => {
    setPreviewHtml(null);
    if (!previewDoc) return;
    const ct = (previewDoc.content_type || '').toLowerCase();
    const isHtml = ct.includes('html') || /\.html?$/i.test(previewDoc.filename);
    if (!isHtml) return;
    let active = true;
    fetch(api.documentRawUrl(dataset, previewDoc.document_id), { credentials: 'include' })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((raw) => {
        if (!active) return;
        const sanitized = raw.replace(/<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>/gi, '');
        const style =
          '<style>html{font-size:11pt !important;}body{padding:20px 24px !important;background:#ffffff !important;color:#1c1917 !important;}</style>';
        setPreviewHtml(sanitized.includes('</head>') ? sanitized.replace('</head>', `${style}</head>`) : `${style}${sanitized}`);
      })
      .catch(() => {
        if (active) setPreviewHtml(null);
      });
    return () => {
      active = false;
    };
  }, [dataset, previewDoc?.document_id]);

  if (!activePersonId) return null;

  const staff = profile?.staff;
  const ext = profile?.extracted_profile;
  const hypotheses = (profile?.engine_context?.hypotheses || []).filter((h) => h.status !== 'dropped');
  const kgCollisions = profile?.engine_context?.kg_collisions || [];

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label={staff ? `Person profile: ${staff.name}` : 'Person profile'}
      className="fixed inset-0 z-[100] flex items-center justify-center bg-stone-900/45 p-3 backdrop-blur-[2px] sm:p-5"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-[1440px] flex-col overflow-hidden rounded-2xl border border-stone-200 bg-[#FAFAF9] shadow-2xl">
        {/* Top Full-Screen Header */}
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 bg-white px-6 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-stone-900 text-white">
                <User className="h-4 w-4" />
              </span>
              <h2 className="text-xl font-semibold tracking-tight text-stone-900">
                {staff?.name || activePersonId}
              </h2>
              {staff && (
                <>
                  <span className="rounded bg-stone-100 px-2 py-0.5 font-mono text-xs text-stone-600">
                    {staff.person_id}
                  </span>
                  {staff.employee_no && (
                    <span className="rounded bg-stone-100 px-2 py-0.5 font-mono text-xs text-stone-600">
                      #{staff.employee_no}
                    </span>
                  )}
                </>
              )}
            </div>
            {staff && (
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-stone-500">
                <span className="font-medium text-stone-700">{staff.title}</span>
                <span>·</span>
                <span className="inline-flex items-center gap-1">
                  <Building2 className="h-3 w-3" /> {staff.department}
                </span>
                {staff.site && (
                  <>
                    <span>·</span>
                    <span>{staff.site}</span>
                  </>
                )}
                {staff.manager_id && (
                  <>
                    <span>·</span>
                    <span>
                      Reports to{' '}
                      <button
                        type="button"
                        onClick={() => setActivePersonId(staff.manager_id)}
                        className="font-medium text-stone-800 underline decoration-stone-300 underline-offset-2 hover:text-stone-950"
                      >
                        {staff.manager_name || staff.manager_id}
                      </button>
                    </span>
                  </>
                )}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close person profile"
            className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 transition hover:border-stone-400 hover:text-stone-900"
          >
            <X className="h-4 w-4" /> Close
          </button>
        </header>

        {/* Main Scrollable / Split Content */}
        {loading ? (
          <div className="flex flex-1 items-center justify-center text-sm text-stone-500">
            Loading complete profile for {activePersonId}...
          </div>
        ) : error || !profile || !staff ? (
          <div className="flex flex-1 items-center justify-center p-8">
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-800">
              {error || 'Unable to load person profile.'}
            </div>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
            {/* Compact Key Facts Strip */}
            <div className="grid grid-cols-2 gap-3 border-b border-stone-200 bg-white/80 px-6 py-3 text-xs sm:grid-cols-4 lg:grid-cols-5">
              <div>
                <div className="text-[11px] text-stone-400">Approval Limit</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-stone-900">
                  {staff.approval_limit && staff.approval_limit !== '0' ? staff.approval_limit : '$0 (None)'}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-stone-400">Prepared Entries</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-stone-900 tabular-nums">
                  {staff.prepared_count} · {fmtMoney(staff.prepared_volume)}
                </div>
              </div>
              <div>
                <div className="text-[11px] text-stone-400">Approved Entries</div>
                <div className="mt-0.5 font-mono text-sm font-semibold text-stone-900 tabular-nums">
                  {staff.approved_count} · {fmtMoney(staff.approved_volume)}
                </div>
              </div>
              <div>
                <div className="flex items-center gap-1 text-[11px] text-stone-400">
                  <MapPin className="h-3 w-3" /> Home Address
                </div>
                {ext?.home_address ? (
                  <button
                    type="button"
                    onClick={() => {
                      if (ext.personnel_doc_id) {
                        setPreviewDocId(ext.personnel_doc_id);
                        setTab('docs');
                      }
                    }}
                    className="mt-0.5 block truncate text-left font-medium text-stone-900 underline decoration-stone-300 underline-offset-2 hover:text-stone-950"
                    title={`${ext.home_address} (${ext.personnel_filename || 'personnel file'})`}
                  >
                    {ext.home_address}
                  </button>
                ) : (
                  <div className="mt-0.5 text-stone-400">Not in held docs</div>
                )}
              </div>
              <div>
                <div className="flex items-center gap-1 text-[11px] text-stone-400">
                  <Landmark className="h-3 w-3" /> Linked Accounts
                </div>
                <div className="mt-0.5 truncate font-mono text-xs font-medium text-stone-800">
                  {profile.accounts.length > 0 ? profile.accounts.slice(0, 2).join(', ') : 'None held'}
                  {profile.accounts.length > 2 ? ` +${profile.accounts.length - 2}` : ''}
                </div>
              </div>
            </div>

            {/* Sub-Nav Tabs */}
            <div className="flex items-center gap-1 border-b border-stone-200 bg-stone-50 px-6 py-2 text-xs font-medium">
              {(
                [
                  ['overview', 'Overview & Controls'],
                  ['docs', `Held Documents (${profile.documents.length})`],
                  ['entries', `Ledger Activity (${profile.entries.length})`],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setTab(k)}
                  className={`rounded-md px-3 py-1.5 transition ${
                    tab === k ? 'bg-stone-900 text-white' : 'text-stone-600 hover:bg-stone-200/70 hover:text-stone-900'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {/* Tab Content */}
            {tab === 'overview' && (
              <div className="flex-1 overflow-y-auto p-6">
                <div className="mx-auto grid max-w-6xl grid-cols-1 gap-5 lg:grid-cols-2">
                  {/* Left: Authority, Access Rights, Disclosures & Delegations */}
                  <div className="space-y-4">
                    <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                      <h3 className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-stone-500 uppercase">
                        <KeyRound className="h-3.5 w-3.5" /> System Access Rights ({staff.access_rights.length})
                      </h3>
                      {staff.access_rights.length > 0 ? (
                        <div className="flex flex-wrap gap-1.5">
                          {staff.access_rights.map((r) => (
                            <span
                              key={r}
                              className="rounded-md border border-stone-200 bg-stone-50 px-2 py-0.5 font-mono text-[11px] text-stone-700"
                            >
                              {r}
                            </span>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-stone-400">No special system rights listed for this title.</p>
                      )}
                    </section>

                    <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                      <h3 className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                        Related-Party Disclosures ({staff.disclosures.length})
                      </h3>
                      {staff.disclosures.length > 0 ? (
                        <div className="divide-y divide-stone-100 text-xs">
                          {staff.disclosures.map((d, i) => (
                            <div key={i} className="py-2 first:pt-0 last:pb-0">
                              <div className="font-medium text-stone-900">{d.supplier}</div>
                              <div className="text-stone-500">
                                {d.nature} · Filed {d.filed_on}
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-stone-400">No conflict-of-interest disclosures on file.</p>
                      )}
                    </section>

                    <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                      <h3 className="text-xs font-semibold tracking-wide text-stone-500 uppercase">
                        Written Delegations ({profile.delegations.length})
                      </h3>
                      {profile.delegations.length > 0 ? (
                        <div className="divide-y divide-stone-100 text-xs">
                          {profile.delegations.map((dl, i) => (
                            <div key={i} className="py-2 first:pt-0 last:pb-0 space-y-0.5">
                              <div className="flex items-center justify-between gap-2">
                                <span className="font-medium text-stone-900">
                                  {dl.direction === 'received' ? `From ${dl.from}` : `To ${dl.to}`}
                                </span>
                                <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600">
                                  {dl.valid_from} → {dl.valid_to}
                                </span>
                              </div>
                              <div className="text-stone-500">{dl.scope}</div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-stone-400">No written delegations granted or received.</p>
                      )}
                    </section>

                    {staff.direct_reports.length > 0 && (
                      <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                        <h3 className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-stone-500 uppercase">
                          <Users className="h-3.5 w-3.5" /> Direct Reports ({staff.direct_reports.length})
                        </h3>
                        <div className="flex flex-wrap gap-1.5">
                          {staff.direct_reports.map((dr) => (
                            <button
                              key={dr.person_id}
                              type="button"
                              onClick={() => setActivePersonId(dr.person_id)}
                              className="rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1 text-left text-xs transition hover:border-stone-400 hover:bg-white"
                            >
                              <span className="font-medium text-stone-900">{dr.name}</span>
                              <span className="ml-1.5 text-[11px] text-stone-500">{dr.title}</span>
                            </button>
                          ))}
                        </div>
                      </section>
                    )}
                  </div>

                  {/* Right: Forensic Findings, KG Collisions & Key Held Documents */}
                  <div className="space-y-4">
                    <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
                      <h3 className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-stone-500 uppercase">
                        <ShieldAlert className="h-3.5 w-3.5" /> 5-Slot Proof Hypotheses ({hypotheses.length})
                      </h3>
                      {hypotheses.length > 0 ? (
                        <div className="space-y-2.5">
                          {hypotheses.slice(0, 5).map((h) => (
                            <div
                              key={h.id}
                              className="rounded-lg border border-stone-200 bg-stone-50/70 p-3 text-xs space-y-1.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-semibold text-stone-900">
                                  {h.act}
                                  {h.party ? ` · ${h.party}` : ''}
                                </span>
                                <ProofSlotsCompact slots={h.slots} vetoes={h.vetoes} status={h.status} />
                              </div>
                              <div className="font-mono text-[11px] text-stone-500">
                                {h.score_db > 0 ? '+' : ''}
                                {h.score_db.toFixed(1)} dB · {Math.round(h.probability * 100)}% ·{' '}
                                <span className="uppercase">{h.status}</span>
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-stone-400">No active 5-slot proof hypotheses for this person.</p>
                      )}
                    </section>

                    {kgCollisions.length > 0 && (
                      <section className="rounded-xl border border-rose-200 bg-rose-50/40 p-4 space-y-2.5">
                        <h3 className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-rose-900 uppercase">
                          <GitBranch className="h-3.5 w-3.5" /> Knowledge Graph Collisions ({kgCollisions.length})
                        </h3>
                        {kgCollisions.map((c, i) => (
                          <div key={i} className="rounded-lg border border-rose-200/70 bg-white p-2.5 text-xs space-y-1">
                            <div className="font-medium text-rose-950">
                              [{c.kind}] {c.key.label}
                            </div>
                            <p className="text-[11px] text-stone-700">{c.summary}</p>
                          </div>
                        ))}
                      </section>
                    )}

                    <section className="rounded-xl border border-stone-200 bg-white p-4 space-y-2.5">
                      <div className="flex items-center justify-between">
                        <h3 className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-stone-500 uppercase">
                          <FileText className="h-3.5 w-3.5" /> Held Documents Mentioning {staff.name} ({profile.documents.length})
                        </h3>
                        {profile.documents.length > 0 && (
                          <button
                            type="button"
                            onClick={() => setTab('docs')}
                            className="text-xs font-medium text-stone-900 underline decoration-stone-300 underline-offset-2"
                          >
                            Browse all
                          </button>
                        )}
                      </div>
                      {profile.documents.length > 0 ? (
                        <div className="divide-y divide-stone-100">
                          {profile.documents.slice(0, 8).map((d) => (
                            <button
                              key={d.document_id}
                              type="button"
                              onClick={() => {
                                setPreviewDocId(d.document_id);
                                setTab('docs');
                              }}
                              className="flex w-full items-center justify-between gap-2 py-2 text-left text-xs transition hover:bg-stone-50"
                            >
                              <div className="min-w-0">
                                <div className="flex items-center gap-1.5">
                                  <span className="truncate font-mono font-medium text-stone-900">{d.filename}</span>
                                  {d.is_personnel_file && (
                                    <span className="rounded bg-stone-900 px-1.5 py-0.2 font-sans text-[10px] font-medium text-white">
                                      Personnel File
                                    </span>
                                  )}
                                </div>
                                {d.red_flags.length > 0 && (
                                  <div className="truncate text-[11px] text-rose-700">{d.red_flags[0].label}</div>
                                )}
                              </div>
                              <ArrowUpRight className="h-3.5 w-3.5 shrink-0 text-stone-400" />
                            </button>
                          ))}
                        </div>
                      ) : (
                        <p className="text-xs text-stone-400">No cached PBC documents reference this person yet.</p>
                      )}
                    </section>
                  </div>
                </div>
              </div>
            )}

            {tab === 'docs' && (
              <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-12">
                <div className="overflow-y-auto border-r border-stone-200 bg-white lg:col-span-4">
                  {profile.documents.length === 0 ? (
                    <div className="p-8 text-center text-xs text-stone-500">
                      No cached PBC documents mention {staff.name} yet.
                    </div>
                  ) : (
                    <div className="divide-y divide-stone-100">
                      {profile.documents.map((d) => {
                        const active = previewDoc?.document_id === d.document_id;
                        return (
                          <button
                            key={d.document_id}
                            type="button"
                            onClick={() => setPreviewDocId(d.document_id)}
                            className={`flex w-full items-start justify-between gap-2 px-4 py-3 text-left transition ${
                              active ? 'bg-stone-100' : 'hover:bg-stone-50'
                            }`}
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span
                                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                                    d.red_flags.length > 0 ? 'bg-rose-600' : d.is_personnel_file ? 'bg-stone-900' : 'bg-stone-300'
                                  }`}
                                />
                                <span className="truncate font-mono text-xs font-medium text-stone-900">
                                  {d.filename}
                                </span>
                                {d.is_personnel_file && (
                                  <span className="shrink-0 rounded bg-stone-900 px-1.5 py-0.2 font-sans text-[9px] font-semibold uppercase text-white">
                                    HR
                                  </span>
                                )}
                              </div>
                              {d.red_flags.length > 0 ? (
                                <div className="mt-0.5 truncate pl-3 text-[11px] text-rose-700">
                                  {d.red_flags[0].label}
                                </div>
                              ) : (
                                <div className="mt-0.5 truncate pl-3 font-mono text-[11px] text-stone-400">
                                  {d.transaction_ids.slice(0, 2).join(', ') || d.content_type.split('/').pop()}
                                </div>
                              )}
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                <div className="flex min-h-0 flex-col bg-[#FAFAF9] p-4 lg:col-span-8">
                  {previewDoc ? (
                    <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-stone-200 bg-white">
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 px-4 py-2.5">
                        <div className="min-w-0">
                          <div className="truncate font-mono text-xs font-semibold text-stone-900">
                            {previewDoc.filename}
                          </div>
                          <div className="font-mono text-[11px] text-stone-400">
                            {previewDoc.document_id}
                            {previewDoc.transaction_ids.length > 0 && ` · ${previewDoc.transaction_ids[0]}`}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {onInspectEntry && previewDoc.transaction_ids[0] && (
                            <button
                              type="button"
                              onClick={() => {
                                onClose();
                                onInspectEntry(previewDoc.transaction_ids[0], previewDoc.document_id);
                              }}
                              className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-700 hover:border-stone-900 hover:text-stone-900"
                            >
                              Open in Inspect <ArrowUpRight className="h-3 w-3" />
                            </button>
                          )}
                          <a
                            href={api.documentRawUrl(dataset, previewDoc.document_id)}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-md border border-stone-200 p-1.5 text-stone-500 hover:border-stone-400 hover:text-stone-900"
                            title="Open raw file in new tab"
                          >
                            <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                        </div>
                      </div>
                      <div className="min-h-0 flex-1 overflow-auto">
                        {previewHtml ? (
                          <iframe
                            title={previewDoc.filename}
                            srcDoc={previewHtml}
                            sandbox="allow-same-origin"
                            className="h-full min-h-[420px] w-full bg-white"
                          />
                        ) : /\.(png|jpg|jpeg|webp)$/i.test(previewDoc.filename) ? (
                          <div className="flex h-full items-center justify-center p-4">
                            <img
                              src={api.documentRawUrl(dataset, previewDoc.document_id)}
                              alt={previewDoc.filename}
                              className="max-h-full object-contain"
                            />
                          </div>
                        ) : /\.pdf$/i.test(previewDoc.filename) ? (
                          <iframe
                            title={previewDoc.filename}
                            src={api.documentRawUrl(dataset, previewDoc.document_id)}
                            className="h-full min-h-[420px] w-full bg-white"
                          />
                        ) : (
                          <pre className="p-5 font-mono text-xs leading-relaxed whitespace-pre-wrap text-stone-800">
                            {previewDoc.text_preview || '(No extracted text available)'}
                          </pre>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-1 items-center justify-center text-xs text-stone-400">
                      Select a document to preview it.
                    </div>
                  )}
                </div>
              </div>
            )}

            {tab === 'entries' && (
              <div className="flex-1 overflow-y-auto p-6">
                <div className="mx-auto max-w-6xl overflow-hidden rounded-xl border border-stone-200 bg-white">
                  {profile.entries.length === 0 ? (
                    <div className="p-8 text-center text-xs text-stone-500">
                      No ledger entries prepared, approved, or mentioning {staff.name}.
                    </div>
                  ) : (
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-stone-200 bg-stone-50 text-[11px] font-semibold text-stone-500 uppercase">
                        <tr>
                          <th className="px-4 py-2.5">Entry</th>
                          <th className="px-3 py-2.5">Date</th>
                          <th className="px-3 py-2.5">Role</th>
                          <th className="px-3 py-2.5">Memo</th>
                          <th className="px-3 py-2.5 text-right">Amount</th>
                          <th className="px-4 py-2.5 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-stone-100">
                        {profile.entries.map((e) => (
                          <tr key={e.entry_id} className="hover:bg-stone-50/70">
                            <td className="px-4 py-2.5 font-mono font-medium text-stone-900">{e.entry_id}</td>
                            <td className="px-3 py-2.5 font-mono text-stone-500 tabular-nums">{e.posting_date}</td>
                            <td className="px-3 py-2.5">
                              {e.roles.map((r) => (
                                <span
                                  key={r}
                                  className={`mr-1 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                                    r === 'Self-approved'
                                      ? 'bg-rose-50 text-rose-800'
                                      : 'bg-stone-100 text-stone-700'
                                  }`}
                                >
                                  {r}
                                </span>
                              ))}
                            </td>
                            <td className="max-w-md truncate px-3 py-2.5 text-stone-700" title={e.memo}>
                              {e.memo}
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono font-medium text-stone-900 tabular-nums">
                              {fmtMoney(e.total_debit)}
                            </td>
                            <td className="px-4 py-2.5 text-right">
                              {e.pbc_cached && onInspectEntry ? (
                                <button
                                  type="button"
                                  onClick={() => {
                                    onClose();
                                    onInspectEntry(e.entry_id);
                                  }}
                                  className="inline-flex items-center gap-1 rounded-md border border-stone-300 bg-white px-2.5 py-1 text-[11px] font-medium text-stone-800 hover:border-stone-900"
                                >
                                  Inspect <ArrowUpRight className="h-3 w-3" />
                                </button>
                              ) : (
                                <span className="text-[11px] text-stone-400">Not pulled</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
};
