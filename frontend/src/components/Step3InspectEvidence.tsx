import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileCode2,
  FileText,
  GitBranch,
  Highlighter,
  Pin,
  Search,
  ShieldCheck,
  Sparkles,
  UserCheck,
  UserX,
  X,
} from 'lucide-react';
import { api } from '../api';
import { applyHtmlHighlights, buildHighlightedTextLines, groupByHighlight } from '../docHighlight';
import { buildSearchRegex } from '../searchTerms';
import type { DatasetName, EntryDetail, EvidenceCheck, Lead, PBCDocument, StaffMember } from '../types';
import { PersonProfileModal } from './PersonProfileModal';
import { ProofSlotsCompact, ProofSlotsInteractive } from './ProofSlotsBar';
import { SEARCH_MARK_CLASS, scrollWithin } from './SearchMarks';

export interface PersonAssessment {
  person_id: string;
  name: string;
  roleHint: string;
  status: 'unreviewed' | 'suspect' | 'innocent';
  note: string;
}

interface Props {
  dataset: DatasetName;
  entryId: string;
  selectedDocId?: string | null;
  /** File-search query to mark in the opened document (sky, separate from evidence highlights). */
  findQuery?: string | null;
  onClearFind?: () => void;
  activeLead: Lead | null;
  staffList: StaffMember[];
  pinnedDocIds: string[];
  citedTxIds: string[];
  batchEntryIds?: string[];
  unseenNewDocIds?: string[];
  unseenNewEntryIds?: string[];
  viewedDocIds?: string[];
  onMarkDocsUnseenNew?: (docIds: string[], entryIds: string[]) => void;
  onMarkDocViewed?: (docId: string) => void;
  onMarkEntryViewed?: (entryId: string) => void;
  assessments: Record<string, PersonAssessment>;
  onTogglePinDoc: (docId: string) => void;
  onAddCitedTx: (txId: string) => void;
  onUpdateAssessment: (personId: string, patch: PersonAssessment) => void;
  onSelectDoc?: (docId: string) => void;
  onSwitchEntry: (entryId: string, docId?: string | null) => void;
  onRequestEntry: (entryId: string) => void;
  onBackToLeads: () => void;
  onBackToStep2: () => void;
  onClearLead: (leadId: string, note: string) => void;
  onProceedToVerdict: () => void;
}

const fmtMoney = (n: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2 }).format(n || 0);

export const Step3InspectEvidence: React.FC<Props> = ({
  dataset,
  entryId,
  selectedDocId,
  findQuery,
  onClearFind,
  activeLead,
  staffList,
  pinnedDocIds,
  citedTxIds,
  batchEntryIds = [],
  unseenNewDocIds = [],
  unseenNewEntryIds = [],
  viewedDocIds = [],
  onMarkDocsUnseenNew,
  onMarkDocViewed,
  onMarkEntryViewed,
  assessments,
  onTogglePinDoc,
  onAddCitedTx,
  onUpdateAssessment,
  onSelectDoc,
  onSwitchEntry,
  onRequestEntry,
  onBackToLeads,
  onBackToStep2,
  onClearLead,
  onProceedToVerdict,
}) => {
  const [detail, setDetail] = useState<EntryDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedDoc, setSelectedDoc] = useState<PBCDocument | null>(null);
  const [viewMode, setViewMode] = useState<'original' | 'text'>('original');
  const [railTab, setRailTab] = useState<'docs' | 'people'>('docs');
  const [activeCheck, setActiveCheck] = useState<EvidenceCheck | null>(null);
  const [hoveredCheckDocId, setHoveredCheckDocId] = useState<string | null>(null);
  const [showLines, setShowLines] = useState(false);
  const [showEnginePanel, setShowEnginePanel] = useState(false);
  const [profilePersonId, setProfilePersonId] = useState<string | null>(null);
  const [analyzingDoc, setAnalyzingDoc] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);
  const [rawHtmlDoc, setRawHtmlDoc] = useState<string | null>(null);
  const [highlightsEnabled, setHighlightsEnabled] = useState(true);
  const [activeHitIdx, setActiveHitIdx] = useState(0);
  const [activeFindIdx, setActiveFindIdx] = useState(0);
  // The viewer follows the search match until the auditor steps through the evidence highlights instead.
  const [followEvidence, setFollowEvidence] = useState(false);
  const findRx = useMemo(() => buildSearchRegex(findQuery), [findQuery]);
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const textScrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setRawHtmlDoc(null);
    setActiveHitIdx(0);
    setAiError(null);
    if (!selectedDoc) return;
    const ct = (selectedDoc.content_type || '').toLowerCase();
    const isHtml = ct.includes('html') || /\.html?$/i.test(selectedDoc.filename);
    if (!isHtml) return;
    let active = true;
    fetch(api.documentRawUrl(dataset, selectedDoc.document_id), { credentials: 'include' })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((raw) => {
        if (!active) return;
        const sanitized = raw.replace(/<script\b[^<]*(?:(?!<\/script>)<[^<]*)*<\/script>/gi, '');
        const boostStyle =
          '<style>html{font-size:11.5pt !important;}body{padding:24px 28px !important;background:#ffffff !important;color:#1c1917 !important;}</style>';
        const injected = sanitized.includes('</head>')
          ? sanitized.replace('</head>', `${boostStyle}</head>`)
          : `${boostStyle}${sanitized}`;
        setRawHtmlDoc(injected);
      })
      .catch(() => {
        if (active) setRawHtmlDoc(null);
      });
    return () => {
      active = false;
    };
  }, [dataset, selectedDoc?.document_id]);

  const docHighlights = selectedDoc?.highlights || [];

  const htmlHighlightResult = useMemo(() => {
    if (!rawHtmlDoc) {
      return { html: null as string | null, hitCount: 0, hitReasons: [] as string[], findCount: 0 };
    }
    return applyHtmlHighlights(rawHtmlDoc, highlightsEnabled ? docHighlights : [], findRx);
  }, [rawHtmlDoc, docHighlights, highlightsEnabled, findRx]);

  const textHighlightResult = useMemo(() => {
    const rawText = selectedDoc?.parsed?.text || '';
    return buildHighlightedTextLines(rawText, highlightsEnabled ? docHighlights : [], findRx);
  }, [selectedDoc?.parsed?.text, docHighlights, highlightsEnabled, findRx]);

  const scrollIframeToHit = useCallback((idx: number) => {
    const iframe = iframeRef.current;
    const doc = iframe?.contentDocument;
    const win = iframe?.contentWindow;
    if (!doc || !win) return;
    doc.querySelectorAll('.fp-hl-active').forEach((el) => el.classList.remove('fp-hl-active'));
    const target = doc.querySelector(`[data-fp-hl-idx="${idx}"]`) as HTMLElement | null;
    if (target) {
      target.classList.add('fp-hl-active');
      const rect = target.getBoundingClientRect();
      const targetTop = win.scrollY + rect.top - win.innerHeight / 2 + rect.height / 2;
      win.scrollTo({ top: Math.max(0, targetTop), behavior: 'smooth' });
    }
  }, []);

  const scrollTextToHit = useCallback((idx: number) => {
    const box = textScrollRef.current;
    if (!box) return;
    const target = box.querySelector(`[data-fp-text-hit-idx="${idx}"]`) as HTMLElement | null;
    if (target) {
      const boxRect = box.getBoundingClientRect();
      const targetRect = target.getBoundingClientRect();
      const targetTop = box.scrollTop + (targetRect.top - boxRect.top) - box.clientHeight / 2 + targetRect.height / 2;
      box.scrollTo({ top: Math.max(0, targetTop), behavior: 'smooth' });
    }
  }, []);

  const selectedIsHtml = Boolean(
    selectedDoc &&
      ((selectedDoc.content_type || '').toLowerCase().includes('html') || /\.html?$/i.test(selectedDoc.filename)),
  );
  const selectedIsPdf = Boolean(
    selectedDoc &&
      ((selectedDoc.content_type || '').toLowerCase().includes('pdf') || /\.pdf$/i.test(selectedDoc.filename)),
  );
  const selectedIsImage = Boolean(
    selectedDoc &&
      ((selectedDoc.content_type || '').toLowerCase().startsWith('image/') ||
        /\.(png|jpg|jpeg|webp)$/i.test(selectedDoc.filename)),
  );
  const showingHtmlViewer = viewMode === 'original' && selectedIsHtml;
  const showingTextViewer = viewMode === 'text' || (!selectedIsHtml && !selectedIsPdf && !selectedIsImage);

  const activeHitCount = showingHtmlViewer
    ? htmlHighlightResult.hitCount
    : showingTextViewer
      ? textHighlightResult.hitCount
      : 0;
  const activeHitReasons = showingHtmlViewer
    ? htmlHighlightResult.hitReasons
    : showingTextViewer
      ? textHighlightResult.hitReasons
      : docHighlights.map((h) => h.reason);

  // HTML documents carry print-only headers that never show on screen, so only matches that actually rendered
  // count. They are known once the iframe has loaded.
  const [renderedFinds, setRenderedFinds] = useState<{ html: string; ids: string[] } | null>(null);
  const htmlFindIds =
    renderedFinds && renderedFinds.html === htmlHighlightResult.html ? renderedFinds.ids : [];
  const findCount = showingHtmlViewer
    ? htmlFindIds.length
    : showingTextViewer
      ? textHighlightResult.findCount
      : 0;
  const safeFindIdx = Math.min(activeFindIdx, Math.max(0, findCount - 1));
  const followingFind = findCount > 0 && !followEvidence;

  const scrollIframeToFind = useCallback((id: string) => {
    const doc = iframeRef.current?.contentDocument;
    const win = iframeRef.current?.contentWindow;
    const target = doc?.querySelector<HTMLElement>(`[data-fp-find-idx="${id}"]`);
    if (!doc || !win || !target) return;
    doc.querySelectorAll('.fp-find-active, .fp-hl-active').forEach((el) =>
      el.classList.remove('fp-find-active', 'fp-hl-active'),
    );
    target.classList.add('fp-find-active');
    const rect = target.getBoundingClientRect();
    const top = win.scrollY + rect.top - win.innerHeight / 2 + rect.height / 2;
    win.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
  }, []);

  const htmlFindId = htmlFindIds[safeFindIdx];
  const scrollToFind = useCallback(() => {
    if (showingHtmlViewer) {
      if (htmlFindId !== undefined) scrollIframeToFind(htmlFindId);
      return;
    }
    const box = textScrollRef.current;
    const target = box?.querySelector<HTMLElement>(`[data-fp-find-idx="${safeFindIdx}"]`);
    if (box && target) scrollWithin(box, target);
  }, [showingHtmlViewer, htmlFindId, safeFindIdx, scrollIframeToFind]);

  useEffect(() => {
    setActiveFindIdx(0);
    setFollowEvidence(false);
  }, [selectedDoc?.document_id, findQuery]);

  useEffect(() => {
    if (!followingFind) return;
    const t = window.setTimeout(scrollToFind, 40);
    return () => window.clearTimeout(t);
  }, [followingFind, findCount, loading, selectedDoc?.document_id, findQuery, scrollToFind]);

  // A PDF or image original cannot be marked, so open its text when the match is in the content.
  const forcedTextViewRef = useRef(false);
  useEffect(() => {
    const unmarkableMatch = (selectedIsPdf || selectedIsImage) && textHighlightResult.findCount > 0;
    if (unmarkableMatch) {
      forcedTextViewRef.current = true;
      setViewMode('text');
    }
  }, [selectedDoc?.document_id, findQuery]);

  // ...and go back to originals once the auditor moves to another document.
  useEffect(() => {
    return () => {
      if (forcedTextViewRef.current) {
        forcedTextViewRef.current = false;
        setViewMode('original');
      }
    };
  }, [selectedDoc?.document_id]);

  useEffect(() => {
    if (followingFind || !highlightsEnabled || activeHitCount === 0) return;
    const safeIdx = Math.min(activeHitIdx, activeHitCount - 1);
    if (showingHtmlViewer) {
      scrollIframeToHit(safeIdx);
    } else if (showingTextViewer) {
      const t = window.setTimeout(() => scrollTextToHit(safeIdx), 40);
      return () => window.clearTimeout(t);
    }
  }, [
    followingFind,
    activeHitIdx,
    activeHitCount,
    highlightsEnabled,
    showingHtmlViewer,
    showingTextViewer,
    selectedDoc?.document_id,
    scrollIframeToHit,
    scrollTextToHit,
  ]);

  const handleAnalyzeDocAI = async (doc: PBCDocument) => {
    setAnalyzingDoc(true);
    setAiError(null);
    try {
      const res = await api.analyzeDocumentAI(dataset, doc.document_id, true);
      setDetail((prev) => {
        if (!prev) return prev;
        const docs = prev.documents.map((d) =>
          d.document_id === doc.document_id ? { ...d, parsed: res.parsed } : d,
        );
        return { ...prev, documents: docs };
      });
      setSelectedDoc((prev) =>
        prev && prev.document_id === doc.document_id ? { ...prev, parsed: res.parsed } : prev,
      );
    } catch (e: any) {
      setAiError(e.message);
    } finally {
      setAnalyzingDoc(false);
    }
  };

  const staffMap = useMemo(() => {
    const m: Record<string, StaffMember> = {};
    staffList.forEach((s) => {
      m[s.person_id] = s;
    });
    return m;
  }, [staffList]);

  const unseenNewDocSet = useMemo(() => new Set(unseenNewDocIds), [unseenNewDocIds]);
  const unseenNewEntrySet = useMemo(() => new Set(unseenNewEntryIds), [unseenNewEntryIds]);
  const viewedDocSet = useMemo(() => new Set(viewedDocIds), [viewedDocIds]);
  const selectedDocIdRef = useRef<string | null>(null);
  selectedDocIdRef.current = selectedDoc?.document_id ?? null;

  const docSignalScore = (d: PBCDocument) => {
    const flags = d.red_flags?.length || 0;
    const hls = d.highlights?.length || 0;
    return flags * 10 + hls;
  };

  const handleSelectDocument = useCallback(
    (doc: PBCDocument) => {
      const prevId = selectedDocIdRef.current;
      if (prevId && prevId !== doc.document_id) {
        onMarkDocViewed?.(prevId);
      }
      setSelectedDoc(doc);
      onSelectDoc?.(doc.document_id);
    },
    [onMarkDocViewed, onSelectDoc],
  );

  // When leaving this entry (unmount or switching entry), mark the currently open doc as viewed
  useEffect(() => {
    return () => {
      if (selectedDocIdRef.current) {
        onMarkDocViewed?.(selectedDocIdRef.current);
      }
    };
  }, [entryId, onMarkDocViewed]);

  useEffect(() => {
    if (!entryId) {
      setDetail(null);
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setError(null);
    setActiveCheck(null);
    api
      .getEntryDetail(dataset, entryId)
      .then((res) => {
        if (!active) return;
        setDetail(res);
        onAddCitedTx(res.entry.entry_id);

        // If this entry was just opened/fetched from Step 2, ensure its unviewed docs are marked New
        const entryIsNewlyFetched = unseenNewEntrySet.has(entryId);
        const effectiveNewIds = new Set(unseenNewDocIds);
        if (entryIsNewlyFetched) {
          const freshUnviewed = res.documents
            .filter((d) => !viewedDocSet.has(d.document_id) && !effectiveNewIds.has(d.document_id))
            .map((d) => d.document_id);
          if (freshUnviewed.length > 0) {
            freshUnviewed.forEach((id) => effectiveNewIds.add(id));
            onMarkDocsUnseenNew?.(freshUnviewed, []);
          }
          onMarkEntryViewed?.(entryId);
        }

        const sorted = [...res.documents].sort((a, b) => {
          const aNew = effectiveNewIds.has(a.document_id) ? 1 : 0;
          const bNew = effectiveNewIds.has(b.document_id) ? 1 : 0;
          if (bNew !== aNew) return bNew - aNew;
          return docSignalScore(b) - docSignalScore(a);
        });
        const fromUrl = selectedDocId ? res.documents.find((d) => d.document_id === selectedDocId) : null;
        setSelectedDoc(fromUrl || sorted[0] || null);
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [dataset, entryId]);

  useEffect(() => {
    if (!detail) return;
    if (selectedDocId) {
      const found = detail.documents.find((d) => d.document_id === selectedDocId);
      if (found) setSelectedDoc(found);
    } else if (detail.documents.length > 0 && !selectedDoc) {
      const sorted = [...detail.documents].sort((a, b) => (b.red_flags?.length || 0) - (a.red_flags?.length || 0));
      setSelectedDoc(sorted[0] || null);
    }
  }, [selectedDocId, detail]);

  const involvedPeople = useMemo(() => {
    if (!detail) return [];
    const attrMap: Record<string, NonNullable<EntryDetail['person_attributions']>[number]> = {};
    (detail.person_attributions || []).forEach((a) => {
      attrMap[a.person_id] = a;
    });

    const people = new Map<string, { person_id: string; name: string; roleHint: string }>();
    const add = (pid: string | undefined, fallbackName: string, roleHint: string) => {
      if (!pid || !pid.startsWith('p-')) return;
      const st = staffMap[pid];
      const attr = attrMap[pid];
      const existing = people.get(pid);
      if (existing) {
        if (!existing.roleHint.includes(roleHint)) existing.roleHint += `, ${roleHint}`;
        return;
      }
      const displayName = st?.name || attr?.name || fallbackName || pid;
      const title = st?.title || attr?.title || '';
      people.set(pid, {
        person_id: pid,
        name: displayName,
        roleHint: title ? `${title} · ${roleHint}` : roleHint,
      });
    };

    if (detail.entry.preparer_id) add(detail.entry.preparer_id, detail.entry.preparer, 'Preparer');
    if (detail.entry.approver_id) add(detail.entry.approver_id, detail.entry.approver, 'Approver');
    detail.smoking_guns.forEach((sg) => {
      if (sg.linked_person) add(sg.linked_person.person_id, sg.linked_person.name, 'Evidence link');
    });
    detail.documents.forEach((d) => {
      (d.person_ids || []).forEach((pid) => add(pid, pid, 'In documents'));
    });

    // Put attributed strong suspects / suspects first
    const rank = (pid: string) => {
      const attr = detail.person_attributions?.find((a) => a.person_id === pid);
      if (!attr) return 3;
      if (attr.classification === 'strong_suspect') return 0;
      if (attr.classification === 'suspect') return 1;
      if (attr.classification === 'investigate') return 2;
      return 4;
    };

    return Array.from(people.values())
      .sort((a, b) => rank(a.person_id) - rank(b.person_id))
      .slice(0, 8);
  }, [detail, staffMap]);

  const sortedDocuments = useMemo(() => {
    if (!detail) return [];
    return [...detail.documents].sort((a, b) => {
      const aNew = unseenNewDocSet.has(a.document_id) ? 1 : 0;
      const bNew = unseenNewDocSet.has(b.document_id) ? 1 : 0;
      if (bNew !== aNew) return bNew - aNew;
      return docSignalScore(b) - docSignalScore(a);
    });
  }, [detail, unseenNewDocSet]);

  const newDocsInEntry = useMemo(
    () => sortedDocuments.filter((d) => unseenNewDocSet.has(d.document_id)),
    [sortedDocuments, unseenNewDocSet],
  );

  const renderViewer = (doc: PBCDocument) => {
    const rawUrl = api.documentRawUrl(dataset, doc.document_id);
    const ct = (doc.content_type || '').toLowerCase();
    const isImage = ct.startsWith('image/') || /\.(png|jpg|jpeg|webp)$/i.test(doc.filename);
    const isPdf = ct.includes('pdf') || /\.pdf$/i.test(doc.filename);
    const isHtml = ct.includes('html') || /\.html?$/i.test(doc.filename);

    if (viewMode === 'original' && (isHtml || isPdf || isImage)) {
      if (isImage) {
        return (
          <div className="flex min-h-[520px] items-center justify-center rounded-lg border border-stone-200 bg-stone-50 p-4">
            <img src={rawUrl} alt={doc.filename} className="max-h-[580px] rounded shadow-xs object-contain" />
          </div>
        );
      }
      if (isHtml) {
        return htmlHighlightResult.html ? (
          <iframe
            ref={iframeRef}
            title={doc.filename}
            srcDoc={htmlHighlightResult.html}
            sandbox="allow-same-origin"
            onLoad={() => {
              const marks = iframeRef.current?.contentDocument?.querySelectorAll('[data-fp-find-idx]');
              const ids = Array.from(
                new Set(
                  Array.from(marks || [])
                    .filter((el) => el.getClientRects().length > 0)
                    .map((el) => el.getAttribute('data-fp-find-idx') as string),
                ),
              );
              setRenderedFinds({ html: htmlHighlightResult.html as string, ids });
              if (ids.length > 0 && !followEvidence) {
                scrollIframeToFind(ids[Math.min(activeFindIdx, ids.length - 1)]);
              } else if (highlightsEnabled && htmlHighlightResult.hitCount > 0) {
                scrollIframeToHit(Math.min(activeHitIdx, htmlHighlightResult.hitCount - 1));
              }
            }}
            className="h-[580px] w-full rounded-lg border border-stone-200 bg-white"
          />
        ) : (
          <div className="flex h-[580px] items-center justify-center rounded-lg border border-stone-200 bg-stone-50 text-sm text-stone-500">
            Loading document...
          </div>
        );
      }
      return (
        <iframe
          title={doc.filename}
          src={rawUrl}
          className="h-[580px] w-full rounded-lg border border-stone-200 bg-white"
        />
      );
    }

    if (!doc.parsed?.text) {
      return (
        <pre className="h-[580px] overflow-auto rounded-lg border border-stone-200 bg-stone-50 p-5 font-mono text-xs leading-relaxed whitespace-pre-wrap text-stone-800">
          (No extracted text available)
        </pre>
      );
    }

    return (
      <div
        ref={textScrollRef}
        className="h-[580px] overflow-auto rounded-lg border border-stone-200 bg-stone-50/60 font-mono text-xs leading-relaxed text-stone-800"
      >
        <div className="divide-y divide-stone-100/80 py-2">
          {textHighlightResult.lines.map((line) => {
            const isActiveHit =
              highlightsEnabled && line.hitIndex !== null && line.hitIndex === Math.min(activeHitIdx, Math.max(0, textHighlightResult.hitCount - 1));
            const rowBg =
              line.severity === 'fraud'
                ? 'bg-rose-50/95 border-l-[3px] border-l-rose-600'
                : line.severity === 'caution'
                  ? 'bg-amber-50/90 border-l-[3px] border-l-amber-500'
                  : line.severity === 'cleared'
                    ? 'bg-emerald-50/90 border-l-[3px] border-l-emerald-600'
                    : 'border-l-[3px] border-l-transparent';

            return (
              <div
                key={line.lineNo}
                data-fp-text-hit-idx={line.hitIndex !== null ? line.hitIndex : undefined}
                title={line.reason || undefined}
                className={`flex items-start gap-3 px-3 py-0.5 transition ${rowBg} ${
                  isActiveHit ? 'ring-1 ring-inset ring-stone-900/70' : ''
                }`}
              >
                <span className="w-8 shrink-0 select-none text-right text-[11px] text-stone-400 tabular-nums">
                  {line.lineNo}
                </span>
                <div className="min-w-0 flex-1 whitespace-pre-wrap break-words">
                  {groupByHighlight(line.segments).map((group, gi) => {
                    const parts = group.map((seg, si) =>
                      seg.find !== undefined ? (
                        <mark
                          key={si}
                          data-fp-find-idx={seg.find}
                          className={`${SEARCH_MARK_CLASS} ${
                            seg.find === safeFindIdx && followingFind ? 'ring-2 ring-sky-700' : ''
                          }`}
                        >
                          {seg.text}
                        </mark>
                      ) : (
                        <React.Fragment key={si}>{seg.text}</React.Fragment>
                      ),
                    );
                    const highlight = group[0].highlight;
                    return highlight ? (
                      <mark
                        key={gi}
                        title={highlight.reason}
                        className={`rounded px-1 py-0.5 font-semibold cursor-help ${
                          highlight.severity === 'fraud'
                            ? 'bg-rose-200/80 text-rose-950'
                            : highlight.severity === 'caution'
                              ? 'bg-amber-200/80 text-amber-950'
                              : 'bg-emerald-200/80 text-emerald-950'
                        }`}
                      >
                        {parts}
                      </mark>
                    ) : (
                      <React.Fragment key={gi}>{parts}</React.Fragment>
                    );
                  })}
                  {line.reason && (
                    <span
                      className={`ml-2 inline-block rounded px-1.5 py-0.2 font-sans text-[10px] font-medium align-middle ${
                        line.severity === 'fraud'
                          ? 'bg-rose-100 text-rose-800'
                          : line.severity === 'caution'
                            ? 'bg-amber-100 text-amber-900'
                            : 'bg-emerald-100 text-emerald-800'
                      }`}
                    >
                      {line.reason}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  };

  if (loading) {
    return <div className="py-20 text-center text-sm text-stone-500">Loading evidence for {entryId}...</div>;
  }

  if (error || !detail) {
    return (
      <div className="mx-auto mt-10 max-w-lg rounded-xl border border-stone-200 bg-white p-8 text-center">
        <p className="text-sm text-stone-700">{error || 'Select a lead and request documents first.'}</p>
        <button
          onClick={onBackToStep2}
          className="mt-4 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white"
        >
          Back to Request Gate
        </button>
      </div>
    );
  }

  const verdict = detail.evidence_verdict;
  const entryBelongsToLead = Boolean(
    activeLead &&
      [...activeLead.all_transaction_ids, ...activeLead.recommended_pbc_ids].includes(detail.entry.entry_id),
  );
  const strongSuspectCount = (detail.person_attributions || []).filter(
    (a) => a.classification === 'strong_suspect' || a.classification === 'suspect',
  ).length;

  const handleCheckClick = (chk: EvidenceCheck) => {
    setActiveCheck((prev) => (prev?.code === chk.code ? null : chk));
    if (chk.document_id) {
      const doc = detail.documents.find((d) => d.document_id === chk.document_id);
      if (doc) {
        setSelectedDoc(doc);
        onSelectDoc?.(doc.document_id);
      }
    }
  };

  const handleProceedToVerdict = () => {
    onAddCitedTx(detail.entry.entry_id);

    const alreadySuspect = Object.values(assessments).some((a) => a.status === 'suspect');
    if (!alreadySuspect) {
      const topAttr =
        (detail.person_attributions || []).find((a) => a.classification === 'strong_suspect') ||
        (detail.person_attributions || []).find((a) => a.classification === 'suspect') ||
        (detail.person_attributions || []).find((a) => a.classification !== 'keyer_only');
      if (topAttr) {
        onUpdateAssessment(topAttr.person_id, {
          person_id: topAttr.person_id,
          name: topAttr.name,
          roleHint: topAttr.title || topAttr.ledger_roles?.[0] || 'Suspect',
          status: 'suspect',
          note: topAttr.benefit?.[0] || topAttr.knowledge?.[0] || 'Auto-selected top attributed suspect.',
        });
      } else if (involvedPeople.length > 0) {
        const fallback = involvedPeople[0];
        onUpdateAssessment(fallback.person_id, {
          person_id: fallback.person_id,
          name: fallback.name,
          roleHint: fallback.roleHint,
          status: 'suspect',
          note: 'Auto-selected from inspected ledger entry.',
        });
      }
    }

    if (pinnedDocIds.length === 0 && detail.documents.length > 0) {
      const sortedDocs = [...detail.documents].sort(
        (a, b) => (b.red_flags?.length || 0) - (a.red_flags?.length || 0),
      );
      sortedDocs.slice(0, 15).forEach((d) => onTogglePinDoc(d.document_id));
    }

    onProceedToVerdict();
  };

  return (
    <div className="mx-auto max-w-[1360px] space-y-4">
      {/* Compact Entry Header + Contextual Primary Action */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-wrap items-baseline gap-2.5">
          <button
            type="button"
            onClick={onBackToLeads}
            className="inline-flex items-center gap-1 text-xs font-medium text-stone-500 hover:text-stone-900"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Leads
          </button>
          <span className="text-stone-300">/</span>
          <h1 className="font-mono text-lg font-semibold text-stone-900">{detail.entry.entry_id}</h1>
          <span className="font-mono text-sm font-semibold text-stone-700 tabular-nums">
            {fmtMoney(detail.entry.total_debit)}
          </span>
          <span className="truncate text-xs text-stone-500">
            {detail.entry.posting_date} · {detail.entry.source} · {detail.entry.memo}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onBackToStep2}
            className="rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-600 transition hover:border-stone-400 hover:text-stone-900"
          >
            Request another
          </button>

          {verdict?.status === 'likely_not_fraud' && activeLead && entryBelongsToLead ? (
            <button
              type="button"
              onClick={() => onClearLead(activeLead.lead_id, verdict.summary)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-800 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-emerald-900"
            >
              <ShieldCheck className="h-3.5 w-3.5" /> Clear Lead (Not Fraud)
            </button>
          ) : (
            <button
              type="button"
              onClick={handleProceedToVerdict}
              className="inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-stone-800"
            >
              Draft Verdict
              {pinnedDocIds.length > 0 && (
                <span className="rounded bg-white/15 px-1.5 py-0.5 font-mono text-[11px]">
                  {pinnedDocIds.length} pinned
                </span>
              )}
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Compact Entry Switcher when 2–3 entries were selected & loaded together */}
      {batchEntryIds.length > 1 && (
        <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs">
          <span className="mr-1 font-medium text-stone-500">Loaded entries ({batchEntryIds.length}):</span>
          {batchEntryIds.map((eid) => {
            const isCurrent = eid === detail.entry.entry_id;
            const isNewEntry = unseenNewEntrySet.has(eid);
            return (
              <button
                key={eid}
                type="button"
                onClick={() => {
                  if (!isCurrent) onSwitchEntry(eid);
                }}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-medium transition ${
                  isCurrent
                    ? 'border-stone-900 bg-stone-900 text-white'
                    : 'border-stone-200 bg-stone-50 text-stone-700 hover:border-stone-400 hover:bg-white'
                }`}
              >
                <span>{eid}</span>
                {isNewEntry && !isCurrent && (
                  <span className="rounded bg-emerald-600 px-1 py-0.2 font-sans text-[9px] font-semibold uppercase tracking-wide text-white">
                    New
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}

      {/* Slim Glass-Box Verdict Strip with Interactive Check Pills (Zero Card Grid Clutter!) */}
      {verdict && verdict.status !== 'no_documents' && (
        <section
          className={`rounded-xl border px-4 py-3.5 space-y-2.5 ${
            verdict.status === 'fraud_indicated'
              ? 'border-rose-200 bg-rose-50/70'
              : verdict.status === 'likely_not_fraud'
                ? 'border-emerald-200 bg-emerald-50/70'
                : 'border-amber-200 bg-amber-50/60'
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-2.5 min-w-0 flex-1">
              {verdict.status === 'fraud_indicated' ? (
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" />
              ) : verdict.status === 'likely_not_fraud' ? (
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" />
              ) : (
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
              )}
              <div className="min-w-0">
                <h2
                  className={`text-sm font-semibold ${
                    verdict.status === 'fraud_indicated'
                      ? 'text-rose-950'
                      : verdict.status === 'likely_not_fraud'
                        ? 'text-emerald-950'
                        : 'text-amber-950'
                  }`}
                >
                  {verdict.headline}
                </h2>
                <p className="mt-0.5 text-xs leading-relaxed text-stone-700">{verdict.summary}</p>
              </div>
            </div>
          </div>

          {verdict.checks.length > 0 && (
            <div className="space-y-2">
              <div className="flex flex-wrap gap-1.5">
                {verdict.checks.map((chk, idx) => {
                  const isActive = activeCheck?.code === chk.code;
                  return (
                    <button
                      key={chk.code}
                      type="button"
                      onClick={() => handleCheckClick(chk)}
                      onMouseEnter={() => setHoveredCheckDocId(chk.document_id || null)}
                      onMouseLeave={() => setHoveredCheckDocId(null)}
                      title={chk.detail}
                      style={{ animationDelay: `${idx * 90}ms` }}
                      className={`relative inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                        chk.status === 'fail'
                          ? `fp-stamp-land ${
                              isActive
                                ? 'border-rose-700 bg-rose-700 text-white'
                                : 'border-rose-200 bg-white text-rose-800 hover:border-rose-400'
                            }`
                          : chk.status === 'pass'
                            ? isActive
                              ? 'border-emerald-700 bg-emerald-700 text-white'
                              : 'border-emerald-200 bg-white text-emerald-800 hover:border-emerald-400'
                            : isActive
                              ? 'border-amber-700 bg-amber-700 text-white'
                              : 'border-amber-200 bg-white text-amber-900 hover:border-amber-400'
                      }`}
                    >
                      {chk.status === 'fail' ? (
                        <span className="relative inline-flex items-center justify-center">
                          <span
                            aria-hidden="true"
                            className="pointer-events-none absolute inset-0 rounded-full border border-rose-500 fp-discrepancy-ring"
                            style={{ animationDelay: `${idx * 90}ms` }}
                          />
                          <AlertCircle className="h-3 w-3 shrink-0" />
                        </span>
                      ) : chk.status === 'pass' ? (
                        <svg viewBox="0 0 14 14" className="h-3.5 w-3.5 shrink-0" fill="none" aria-hidden="true">
                          <path
                            d="M2.5 7.5L5.5 10.5L11.5 3.5"
                            stroke="currentColor"
                            strokeWidth="1.8"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            className="fp-check-tick"
                            style={{ animationDelay: `${idx * 90}ms` }}
                          />
                        </svg>
                      ) : (
                        <AlertTriangle className="h-3 w-3 shrink-0" />
                      )}
                      <span>{chk.label}</span>
                    </button>
                  );
                })}
              </div>

              {activeCheck && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-stone-200/80 bg-white/90 px-3 py-2 text-xs text-stone-700">
                  <span>
                    <strong className="text-stone-900">{activeCheck.label}:</strong> {activeCheck.detail}
                  </span>
                  {activeCheck.filename && (
                    <span className="font-mono text-[11px] text-stone-500">
                      Opened: {activeCheck.filename}
                    </span>
                  )}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* Deterministic 5-Slot Proof Engine & Knowledge Graph Verification Strip (Collapsible, zero clutter) */}
      {detail.engine_context?.ready &&
        (detail.engine_context.hypotheses.length > 0 || detail.engine_context.kg_collisions.length > 0) && (
          <section className="rounded-xl border border-stone-200 bg-white px-4 py-3 space-y-2.5">
            <button
              type="button"
              onClick={() => setShowEnginePanel((v) => !v)}
              className="flex w-full flex-wrap items-center justify-between gap-2 text-left"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold text-stone-900">
                  Deterministic 5-Slot Proof Engine
                </span>
                {detail.engine_context.hypotheses[0] && (
                  <ProofSlotsCompact
                    slots={detail.engine_context.hypotheses[0].slots}
                    vetoes={detail.engine_context.hypotheses[0].vetoes}
                    status={detail.engine_context.hypotheses[0].status}
                  />
                )}
                {detail.engine_context.hypotheses[0]?.person?.name && (
                  <span className="text-xs text-stone-600">
                    {detail.engine_context.hypotheses[0].person.name}{' '}
                    <span className="font-mono text-[11px] text-stone-400">
                      ({detail.engine_context.hypotheses[0].act})
                    </span>
                  </span>
                )}
                {detail.engine_context.kg_collisions.length > 0 && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-800">
                    <GitBranch className="h-3 w-3" />
                    {detail.engine_context.kg_collisions.length} KG{' '}
                    {detail.engine_context.kg_collisions.length === 1 ? 'collision' : 'collisions'}
                  </span>
                )}
              </div>
              <span className="inline-flex items-center gap-1 text-xs font-medium text-stone-500">
                {showEnginePanel ? 'Hide details' : 'Inspect S1–S5 & KG'}
                {showEnginePanel ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </span>
            </button>

            {showEnginePanel && (
              <div className="space-y-3 border-t border-stone-100 pt-3">
                {detail.engine_context.hypotheses.slice(0, 3).map((hyp) => (
                  <div key={hyp.id} className="rounded-lg border border-stone-200/80 bg-stone-50/70 p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-stone-900">
                          {hyp.person?.name || hyp.person?.id || 'Unattributed'}
                        </span>
                        {hyp.person?.title && <span className="text-stone-500">{hyp.person.title}</span>}
                        <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-stone-600 border border-stone-200">
                          {hyp.act}
                          {hyp.party ? ` · ${hyp.party}` : ''}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-stone-600 tabular-nums">
                        {hyp.score_db > 0 ? '+' : ''}
                        {hyp.score_db.toFixed(1)} dB · {Math.round(hyp.probability * 100)}% ·{' '}
                        <strong className="uppercase">{hyp.status}</strong>
                      </span>
                    </div>

                    <ProofSlotsInteractive
                      slots={hyp.slots}
                      slotDetails={hyp.slot_details}
                      vetoDetails={hyp.veto_details}
                      onSelectDocument={(docId) => {
                        const found = detail.documents.find((d) => d.document_id === docId);
                        if (found) {
                          setSelectedDoc(found);
                          onSelectDoc?.(found.document_id);
                        }
                      }}
                      onSelectEntry={(eid) => {
                        if (eid !== detail.entry.entry_id) onSwitchEntry(eid);
                      }}
                    />
                  </div>
                ))}

                {detail.engine_context.kg_collisions.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[11px] font-semibold tracking-wide text-stone-500 uppercase">
                      Knowledge Graph Collisions (Shared Bank Accounts / Addresses)
                    </div>
                    {detail.engine_context.kg_collisions.slice(0, 4).map((c, idx) => (
                      <div
                        key={`${c.key.id}-${idx}`}
                        className="rounded-lg border border-rose-200/70 bg-rose-50/40 px-3 py-2 text-xs text-stone-700 space-y-1"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-medium text-rose-950">
                            [{c.kind}] {c.key.label}
                          </span>
                          <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-stone-600 border border-rose-200">
                            {c.strength} · score {c.score}
                          </span>
                        </div>
                        <p className="text-[11px] leading-relaxed text-stone-700">{c.summary}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        )}

      {/* Spacious 2-Column Workspace */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* LEFT RAIL (340px / 4 cols): Clean Tabbed Documents | People & Entry */}
        <aside className="lg:col-span-4">
          <div className="overflow-hidden rounded-xl border border-stone-200 bg-white">
            {/* Segmented Rail Switcher */}
            <div className="grid grid-cols-2 border-b border-stone-200 bg-stone-50/70 p-1 text-xs font-medium">
              <button
                type="button"
                onClick={() => setRailTab('docs')}
                className={`rounded-md py-1.5 transition ${
                  railTab === 'docs'
                    ? 'bg-white text-stone-900 shadow-xs'
                    : 'text-stone-500 hover:text-stone-800'
                }`}
              >
                Documents ({sortedDocuments.length})
              </button>
              <button
                type="button"
                onClick={() => setRailTab('people')}
                className={`rounded-md py-1.5 transition ${
                  railTab === 'people'
                    ? 'bg-white text-stone-900 shadow-xs'
                    : 'text-stone-500 hover:text-stone-800'
                }`}
              >
                People &amp; Entry ({involvedPeople.length})
                {strongSuspectCount > 0 && (
                  <span className="ml-1.5 inline-block h-1.5 w-1.5 rounded-full bg-rose-600 align-middle" />
                )}
              </button>
            </div>

            {railTab === 'docs' ? (
              sortedDocuments.length === 0 ? (
                <div className="p-6 text-center text-xs text-stone-500">
                  No documents requested for this entry yet.
                  <button
                    type="button"
                    onClick={onBackToStep2}
                    className="mt-2 block w-full font-medium text-stone-900 underline underline-offset-2"
                  >
                    Go to Request Gate
                  </button>
                </div>
              ) : (
                <div className="max-h-[610px] divide-y divide-stone-100 overflow-y-auto">
                  {newDocsInEntry.length > 0 && (
                    <div className="flex items-center justify-between bg-emerald-50/70 px-3.5 py-1.5 text-[11px] text-emerald-900">
                      <span className="font-medium">
                        {newDocsInEntry.length} new {newDocsInEntry.length === 1 ? 'document' : 'documents'} unviewed
                      </span>
                      <button
                        type="button"
                        onClick={() => newDocsInEntry.forEach((d) => onMarkDocViewed?.(d.document_id))}
                        className="font-medium text-emerald-800 underline decoration-emerald-400 underline-offset-2 hover:text-emerald-950"
                      >
                        Mark all seen
                      </button>
                    </div>
                  )}
                  {sortedDocuments.map((doc) => {
                    const active = selectedDoc?.document_id === doc.document_id;
                    const pinned = pinnedDocIds.includes(doc.document_id);
                    const isNewDoc = unseenNewDocSet.has(doc.document_id);
                    const flagged = doc.red_flags.length > 0;
                    const docHls = doc.highlights || [];
                    const hasFraudHl = docHls.some((h) => h.severity === 'fraud');
                    const hasCautionHl = docHls.some((h) => h.severity === 'caution');
                    const hasClearedHl = docHls.some((h) => h.severity === 'cleared');
                    const dotCls =
                      flagged || hasFraudHl
                        ? 'bg-rose-600'
                        : hasCautionHl
                          ? 'bg-amber-500'
                          : hasClearedHl
                            ? 'bg-emerald-600'
                            : 'bg-stone-300';
                    return (
                      <div
                        key={doc.document_id}
                        onClick={() => handleSelectDocument(doc)}
                        className={`flex cursor-pointer items-center justify-between gap-2 px-3.5 py-2.5 transition ${
                          active ? 'bg-stone-100' : isNewDoc ? 'bg-emerald-50/35 hover:bg-emerald-50/60' : 'hover:bg-stone-50'
                        }`}
                      >
                        <div className="flex min-w-0 items-start gap-2.5">
                          <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${dotCls}`} />
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="truncate font-mono text-xs font-medium text-stone-900">
                                {doc.filename}
                              </span>
                              {isNewDoc && (
                                <span className="shrink-0 rounded bg-emerald-700 px-1.5 py-0.2 font-sans text-[9px] font-semibold uppercase tracking-wide text-white">
                                  New
                                </span>
                              )}
                              {doc.cross_referenced && (
                                <span
                                  title={doc.cross_ref_reason || 'Cross-referenced from another case document'}
                                  className="shrink-0 rounded border border-stone-300 bg-stone-100 px-1.5 py-0.2 font-sans text-[9px] font-semibold uppercase tracking-wide text-stone-700"
                                >
                                  Linked
                                </span>
                              )}
                            </div>
                            {flagged ? (
                              <div className="truncate text-[11px] text-rose-700">{doc.red_flags[0].label}</div>
                            ) : doc.cross_referenced && doc.cross_ref_reason ? (
                              <div className="truncate text-[11px] text-stone-600">{doc.cross_ref_reason}</div>
                            ) : docHls.length > 0 ? (
                              <div
                                className={`truncate text-[11px] ${
                                  hasFraudHl
                                    ? 'text-rose-700'
                                    : hasCautionHl
                                      ? 'text-amber-800'
                                      : 'text-emerald-700'
                                }`}
                              >
                                {docHls.length} highlighted {docHls.length === 1 ? 'line' : 'lines'}
                              </div>
                            ) : (
                              <div className="text-[11px] text-stone-400">
                                {(doc.filename.split('.').pop() || '').toUpperCase()} file
                              </div>
                            )}
                          </div>
                        </div>

                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onTogglePinDoc(doc.document_id);
                          }}
                          title={pinned ? 'Pinned to verdict' : 'Pin as evidence'}
                          className={`shrink-0 rounded-md p-1.5 transition ${
                            pinned
                              ? 'bg-stone-900 text-white'
                              : 'text-stone-400 hover:bg-stone-200 hover:text-stone-800'
                          }`}
                        >
                          <Pin className="h-3 w-3" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )
            ) : (
              <div className="max-h-[610px] overflow-y-auto p-3.5 space-y-3">
                <div className="text-xs text-stone-500">
                  Separate knowing suspects from innocent clerks. Click any person for their full profile.
                </div>

                {involvedPeople.map((p) => {
                  const attr = detail.person_attributions?.find((a) => a.person_id === p.person_id);
                  const cur = assessments[p.person_id] || {
                    ...p,
                    status: 'unreviewed' as const,
                    note: '',
                  };
                  return (
                    <div
                      key={p.person_id}
                      className="rounded-lg border border-stone-200 bg-stone-50/50 p-3 space-y-2"
                    >
                      <button
                        type="button"
                        onClick={() => setProfilePersonId(p.person_id)}
                        className="group flex w-full items-start justify-between gap-2 text-left"
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-xs font-semibold text-stone-900 underline decoration-stone-300 decoration-dotted underline-offset-2 group-hover:decoration-stone-900">
                              {p.name}
                            </span>
                            {attr && (
                              <span
                                className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                                  attr.classification === 'strong_suspect'
                                    ? 'bg-rose-100 text-rose-800'
                                    : attr.classification === 'suspect'
                                      ? 'bg-amber-100 text-amber-900'
                                      : attr.classification === 'keyer_only'
                                        ? 'bg-emerald-50 text-emerald-800'
                                        : 'bg-stone-200/70 text-stone-600'
                                }`}
                              >
                                {attr.classification_label}
                              </span>
                            )}
                          </div>
                          <div className="truncate text-[11px] text-stone-500">
                            <span className="font-mono">{p.person_id}</span> · {p.roleHint}
                          </div>
                        </div>
                        <span className="inline-flex shrink-0 items-center gap-0.5 rounded-md border border-stone-200 bg-white px-1.5 py-0.5 text-[10px] font-medium text-stone-600 transition group-hover:border-stone-900 group-hover:text-stone-900">
                          Profile <ArrowUpRight className="h-3 w-3" />
                        </span>
                      </button>

                      {attr && (attr.benefit.length > 0 || attr.knowledge.length > 0) && (
                        <div className="space-y-1 border-t border-stone-200/70 pt-2 text-[11px] leading-relaxed text-stone-600">
                          {attr.benefit.length > 0 && (
                            <div>
                              <strong className="text-rose-800">Benefit:</strong> {attr.benefit[0]}
                            </div>
                          )}
                          {attr.knowledge.length > 0 && (
                            <div>
                              <strong className="text-stone-800">Action:</strong> {attr.knowledge[0]}
                            </div>
                          )}
                        </div>
                      )}

                      <div className="flex items-center gap-1.5 pt-0.5">
                        <button
                          type="button"
                          onClick={() =>
                            onUpdateAssessment(p.person_id, {
                              ...cur,
                              status: cur.status === 'suspect' ? 'unreviewed' : 'suspect',
                            })
                          }
                          className={`inline-flex flex-1 items-center justify-center gap-1 rounded-md py-1 text-xs font-medium transition ${
                            cur.status === 'suspect'
                              ? 'bg-rose-700 text-white'
                              : 'border border-stone-200 bg-white text-stone-600 hover:border-rose-300 hover:text-rose-700'
                          }`}
                        >
                          <UserX className="h-3 w-3" /> Suspect
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            onUpdateAssessment(p.person_id, {
                              ...cur,
                              status: cur.status === 'innocent' ? 'unreviewed' : 'innocent',
                            })
                          }
                          className={`inline-flex flex-1 items-center justify-center gap-1 rounded-md py-1 text-xs font-medium transition ${
                            cur.status === 'innocent'
                              ? 'bg-emerald-700 text-white'
                              : 'border border-stone-200 bg-white text-stone-600 hover:border-emerald-300 hover:text-emerald-700'
                          }`}
                        >
                          <UserCheck className="h-3 w-3" /> Innocent
                        </button>
                      </div>

                      {cur.status !== 'unreviewed' && (
                        <input
                          value={cur.note}
                          onChange={(e) => onUpdateAssessment(p.person_id, { ...cur, note: e.target.value })}
                          placeholder={
                            cur.status === 'innocent'
                              ? 'Note why innocent (e.g. keyed invoice routinely)...'
                              : 'Note how evidence proves involvement...'
                          }
                          className="w-full rounded-md border border-stone-200 bg-white px-2.5 py-1.5 text-xs text-stone-800 placeholder-stone-400 focus:border-stone-900 focus:outline-none"
                        />
                      )}
                    </div>
                  );
                })}

                {/* Compact Collapsible Journal Lines */}
                <div className="rounded-lg border border-stone-200 bg-white">
                  <button
                    type="button"
                    onClick={() => setShowLines((v) => !v)}
                    className="flex w-full items-center justify-between px-3 py-2 text-xs font-medium text-stone-700"
                  >
                    <span>
                      Journal Lines ({detail.lines.length}) &amp; Related ({detail.related_entries.length})
                    </span>
                    {showLines ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                  </button>
                  {showLines && (
                    <div className="border-t border-stone-100 px-3 py-2.5 space-y-2.5">
                      <table className="w-full font-mono text-[11px]">
                        <tbody className="divide-y divide-stone-100">
                          {detail.lines.map((l) => (
                            <tr key={l.line_no}>
                              <td className="py-1 pr-2 font-sans text-stone-700">{l.account_clean}</td>
                              <td className="py-1 pr-2 text-right text-stone-900 tabular-nums">
                                {l.debit > 0 ? fmtMoney(l.debit) : ''}
                              </td>
                              <td className="py-1 text-right text-stone-400 tabular-nums">
                                {l.credit > 0 ? fmtMoney(l.credit) : ''}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      {detail.related_entries.length > 0 && (
                        <div className="flex flex-wrap gap-1 border-t border-stone-100 pt-2">
                          {detail.related_entries.slice(0, 6).map((rel) => (
                            <button
                              key={rel.entry_id}
                              type="button"
                              onClick={() =>
                                rel.pbc_cached ? onSwitchEntry(rel.entry_id) : onRequestEntry(rel.entry_id)
                              }
                              title={
                                rel.pbc_cached
                                  ? 'Already retrieved: open documents'
                                  : 'Not retrieved yet: opens the Request Gate (nothing is billed until you confirm)'
                              }
                              className="rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5 font-mono text-[11px] text-stone-700 hover:border-stone-400"
                            >
                              {rel.entry_id}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </aside>

        {/* RIGHT PANE (8 cols): Clean, Distraction-Free Document Viewer */}
        <section className="lg:col-span-8">
          <div className="rounded-xl border border-stone-200 bg-white p-4 space-y-3">
            {selectedDoc ? (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-mono text-sm font-semibold text-stone-900">
                        {selectedDoc.filename}
                      </span>
                      {unseenNewDocSet.has(selectedDoc.document_id) && (
                        <span className="shrink-0 rounded bg-emerald-700 px-1.5 py-0.5 font-sans text-[10px] font-semibold uppercase tracking-wide text-white">
                          New
                        </span>
                      )}
                      {selectedDoc.cross_referenced && (
                        <span className="shrink-0 rounded border border-stone-300 bg-stone-100 px-1.5 py-0.5 font-sans text-[10px] font-semibold uppercase tracking-wide text-stone-700">
                          Linked
                        </span>
                      )}
                    </div>
                    <div className="font-mono text-xs text-stone-400">
                      {selectedDoc.document_id}
                      {selectedDoc.cross_ref_reason && ` · ${selectedDoc.cross_ref_reason}`}
                      {selectedDoc.parsed?.ocr_used && ' · OCR'}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <div className="flex rounded-md border border-stone-200 bg-stone-50 p-0.5 text-xs">
                      <button
                        type="button"
                        onClick={() => setViewMode('original')}
                        className={`rounded px-2 py-1 font-medium transition ${
                          viewMode === 'original' ? 'bg-white text-stone-900 shadow-xs' : 'text-stone-500'
                        }`}
                      >
                        <FileText className="mr-1 inline h-3 w-3" /> Original
                      </button>
                      <button
                        type="button"
                        onClick={() => setViewMode('text')}
                        className={`rounded px-2 py-1 font-medium transition ${
                          viewMode === 'text' ? 'bg-white text-stone-900 shadow-xs' : 'text-stone-500'
                        }`}
                      >
                        <FileCode2 className="mr-1 inline h-3 w-3" /> Text
                      </button>
                    </div>

                    <button
                      type="button"
                      disabled={analyzingDoc}
                      onClick={() => handleAnalyzeDocAI(selectedDoc)}
                      className="inline-flex items-center gap-1 rounded-md border border-stone-200 bg-white px-2.5 py-1 text-xs font-medium text-stone-700 hover:border-stone-400 disabled:opacity-40"
                    >
                      <Sparkles className="h-3 w-3" />
                      {analyzingDoc ? 'Reading...' : 'AI Read'}
                    </button>

                    <button
                      type="button"
                      onClick={() => onTogglePinDoc(selectedDoc.document_id)}
                      className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                        pinnedDocIds.includes(selectedDoc.document_id)
                          ? 'bg-stone-900 text-white'
                          : 'border border-stone-200 bg-white text-stone-700 hover:border-stone-900'
                      }`}
                    >
                      {pinnedDocIds.includes(selectedDoc.document_id) ? (
                        <>
                          <Check className="h-3 w-3" /> Pinned
                        </>
                      ) : (
                        <>
                          <Pin className="h-3 w-3" /> Pin
                        </>
                      )}
                    </button>

                    <a
                      href={api.documentRawUrl(dataset, selectedDoc.document_id)}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-md border border-stone-200 p-1.5 text-stone-500 hover:border-stone-400 hover:text-stone-900"
                      title="Open raw file in new tab"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  </div>
                </div>

                {selectedDoc.red_flags.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedDoc.red_flags.map((rf, i) => (
                      <span
                        key={i}
                        className="rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-800"
                      >
                        {rf.label}
                      </span>
                    ))}
                  </div>
                )}

                {aiError && (
                  <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                    {aiError}
                  </div>
                )}

                {selectedDoc.parsed?.vision_extraction && (
                  <div className="grid grid-cols-2 gap-3 rounded-lg border border-stone-200 bg-stone-50 px-3.5 py-2.5 text-xs sm:grid-cols-4">
                    <div>
                      <div className="text-stone-400">Merchant</div>
                      <div className="font-medium text-stone-900">
                        {selectedDoc.parsed.vision_extraction.merchant_or_issuer || '—'}
                      </div>
                    </div>
                    <div>
                      <div className="text-stone-400">Date</div>
                      <div className="font-mono text-stone-900">
                        {selectedDoc.parsed.vision_extraction.date || '—'}
                      </div>
                    </div>
                    <div>
                      <div className="text-stone-400">Payment</div>
                      <div className="text-stone-900">
                        {selectedDoc.parsed.vision_extraction.payment_method || '—'}
                      </div>
                    </div>
                    <div>
                      <div className="text-stone-400">Total</div>
                      <div className="font-mono font-semibold text-stone-900">
                        {selectedDoc.parsed.vision_extraction.total != null
                          ? fmtMoney(selectedDoc.parsed.vision_extraction.total)
                          : '—'}
                      </div>
                    </div>
                  </div>
                )}

                {selectedDoc.parsed?.ai_analysis?.summary && (
                  <div className="rounded-lg border border-stone-200 bg-stone-50 px-3.5 py-2.5 text-xs leading-relaxed text-stone-700">
                    <strong className="text-stone-900">AI Read:</strong> {selectedDoc.parsed.ai_analysis.summary}
                  </div>
                )}

                {docHighlights.length > 0 && (
                  <div
                    className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs ${
                      docHighlights[0].severity === 'fraud'
                        ? 'border-rose-200/80 bg-rose-50/60 text-rose-950'
                        : docHighlights[0].severity === 'caution'
                          ? 'border-amber-200/80 bg-amber-50/60 text-amber-950'
                          : 'border-emerald-200/80 bg-emerald-50/60 text-emerald-950'
                    }`}
                  >
                    <div className="flex min-w-0 flex-1 items-center gap-2">
                      <Highlighter className="h-3.5 w-3.5 shrink-0 opacity-75" />
                      <span className="shrink-0 font-semibold">
                        {activeHitCount > 0
                          ? `${activeHitCount} highlighted ${activeHitCount === 1 ? 'line' : 'lines'}`
                          : `${docHighlights.length} ${docHighlights.length === 1 ? 'highlight' : 'highlights'}`}
                      </span>
                      <span className="text-stone-400">·</span>
                      <span
                        className="truncate text-stone-700"
                        title={
                          activeHitReasons[Math.min(activeHitIdx, Math.max(0, activeHitReasons.length - 1))] ||
                          docHighlights[0].reason
                        }
                      >
                        {activeHitReasons[Math.min(activeHitIdx, Math.max(0, activeHitReasons.length - 1))] ||
                          docHighlights[0].reason}
                      </span>
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5">
                      {!showingHtmlViewer && !showingTextViewer && selectedDoc.parsed?.text && (
                        <button
                          type="button"
                          onClick={() => setViewMode('text')}
                          className="rounded border border-stone-300 bg-white px-2 py-0.5 text-[11px] font-medium text-stone-800 hover:border-stone-900"
                        >
                          View highlighted text
                        </button>
                      )}
                      {highlightsEnabled && activeHitCount > 1 && (
                        <div className="inline-flex items-center gap-0.5 rounded border border-stone-200 bg-white px-1 py-0.5 font-mono text-[11px] text-stone-700">
                          <button
                            type="button"
                            aria-label="Previous highlight"
                            onClick={() => {
                              setFollowEvidence(true);
                              setActiveHitIdx((i) => (i - 1 + activeHitCount) % activeHitCount);
                            }}
                            className="rounded px-1 hover:bg-stone-100"
                          >
                            <ChevronUp className="h-3 w-3" />
                          </button>
                          <span className="px-1 tabular-nums">
                            {Math.min(activeHitIdx, activeHitCount - 1) + 1}/{activeHitCount}
                          </span>
                          <button
                            type="button"
                            aria-label="Next highlight"
                            onClick={() => {
                              setFollowEvidence(true);
                              setActiveHitIdx((i) => (i + 1) % activeHitCount);
                            }}
                            className="rounded px-1 hover:bg-stone-100"
                          >
                            <ChevronDown className="h-3 w-3" />
                          </button>
                        </div>
                      )}
                      <button
                        type="button"
                        onClick={() => setHighlightsEnabled((v) => !v)}
                        className={`rounded border px-2 py-0.5 text-[11px] font-medium transition ${
                          highlightsEnabled
                            ? 'border-stone-900 bg-stone-900 text-white'
                            : 'border-stone-200 bg-white text-stone-600 hover:border-stone-400'
                        }`}
                      >
                        {highlightsEnabled ? 'Highlights ON' : 'Highlights OFF'}
                      </button>
                    </div>
                  </div>
                )}

                {findQuery && (
                  <div
                    data-testid="doc-search-bar"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-950"
                  >
                    <div className="flex min-w-0 flex-1 items-center gap-2">
                      <Search className="h-3.5 w-3.5 shrink-0 opacity-75" />
                      <span className="truncate font-semibold">Search: {findQuery}</span>
                      <span className="shrink-0 text-sky-800">
                        {findCount > 0
                          ? `${findCount} ${findCount === 1 ? 'match' : 'matches'}`
                          : !showingHtmlViewer && !showingTextViewer
                            ? 'Original file cannot be marked'
                            : 'No match to mark in this view'}
                      </span>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      {findCount === 0 && !showingTextViewer && textHighlightResult.findCount > 0 && (
                        <button
                          type="button"
                          onClick={() => setViewMode('text')}
                          className="rounded border border-sky-300 bg-white px-2 py-0.5 text-[11px] font-medium hover:border-sky-700"
                        >
                          Show in text
                        </button>
                      )}
                      {findCount > 1 && (
                        <div className="inline-flex items-center gap-0.5 rounded border border-sky-200 bg-white px-1 py-0.5 font-mono text-[11px]">
                          <button
                            type="button"
                            aria-label="Previous search match"
                            onClick={() => {
                              setFollowEvidence(false);
                              setActiveFindIdx((safeFindIdx - 1 + findCount) % findCount);
                            }}
                            className="rounded px-1 hover:bg-sky-100"
                          >
                            <ChevronUp className="h-3 w-3" />
                          </button>
                          <span className="px-1 tabular-nums">
                            {safeFindIdx + 1}/{findCount}
                          </span>
                          <button
                            type="button"
                            aria-label="Next search match"
                            onClick={() => {
                              setFollowEvidence(false);
                              setActiveFindIdx((safeFindIdx + 1) % findCount);
                            }}
                            className="rounded px-1 hover:bg-sky-100"
                          >
                            <ChevronDown className="h-3 w-3" />
                          </button>
                        </div>
                      )}
                      <button
                        type="button"
                        aria-label="Clear search highlight"
                        onClick={onClearFind}
                        className="rounded p-1 text-sky-800 hover:bg-sky-100"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                )}

                <div
                  key={selectedDoc.document_id}
                  className={`relative overflow-hidden rounded-lg transition ${
                    hoveredCheckDocId && hoveredCheckDocId === selectedDoc.document_id
                      ? 'ring-2 ring-amber-500/70'
                      : ''
                  }`}
                >
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute inset-x-0 top-0 z-10 h-0.5 bg-teal-700/80 fp-doc-scanner"
                  />
                  {renderViewer(selectedDoc)}
                </div>
              </>
            ) : (
              <div className="py-24 text-center text-sm text-stone-500">
                Select a document from the left list to inspect it.
              </div>
            )}
          </div>
        </section>
      </div>

      <PersonProfileModal
        dataset={dataset}
        personId={profilePersonId}
        onClose={() => setProfilePersonId(null)}
        onInspectEntry={(eid, did) => {
          const found = did ? detail.documents.find((d) => d.document_id === did) : undefined;
          if (found) {
            handleSelectDocument(found);
          } else if (eid !== detail.entry.entry_id) {
            onSwitchEntry(eid, did);
          }
        }}
      />
    </div>
  );
};
