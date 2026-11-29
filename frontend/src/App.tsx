import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BarChart3,
  BookOpen,
  ChevronDown,
  CloudDownload,
  Command,
  Cpu,
  Database,
  EyeOff,
  LogOut,
  Monitor,
  MoreVertical,
  ShieldCheck,
  ShieldOff,
  SlidersHorizontal,
} from 'lucide-react';
import { api, setAuthToken, setUnauthorizedHandler } from './api';
import { AuditorLogin } from './components/AuditorLogin';
import { AutonomySettingsModal } from './components/AutonomySettingsModal';
import { CommandPalette } from './components/CommandPalette';
import { DevPipelineDrawer } from './components/DevPipelineDrawer';
import { InfoTooltip } from './components/InfoTooltip';
import { useMotion } from './components/MotionContext';
import { OdometerCounter } from './components/OdometerCounter';
import { PersonProfileModal } from './components/PersonProfileModal';
import { LedgerStatsModal } from './components/LedgerStatsModal';
import { Step1Leads } from './components/Step1Leads';
import { Step2RequestPBC } from './components/Step2RequestPBC';
import { Step3InspectEvidence, type PersonAssessment } from './components/Step3InspectEvidence';
import { Step4Dossier } from './components/Step4Dossier';
import { UtilityDrawers } from './components/UtilityDrawers';
import { VouchIcon } from './components/VouchIcon';
import {
  DEFAULT_INSPECT_ENTRY,
  buildUrl,
  getDocumentTitle,
  isPlainLeftClick,
  parseRoute,
  type DossierMode,
  type DrawerMode,
  type RouteState,
  type StepNum,
} from './router';
import type {
  Accusation,
  AccusationProposal,
  AuditorUser,
  AuthConfig,
  AutonomySettings,
  DatasetName,
  DocumentSearchHit,
  Lead,
  NextRecommendedPull,
  OverviewData,
  RecordSearchHit,
  StaffMember,
  SystemStatus,
} from './types';

const DEFAULT_AUTONOMY_SETTINGS: AutonomySettings = {
  mode: 'manual',
  autoClearLookalikes: true,
  requireMultiDocForAutoAccuse: true,
};

const AUTONOMY_STORAGE_KEY = 'vouch_autonomy_settings';
const HIDE_API_ACCUSATIONS_KEY = 'vouch_hide_api_accusations';
const BLOCK_API_REQUESTS_KEY = 'vouch_block_api_requests';

const STEPS: { num: StepNum; label: string }[] = [
  { num: 1, label: 'Leads' },
  { num: 2, label: 'Request' },
  { num: 3, label: 'Inspect' },
  { num: 4, label: 'Dossiers' },
];

export const App: React.FC = () => {
  const [route, setRoute] = useState<RouteState>(() =>
    parseRoute(window.location.pathname, window.location.search),
  );
  const [lastInspectByDataset, setLastInspectByDataset] = useState<Partial<Record<DatasetName, string>>>(() => {
    const initial = parseRoute(window.location.pathname, window.location.search);
    return initial.inspectEntryId ? { [initial.dataset]: initial.inspectEntryId } : {};
  });
  const rememberInspected = useCallback((ds: DatasetName, entryId: string) => {
    setLastInspectByDataset((prev) => (prev[ds] === entryId ? prev : { ...prev, [ds]: entryId }));
  }, []);

  const navigate = useCallback(
    (nextOrUpdater: RouteState | ((prev: RouteState) => RouteState), opts?: { replace?: boolean }) => {
      setRoute((prev) => {
        const next = typeof nextOrUpdater === 'function' ? nextOrUpdater(prev) : nextOrUpdater;
        if (next.inspectEntryId) {
          rememberInspected(next.dataset, next.inspectEntryId);
        }
        const targetUrl = buildUrl(next);
        const currentUrl = window.location.pathname + window.location.search;
        if (targetUrl !== currentUrl) {
          if (opts?.replace) {
            window.history.replaceState(null, '', targetUrl);
          } else {
            window.history.pushState(null, '', targetUrl);
          }
        }
        return next;
      });
    },
    [rememberInspected],
  );

  useEffect(() => {
    const initial = parseRoute(window.location.pathname, window.location.search);
    const canonical = buildUrl(initial);
    if (window.location.pathname + window.location.search !== canonical) {
      window.history.replaceState(null, '', canonical);
    }

    const onPopState = () => {
      const parsed = parseRoute(window.location.pathname, window.location.search);
      if (parsed.inspectEntryId) {
        rememberInspected(parsed.dataset, parsed.inspectEntryId);
      }
      setRoute(parsed);
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  useEffect(() => {
    document.title = getDocumentTitle(route);
  }, [route]);

  const dataset = route.dataset;
  const step = route.step;
  const drawer = route.drawer;
  const statsOpen = route.statsOpen;
  const directEntryId = route.directEntryId;
  const inspectEntryId =
    route.inspectEntryId ||
    lastInspectByDataset[dataset] ||
    (dataset === 'practice' ? DEFAULT_INSPECT_ENTRY : '');
  const dossierMode = route.dossierMode;

  const [authLoading, setAuthLoading] = useState(true);
  const [authConfig, setAuthConfig] = useState<AuthConfig | null>(null);
  const [auditor, setAuditor] = useState<AuditorUser | null>(null);

  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [apiAccusations, setApiAccusations] = useState<Accusation[]>([]);
  const [categories, setCategories] = useState<Record<string, number>>({});
  const [nextPull, setNextPull] = useState<NextRecommendedPull | null>(null);
  const [staffList, setStaffList] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteProfileId, setPaletteProfileId] = useState<string | null>(null);
  const [presentationMode, setPresentationMode] = useState(false);
  const { motionEnabled, toggleMotion } = useMotion();
  const [hideApiAccusations, setHideApiAccusations] = useState<boolean>(() => {
    try {
      const raw = localStorage.getItem(HIDE_API_ACCUSATIONS_KEY);
      if (raw !== null) return raw === 'true';
    } catch {
      // ignore storage errors
    }
    return false;
  });

  const toggleHideApiAccusations = useCallback(() => {
    setHideApiAccusations((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(HIDE_API_ACCUSATIONS_KEY, String(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, []);

  const [blockApiRequests, setBlockApiRequests] = useState<boolean>(() => {
    try {
      return localStorage.getItem(BLOCK_API_REQUESTS_KEY) === 'true';
    } catch {
      return false;
    }
  });

  const toggleBlockApiRequests = useCallback(async () => {
    const next = !blockApiRequests;
    setBlockApiRequests(next);
    try {
      localStorage.setItem(BLOCK_API_REQUESTS_KEY, String(next));
    } catch {
      // ignore storage errors
    }
    try {
      const res = await api.setBlockApiRequests(next);
      setBlockApiRequests(Boolean(res.block_api_requests));
    } catch (e: any) {
      // The backend did not change, so the switch must not claim it did.
      setBlockApiRequests(!next);
      try {
        localStorage.setItem(BLOCK_API_REQUESTS_KEY, String(!next));
      } catch {
        // ignore storage errors
      }
      setError(e.message);
    }
  }, [blockApiRequests]);

  const sessionAccKey = `vouch_session_accusations_${dataset}`;
  const [sessionAccusationIds, setSessionAccusationIds] = useState<string[]>(() => {
    try {
      const saved = sessionStorage.getItem(`vouch_session_accusations_${dataset}`);
      return saved ? JSON.parse(saved) : [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(sessionAccKey);
      setSessionAccusationIds(saved ? JSON.parse(saved) : []);
    } catch {
      setSessionAccusationIds([]);
    }
  }, [sessionAccKey]);

  const recordSessionAccusation = useCallback(
    (accusationId?: string) => {
      if (!accusationId) return;
      setSessionAccusationIds((prev) => {
        if (prev.includes(accusationId)) return prev;
        const next = [...prev, accusationId];
        try {
          sessionStorage.setItem(sessionAccKey, JSON.stringify(next));
        } catch {
          // ignore storage errors
        }
        return next;
      });
    },
    [sessionAccKey],
  );

  const sessionTxKey = `vouch_session_requested_txs_${dataset}`;
  const [sessionRequestedTxIds, setSessionRequestedTxIds] = useState<string[]>(() => {
    try {
      const saved = sessionStorage.getItem(`vouch_session_requested_txs_${dataset}`);
      return saved ? JSON.parse(saved) : [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    try {
      const saved = sessionStorage.getItem(sessionTxKey);
      setSessionRequestedTxIds(saved ? JSON.parse(saved) : []);
    } catch {
      setSessionRequestedTxIds([]);
    }
  }, [sessionTxKey]);

  const recordSessionRequestedTxs = useCallback(
    (txIds: string[]) => {
      const cleaned = txIds.map((t) => t.trim()).filter(Boolean);
      if (cleaned.length === 0) return;
      setSessionRequestedTxIds((prev) => {
        const existing = new Set(prev);
        const added = cleaned.filter((id) => !existing.has(id));
        if (added.length === 0) return prev;
        const next = [...prev, ...added];
        try {
          sessionStorage.setItem(sessionTxKey, JSON.stringify(next));
        } catch {
          // ignore storage errors
        }
        return next;
      });
    },
    [sessionTxKey],
  );

  useEffect(() => {
    document.documentElement.dataset.present = presentationMode ? 'true' : 'false';
  }, [presentationMode]);

  useEffect(() => {
    const onGlobalKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onGlobalKey);
    return () => window.removeEventListener('keydown', onGlobalKey);
  }, []);
  const [autonomySettings, setAutonomySettings] = useState<AutonomySettings>(() => {
    try {
      const raw = localStorage.getItem(AUTONOMY_STORAGE_KEY);
      if (raw) return { ...DEFAULT_AUTONOMY_SETTINGS, ...JSON.parse(raw) };
    } catch {
      // ignore storage errors
    }
    return DEFAULT_AUTONOMY_SETTINGS;
  });
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [accountOpen, setAccountOpen] = useState(false);
  const accountRef = useRef<HTMLDivElement | null>(null);

  const updateAutonomySettings = (next: AutonomySettings) => {
    setAutonomySettings(next);
    try {
      localStorage.setItem(AUTONOMY_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // ignore storage errors
    }
  };

  useEffect(() => {
    if (!menuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  useEffect(() => {
    if (!accountOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (accountRef.current && !accountRef.current.contains(e.target as Node)) {
        setAccountOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setAccountOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [accountOpen]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setAuditor(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [cfgRes, meRes] = await Promise.allSettled([api.auth.getConfig(), api.auth.me()]);
        if (!active) return;
        if (cfgRes.status === 'fulfilled') {
          setAuthConfig(cfgRes.value);
        }
        if (meRes.status === 'fulfilled' && meRes.value.authenticated) {
          setAuditor(meRes.value.user);
        } else {
          setAuditor(null);
        }
      } finally {
        if (active) setAuthLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const handleAuthenticated = useCallback((user: AuditorUser, accessToken: string) => {
    setAuthToken(accessToken);
    setAuditor(user);
    setError(null);
  }, []);

  const handleSignOut = async () => {
    try {
      await api.auth.logout();
    } catch {
      // clear local state regardless
    } finally {
      setAuthToken(null);
      setAuditor(null);
      setStatus(null);
      setOverview(null);
      setLeads([]);
    }
  };

  const [citedTxIds, setCitedTxIds] = useState<string[]>([]);
  const [pinnedDocIds, setPinnedDocIds] = useState<string[]>([]);
  const [assessments, setAssessments] = useState<Record<string, PersonAssessment>>({});
  const [inspectedBatchEntryIds, setInspectedBatchEntryIds] = useState<string[]>([]);
  const [unseenNewDocIds, setUnseenNewDocIds] = useState<string[]>([]);
  const [unseenNewEntryIds, setUnseenNewEntryIds] = useState<string[]>([]);
  const [viewedDocIds, setViewedDocIds] = useState<string[]>([]);

  useEffect(() => {
    // Entry ids, pins and suspect marks belong to one dataset; never carry them into the other.
    setCitedTxIds([]);
    setPinnedDocIds([]);
    setAssessments({});
    setInspectedBatchEntryIds([]);
    setUnseenNewDocIds([]);
    setUnseenNewEntryIds([]);
    setViewedDocIds([]);
  }, [dataset]);

  const markDocsUnseenNew = useCallback((docIds: string[], entryIds: string[]) => {
    if (docIds.length > 0) {
      setUnseenNewDocIds((prev) => Array.from(new Set([...prev, ...docIds])));
    }
    if (entryIds.length > 0) {
      setUnseenNewEntryIds((prev) => Array.from(new Set([...prev, ...entryIds])));
    }
  }, []);

  const markDocViewed = useCallback((docId: string) => {
    if (!docId) return;
    setUnseenNewDocIds((prev) => (prev.includes(docId) ? prev.filter((id) => id !== docId) : prev));
    setViewedDocIds((prev) => (prev.includes(docId) ? prev : [...prev, docId]));
  }, []);

  const markEntryViewed = useCallback((entryId: string) => {
    if (!entryId) return;
    setUnseenNewEntryIds((prev) => (prev.includes(entryId) ? prev.filter((id) => id !== entryId) : prev));
  }, []);

  const activeLead = useMemo<Lead | null>(() => {
    if (!route.leadId) return null;
    return leads.find((l) => l.lead_id === route.leadId) ?? null;
  }, [leads, route.leadId]);

  const storageKey = `vouch_cleared_${dataset}`;
  const [clearedLeads, setClearedLeads] = useState<Record<string, string>>({});

  useEffect(() => {
    try {
      const saved = localStorage.getItem(storageKey);
      setClearedLeads(saved ? JSON.parse(saved) : {});
    } catch {
      setClearedLeads({});
    }
  }, [storageKey]);

  const persistCleared = (next: Record<string, string>) => {
    setClearedLeads(next);
    try {
      localStorage.setItem(storageKey, JSON.stringify(next));
    } catch {
      // ignore storage errors
    }
  };

  const datasetRef = useRef(dataset);
  datasetRef.current = dataset;
  const loadSeqRef = useRef(0);

  const loadDataset = useCallback(async (ds: DatasetName, refreshLeads = false) => {
    // A late callback or a slow response for the other dataset must not overwrite what is on screen.
    if (ds !== datasetRef.current) return;
    const seq = ++loadSeqRef.current;
    const isStale = () => seq !== loadSeqRef.current || ds !== datasetRef.current;
    setLoading(true);
    setError(null);
    try {
      let savedBlocked = false;
      try {
        savedBlocked = localStorage.getItem(BLOCK_API_REQUESTS_KEY) === 'true';
      } catch {
        // ignore storage errors
      }
      if (savedBlocked) {
        await api.setBlockApiRequests(true);
      }
      const st = await api.getStatus();
      if (isStale()) return;
      setStatus(st);
      if (typeof st.block_api_requests === 'boolean') {
        setBlockApiRequests(st.block_api_requests);
      }
      // In practice clean-slate mode, clear stale practice-only browser state whenever the backend restarts.
      if (st.practice_clean_slate && st.server_boot_id) {
        try {
          const prevBoot = localStorage.getItem('vouch_practice_boot_id');
          if (prevBoot !== st.server_boot_id) {
            localStorage.setItem('vouch_practice_boot_id', st.server_boot_id);
            localStorage.removeItem('vouch_cleared_practice');
            sessionStorage.removeItem('vouch_session_accusations_practice');
            sessionStorage.removeItem('vouch_session_requested_txs_practice');
            if (ds === 'practice') {
              setClearedLeads({});
              setSessionAccusationIds([]);
              setSessionRequestedTxIds([]);
            }
          }
        } catch {
          // ignore storage errors
        }
      }
      if (!st.datasets[ds]?.ready) {
        setOverview(null);
        setLeads([]);
        setApiAccusations([]);
        setCategories({});
        setNextPull(null);
        setStaffList([]);
        return;
      }
      const [ov, ld, stf, accRes] = await Promise.all([
        api.getOverview(ds),
        api.getLeads(ds, { refresh: refreshLeads }),
        api.getStaff(ds),
        api.getAccusations(ds).catch(() => ({ dataset: ds, accusations: [] })),
      ]);
      if (isStale()) return;
      setOverview(ov);
      setLeads(ld.leads);
      setApiAccusations(accRes.accusations || []);
      setCategories(ld.categories);
      setNextPull(ld.next_recommended_pull ?? null);
      setStaffList(stf.staff);
    } catch (e: any) {
      if (!isStale()) setError(e.message);
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!auditor) return;
    setOverview(null);
    setLeads([]);
    setApiAccusations([]);
    setCategories({});
    setNextPull(null);
    setStaffList([]);
    loadDataset(dataset);
  }, [auditor, dataset, loadDataset]);

  const handleSync = async () => {
    setSyncing(true);
    setError(null);
    try {
      await api.syncDataset(dataset, false);
      await loadDataset(dataset, true);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setSyncing(false);
    }
  };

  const resetCaseDraft = () => {
    setCitedTxIds([]);
    setPinnedDocIds([]);
    setAssessments({});
    setInspectedBatchEntryIds([]);
  };

  const makeStepRoute = (targetStep: StepNum, extra?: Partial<RouteState>): RouteState => ({
    dataset,
    step: targetStep,
    leadId: targetStep === 2 || targetStep === 3 ? route.leadId : null,
    directEntryId: targetStep === 2 ? route.directEntryId : null,
    inspectEntryId: targetStep === 3 ? inspectEntryId : null,
    docId: targetStep === 3 ? route.docId : null,
    find: null,
    record: null,
    recordFind: null,
    dossierMode: targetStep === 4 ? (extra?.dossierMode ?? 'dossier') : 'dossier',
    drawer: null,
    statsOpen: false,
    ...extra,
  });

  const makeDatasetRoute = (ds: DatasetName): RouteState => ({
    dataset: ds,
    step: 1,
    leadId: null,
    directEntryId: null,
    inspectEntryId: null,
    docId: null,
    find: null,
    record: null,
    recordFind: null,
    dossierMode: 'dossier',
    drawer: null,
    statsOpen: false,
  });

  const handleSpaLink = (next: RouteState) => (e: React.MouseEvent) => {
    if (!isPlainLeftClick(e)) return;
    e.preventDefault();
    navigate(next);
  };

  const handleSelectLead = (lead: Lead) => {
    resetCaseDraft();
    navigate(
      makeStepRoute(2, {
        leadId: lead.lead_id,
        directEntryId: null,
      }),
    );
  };

  const handleInspectCachedLead = (lead: Lead) => {
    const primary = lead.cached_entry_ids?.[0] || lead.recommended_pbc_ids[0] || lead.all_transaction_ids[0];
    resetCaseDraft();
    if (primary) {
      if (hideApiAccusations && dataset === 'practice') {
        recordSessionRequestedTxs([primary]);
      }
      setCitedTxIds([primary]);
      navigate(
        makeStepRoute(3, {
          leadId: lead.lead_id,
          directEntryId: null,
          inspectEntryId: primary,
          docId: null,
        }),
      );
    } else {
      navigate(
        makeStepRoute(2, {
          leadId: lead.lead_id,
          directEntryId: null,
        }),
      );
    }
  };

  const handleInvestigateDirectEntry = (entryId: string) => {
    resetCaseDraft();
    navigate(
      makeStepRoute(2, {
        leadId: null,
        directEntryId: entryId,
        inspectEntryId: entryId,
        drawer: null,
      }),
    );
  };

  const handleClearLead = (leadId: string, note: string) => {
    persistCleared({ ...clearedLeads, [leadId]: note });
    navigate(makeStepRoute(1, { leadId: null, directEntryId: null }));
  };

  const handleClearLeadSilent = (leadId: string, note: string) => {
    setClearedLeads((prev) => {
      const next = { ...prev, [leadId]: note };
      try {
        localStorage.setItem(storageKey, JSON.stringify(next));
      } catch {
        // ignore storage errors
      }
      return next;
    });
  };

  const handleEditProposalInDraft = (prop: AccusationProposal) => {
    setCitedTxIds(prop.transaction_ids);
    setPinnedDocIds(prop.document_ids);
    const nextAssess: Record<string, PersonAssessment> = {
      [prop.suspect.person_id]: {
        person_id: prop.suspect.person_id,
        name: prop.suspect.name,
        roleHint: prop.suspect.title,
        status: 'suspect',
        note: prop.suspect.benefit[0] || prop.suspect.knowledge[0] || '',
      },
    };
    prop.innocent_staff.forEach((p) => {
      nextAssess[p.person_id] = {
        person_id: p.person_id,
        name: p.name,
        roleHint: p.title,
        status: 'innocent',
        note: 'Routine execution duties with no personal benefit.',
      };
    });
    setAssessments(nextAssess);
    navigate(makeStepRoute(4, { dossierMode: 'draft' }));
  };

  const handleRestoreCleared = (leadId: string) => {
    const next = { ...clearedLeads };
    delete next[leadId];
    persistCleared(next);
  };

  const setDrawer = (nextDrawer: DrawerMode) => {
    navigate((prev) => ({ ...prev, drawer: nextDrawer, record: null, recordFind: null, statsOpen: false }));
  };

  // File search results. The case draft (pins, cited entries) is kept: searching is part of building a case.
  const handleOpenSearchDocument = (hit: DocumentSearchHit, query: string) => {
    const entry = hit.transaction_ids.includes(inspectEntryId) ? inspectEntryId : hit.transaction_ids[0];
    if (!entry) return;
    navigate(
      makeStepRoute(3, {
        leadId: null,
        inspectEntryId: entry,
        docId: hit.document_id,
        find: hit.content_matched ? query : null,
        drawer: null,
      }),
    );
  };

  const handleOpenSearchRecord = (hit: RecordSearchHit, query: string) => {
    navigate((prev) => ({
      ...prev,
      drawer: 'records',
      record: hit.path,
      recordFind: hit.content_matched ? query : null,
      statsOpen: false,
    }));
  };

  const setStatsOpen = (open: boolean) => {
    navigate((prev) => ({ ...prev, statsOpen: open, drawer: open ? null : prev.drawer }));
  };

  const handleDossierModeChange = (nextMode: DossierMode) => {
    navigate((prev) => ({ ...prev, step: 4, dossierMode: nextMode }));
  };

  const dsStatus = status?.datasets[dataset];
  const meteredUnits = dsStatus?.usage?.metered_units ?? overview?.usage?.metered_units ?? 0;

  const sessionAccSet = useMemo(() => new Set(sessionAccusationIds), [sessionAccusationIds]);

  // "Hide API Accusations" is a practice-only demo aid. Session ids live in sessionStorage, so on
  // final a closed tab would make already-filed people look "ready to accuse" again. Never hide there.
  const hideApplies = hideApiAccusations && dataset === 'practice';
  const displayedUnits = hideApplies ? sessionRequestedTxIds.length : meteredUnits;

  const effectiveLeads = useMemo<Lead[]>(() => {
    if (!hideApplies) return leads;
    return leads.map((lead) => {
      if (lead.resolution_status !== 'confirmed_culprit' && lead.resolution_status !== 'filed_standing') {
        return lead;
      }
      const accId = lead.matched_accusation?.accusation_id;
      if (accId && sessionAccSet.has(accId)) {
        return lead;
      }
      const hasDisclosure = Boolean(lead.declared_disclosure && lead.declared_disclosure.length > 0);
      const fallbackStatus =
        !hasDisclosure && lead.smoking_guns.length > 0
          ? 'smoking_gun_ready'
          : lead.cached_total_count > 0
            ? 'pulled_needs_review'
            : 'pending';
      return {
        ...lead,
        resolution_status: fallbackStatus,
        matched_accusation: null,
      };
    });
  }, [leads, hideApplies, sessionAccSet]);

  const sessionAccusations = useMemo(
    () => apiAccusations.filter((a) => sessionAccSet.has(a.accusation_id)),
    [apiAccusations, sessionAccSet],
  );

  // Strictly count accusations graded correct: true by the Audit Clue API
  const confirmedCount = hideApplies
    ? sessionAccusations.filter((a) => a.correct === true).length
    : (dsStatus?.accusations?.confirmed ?? overview?.accusations_summary?.confirmed ?? 0);
  // hideApplies implies practice, where only API-graded correct: true counts as standing.
  const standingCount = hideApplies
    ? sessionAccusations.filter((a) => a.correct === true).length
    : (dsStatus?.accusations?.standing ?? overview?.accusations_summary?.total ?? 0);
  const targetCulprits = dataset === 'practice' ? 6 : 20;

  const homeRoute = makeStepRoute(1, { leadId: null, directEntryId: null });
  const dossiersRoute = makeStepRoute(4, { dossierMode: 'dossier', leadId: null, directEntryId: null });

  if (authLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAFAF9] text-sm text-stone-500">
        Checking auditor session...
      </div>
    );
  }

  if (!auditor) {
    return <AuditorLogin authConfig={authConfig} onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="min-h-screen text-stone-900">
      {/* Calm, Minimal Header */}
      <header className="sticky top-0 z-40 border-b border-stone-200/80 bg-white/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-[1360px] items-center justify-between gap-4 px-5">
          {/* Left: Brand + Dataset Toggle */}
          <div className="flex items-center gap-3">
            <a
              href={buildUrl(homeRoute)}
              onClick={handleSpaLink(homeRoute)}
              className="inline-flex items-center gap-2 font-editorial text-[1.2rem] font-medium tracking-tight text-stone-900"
            >
              <VouchIcon className="h-6 w-6 shrink-0" />
              <span>Vouch</span>
            </a>
            <div className="flex rounded-md border border-stone-200 bg-stone-50 p-0.5 text-xs">
              {(['practice', 'final'] as DatasetName[]).map((ds) => {
                const dsRoute = makeDatasetRoute(ds);
                return (
                  <a
                    key={ds}
                    href={buildUrl(dsRoute)}
                    onClick={handleSpaLink(dsRoute)}
                    className={`rounded px-2 py-0.5 font-medium capitalize transition ${
                      dataset === ds ? 'bg-white text-stone-900 shadow-xs' : 'text-stone-500 hover:text-stone-800'
                    }`}
                  >
                    {ds}
                  </a>
                );
              })}
            </div>
          </div>

          {/* Center: Clean Step Navigation */}
          <nav className="hidden items-center gap-1 md:flex" aria-label="Investigation steps">
            {STEPS.map((s) => {
              const active = step === s.num;
              const target = makeStepRoute(s.num, s.num === 4 ? { dossierMode: 'dossier' } : undefined);
              return (
                <a
                  key={s.num}
                  href={buildUrl(target)}
                  onClick={handleSpaLink(target)}
                  aria-current={active ? 'page' : undefined}
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm transition ${
                    active
                      ? 'bg-stone-900 font-medium text-white'
                      : 'text-stone-500 hover:bg-stone-100 hover:text-stone-900'
                  }`}
                >
                  <span className={`font-mono text-xs ${active ? 'text-stone-300' : 'text-stone-400'}`}>
                    {s.num}
                  </span>
                  <span>{s.label}</span>
                </a>
              );
            })}
          </nav>

          {/* Right: Goal Counter + Quiet Utility Drawers */}
          <div className="flex items-center gap-2">
            {blockApiRequests && (
              <InfoTooltip
                align="right"
                position="bottom"
                content="Outbound Audit Clue API requests are strictly blocked on the backend (0 live requests can be sent). Click or open the ⋮ menu to re-enable."
              >
                <button
                  type="button"
                  onClick={toggleBlockApiRequests}
                  className="inline-flex items-center gap-1.5 rounded-full border border-rose-300 bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-800 transition hover:bg-rose-100"
                >
                  <ShieldOff className="h-3.5 w-3.5" />
                  <span>API Blocked</span>
                </button>
              </InfoTooltip>
            )}
            {(dsStatus?.usage || overview?.usage) && (
              <InfoTooltip
                align="right"
                position="bottom"
                content={
                  hideApplies
                    ? `Developer Mode: Hide API Accusations & Units is ON — showing only this session's progress (${confirmedCount}/${targetCulprits} confirmed · ${displayedUnits} ${displayedUnits === 1 ? 'unit' : 'units'}). Live Cortea /usage total is ${meteredUnits} units. Toggle off in ⋮ menu to view prior API runs.`
                    : dataset === 'practice'
                      ? `Confirmed = Audit Clue API graded correct: true (${confirmedCount} of ${targetCulprits}). Metered units (${meteredUnits}) come live from Cortea /usage: 1 unit per billed transaction ID fetched via PBC (shared across your team token, not per document).`
                      : `${standingCount} of ${targetCulprits} standing accusations submitted to Final (ungraded until scoring). Metered units (${meteredUnits}) come live from Cortea /usage: 1 unit per billed transaction ID fetched via PBC.`
                }
              >
                <a
                  href={buildUrl(dossiersRoute)}
                  onClick={handleSpaLink(dossiersRoute)}
                  className="hidden items-center gap-2 rounded-full border border-stone-200 bg-stone-50 px-3 py-1 text-xs font-medium text-stone-700 transition hover:border-stone-300 sm:inline-flex"
                >
                  <span className="font-mono tabular-nums text-emerald-700">
                    {dataset === 'practice'
                      ? `${confirmedCount}/${targetCulprits} confirmed`
                      : `${standingCount}/${targetCulprits} filed`}
                  </span>
                  <span className="text-stone-300">·</span>
                  <span className="font-mono tabular-nums text-stone-600">
                    <OdometerCounter value={displayedUnits} /> {displayedUnits === 1 ? 'unit' : 'units'}
                  </span>
                </a>
              </InfoTooltip>
            )}

            {/* Unified 3-Dots Tools & Dev Menu */}
            <div ref={menuRef} className="relative">
              <button
                type="button"
                aria-label="Tools and developer menu"
                aria-haspopup="menu"
                aria-expanded={menuOpen}
                onClick={() => setMenuOpen((v) => !v)}
                className={`inline-flex h-8 w-8 items-center justify-center rounded-lg border transition ${
                  menuOpen || drawer || statsOpen
                    ? 'border-stone-900 bg-stone-900 text-white'
                    : 'border-stone-200 bg-white text-stone-600 hover:border-stone-400 hover:text-stone-900'
                }`}
              >
                <MoreVertical className="h-4 w-4" />
              </button>

              {menuOpen && (
                <div
                  role="menu"
                  className="absolute right-0 mt-2 w-72 rounded-xl border border-stone-200 bg-white p-1.5 shadow-lg z-50 animate-fp-menu-drop"
                >
                  <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                    Workspace Tools
                  </div>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setDrawer(drawer === 'ledger' ? null : 'ledger');
                    }}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                      drawer === 'ledger' ? 'bg-stone-100 font-medium text-stone-900' : 'text-stone-700 hover:bg-stone-50'
                    }`}
                  >
                    <Database className="h-3.5 w-3.5 text-stone-500" />
                    <div>
                      <div className="font-medium text-stone-900">Ledger Explorer</div>
                      <div className="text-[11px] text-stone-400">Search all journal entries</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setDrawer(drawer === 'records' ? null : 'records');
                    }}
                    className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                      drawer === 'records' ? 'bg-stone-100 font-medium text-stone-900' : 'text-stone-700 hover:bg-stone-50'
                    }`}
                  >
                    <BookOpen className="h-3.5 w-3.5 text-stone-500" />
                    <div>
                      <div className="font-medium text-stone-900">Company Records</div>
                      <div className="text-[11px] text-stone-400">Policies, staff &amp; disclosures</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setStatsOpen(true);
                    }}
                    className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <BarChart3 className="h-3.5 w-3.5 text-stone-500" />
                    <div>
                      <div className="font-medium text-stone-900">Ledger Statistics</div>
                      <div className="text-[11px] text-stone-400">Trends &amp; distributions</div>
                    </div>
                  </button>

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setSettingsOpen(true);
                    }}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <div className="flex items-center gap-2.5">
                      <SlidersHorizontal className="h-3.5 w-3.5 text-stone-500" />
                      <div>
                        <div className="font-medium text-stone-900">Autonomy Settings</div>
                        <div className="text-[11px] text-stone-400">Manual, Assisted, or Autopilot</div>
                      </div>
                    </div>
                    <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] font-medium capitalize text-stone-600">
                      {autonomySettings.mode}
                    </span>
                  </button>

                  <div className="my-1.5 border-t border-stone-100" />

                  <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                    Developer Mode
                  </div>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setDrawer(drawer === 'dev' ? null : 'dev');
                    }}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                      drawer === 'dev' ? 'bg-stone-100 font-medium text-stone-900' : 'text-stone-700 hover:bg-stone-50'
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      <Cpu className="h-3.5 w-3.5 text-stone-700" />
                      <div>
                        <div className="font-medium text-stone-900">Pipeline Inspector</div>
                        <div className="text-[11px] text-stone-400">
                          {overview
                            ? `${Math.round(overview.total_lines / 1000)}k rows → ${leads.length} leads`
                            : 'Per-method breakdown'}
                        </div>
                      </div>
                    </div>
                    <span className="rounded bg-stone-900 px-1.5 py-0.5 font-mono text-[9px] font-semibold text-white">
                      DEV
                    </span>
                  </button>

                  <button
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={hideApplies}
                    disabled={dataset !== 'practice'}
                    onClick={toggleHideApiAccusations}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50 disabled:cursor-not-allowed disabled:opacity-60 disabled:hover:bg-transparent"
                  >
                    <div className="flex items-center gap-2.5">
                      <EyeOff className="h-3.5 w-3.5 text-stone-700" />
                      <div>
                        <div className="font-medium text-stone-900">Hide API Accusations &amp; Units</div>
                        <div className="text-[11px] text-stone-400">
                          {dataset !== 'practice'
                            ? 'Practice only · final always shows all'
                            : hideApiAccusations
                              ? 'Fresh session: 0 accusations & 0 units'
                              : 'Showing all prior API runs & units'}
                        </div>
                      </div>
                    </div>
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                        hideApplies
                          ? 'bg-stone-900 text-white'
                          : 'bg-stone-100 text-stone-600'
                      }`}
                    >
                      {hideApplies ? 'ON' : 'OFF'}
                    </span>
                  </button>

                  <button
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={blockApiRequests}
                    onClick={toggleBlockApiRequests}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <div className="flex items-center gap-2.5">
                      <ShieldOff className={`h-3.5 w-3.5 ${blockApiRequests ? 'text-rose-700' : 'text-stone-700'}`} />
                      <div>
                        <div className="font-medium text-stone-900">Block All API Requests</div>
                        <div className="text-[11px] text-stone-400">
                          {blockApiRequests ? '0 outbound requests allowed' : 'Live API calls enabled'}
                        </div>
                      </div>
                    </div>
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                        blockApiRequests
                          ? 'bg-rose-700 text-white'
                          : 'bg-stone-100 text-stone-600'
                      }`}
                    >
                      {blockApiRequests ? 'ON' : 'OFF'}
                    </span>
                  </button>

                  <div className="my-1.5 border-t border-stone-100" />

                  <div className="px-2.5 py-1 text-[10px] font-semibold tracking-wide text-stone-400 uppercase">
                    Shortcuts &amp; Demo
                  </div>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setPaletteOpen(true);
                    }}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <div className="flex items-center gap-2.5">
                      <Command className="h-3.5 w-3.5 text-stone-500" />
                      <div>
                        <div className="font-medium text-stone-900">Command Palette</div>
                        <div className="text-[11px] text-stone-400">Search files, leads &amp; tools</div>
                      </div>
                    </div>
                    <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600">
                      ⌘K
                    </span>
                  </button>

                  <button
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={motionEnabled}
                    onClick={() => toggleMotion()}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <div className="flex items-center gap-2.5">
                      <Cpu className="h-3.5 w-3.5 text-stone-500" />
                      <div>
                        <div className="font-medium text-stone-900">Motion Animations</div>
                        <div className="text-[11px] text-stone-400">
                          {motionEnabled ? 'Editorial motion layer active' : 'Disabled (reduced motion)'}
                        </div>
                      </div>
                    </div>
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                        motionEnabled ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-500'
                      }`}
                    >
                      {motionEnabled ? 'ON' : 'OFF'}
                    </span>
                  </button>

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setPresentationMode((v) => !v);
                    }}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <div className="flex items-center gap-2.5">
                      <Monitor className="h-3.5 w-3.5 text-stone-500" />
                      <div>
                        <div className="font-medium text-stone-900">Presentation Mode</div>
                        <div className="text-[11px] text-stone-400">118% stage-friendly zoom</div>
                      </div>
                    </div>
                    <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] text-stone-600">
                      {presentationMode ? 'ON' : 'OFF'}
                    </span>
                  </button>
                </div>
              )}
            </div>

            <div className="relative ml-1 border-l border-stone-200 pl-2" ref={accountRef}>
              <button
                type="button"
                aria-label="Auditor account and session"
                aria-haspopup="menu"
                aria-expanded={accountOpen}
                onClick={() => {
                  setMenuOpen(false);
                  setAccountOpen((v) => !v);
                }}
                className={`inline-flex h-8 items-center gap-1.5 rounded-full border px-2.5 text-xs transition ${
                  accountOpen
                    ? 'border-stone-900 bg-stone-900 text-white'
                    : 'border-stone-200 bg-stone-50 text-stone-700 hover:border-stone-400 hover:bg-white hover:text-stone-900'
                }`}
              >
                <ShieldCheck className={`h-3.5 w-3.5 ${accountOpen ? 'text-emerald-400' : 'text-emerald-700'}`} />
                <span className="hidden max-w-[120px] truncate font-medium sm:inline">{auditor.name}</span>
                <span
                  className={`hidden rounded px-1 py-0.2 text-[10px] font-medium uppercase tracking-wide xl:inline ${
                    accountOpen ? 'bg-stone-700 text-stone-200' : 'bg-stone-200/80 text-stone-600'
                  }`}
                >
                  {auditor.role}
                </span>
                <ChevronDown className={`h-3 w-3 transition-transform ${accountOpen ? 'rotate-180' : ''}`} />
              </button>

              {accountOpen && (
                <div
                  role="menu"
                  aria-label="Auditor session menu"
                  className="absolute right-0 mt-2 w-64 rounded-xl border border-stone-200 bg-white p-1.5 shadow-lg z-50 animate-fp-menu-drop"
                >
                  <div className="px-2.5 py-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-xs font-semibold text-stone-900">{auditor.name}</span>
                      <span className="rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase text-emerald-800">
                        {auditor.role}
                      </span>
                    </div>
                    {auditor.email && (
                      <div className="mt-0.5 truncate font-mono text-[11px] text-stone-500">
                        {auditor.email}
                      </div>
                    )}
                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px] text-stone-500">
                      <span className="rounded bg-stone-100 px-1.5 py-0.5 font-medium text-stone-700">
                        {authConfig?.vonage_configured ? 'Vonage OAuth 2.0' : 'Local Dev Session'}
                      </span>
                      <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono uppercase text-stone-600">
                        {dataset}
                      </span>
                      {blockApiRequests && (
                        <span className="rounded bg-rose-50 px-1.5 py-0.5 font-medium text-rose-700">
                          API Blocked
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="my-1 border-t border-stone-100" />

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAccountOpen(false);
                      setSettingsOpen(true);
                    }}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <span className="flex items-center gap-2 font-medium text-stone-900">
                      <SlidersHorizontal className="h-3.5 w-3.5 text-stone-500" />
                      Autonomy Settings
                    </span>
                    <span className="rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[10px] capitalize text-stone-600">
                      {autonomySettings.mode}
                    </span>
                  </button>

                  <button
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={blockApiRequests}
                    onClick={toggleBlockApiRequests}
                    className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-stone-700 transition hover:bg-stone-50"
                  >
                    <span className="flex items-center gap-2 font-medium text-stone-900">
                      <ShieldOff className={`h-3.5 w-3.5 ${blockApiRequests ? 'text-rose-700' : 'text-stone-500'}`} />
                      Block API Requests
                    </span>
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                        blockApiRequests ? 'bg-rose-700 text-white' : 'bg-stone-100 text-stone-600'
                      }`}
                    >
                      {blockApiRequests ? 'ON' : 'OFF'}
                    </span>
                  </button>

                  <div className="my-1 border-t border-stone-100" />

                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setAccountOpen(false);
                      handleSignOut();
                    }}
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs font-medium text-rose-700 transition hover:bg-rose-50"
                  >
                    <LogOut className="h-3.5 w-3.5" />
                    Sign out
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Mobile Stepper */}
        <div className="flex justify-center gap-1 border-t border-stone-100 px-3 py-1.5 md:hidden">
          {STEPS.map((s) => {
            const target = makeStepRoute(s.num, s.num === 4 ? { dossierMode: 'dossier' } : undefined);
            return (
              <a
                key={s.num}
                href={buildUrl(target)}
                onClick={handleSpaLink(target)}
                aria-current={step === s.num ? 'page' : undefined}
                className={`rounded-full px-2.5 py-1 text-xs font-medium ${
                  step === s.num ? 'bg-stone-900 text-white' : 'text-stone-500'
                }`}
              >
                {s.num}. {s.label}
              </a>
            );
          })}
        </div>
      </header>

      {/* Main Content */}
      <main className="px-5 py-6">
        {error && (
          <div className="mx-auto mb-5 max-w-5xl rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
            {error}
          </div>
        )}

        {!status && !error ? (
          <div className="py-20 text-center text-sm text-stone-500">Loading workspace...</div>
        ) : status && !dsStatus?.ready && !loading ? (
          <div className="mx-auto mt-14 max-w-md rounded-xl border border-stone-200 bg-white p-8 text-center">
            <CloudDownload className="mx-auto h-8 w-8 text-stone-400" />
            <h2 className="mt-3 text-lg font-semibold text-stone-900">
              Sync <span className="uppercase">{dataset}</span> Engagement Files
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-stone-500">
              Download the free general ledger and company records to build the local index and prioritize leads at 0 units.
            </p>
            <button
              onClick={handleSync}
              disabled={syncing}
              className="mt-5 rounded-lg bg-stone-900 px-4 py-2 text-sm font-medium text-white hover:bg-stone-800 disabled:opacity-40"
            >
              {syncing ? 'Downloading & Indexing...' : `Download ${dataset.toUpperCase()} Files (Free)`}
            </button>
          </div>
        ) : (
          <div key={`${dataset}-${step}`} className="animate-fp-stage-in">
            {step === 1 && (
              <Step1Leads
                dataset={dataset}
                overview={overview}
                leads={effectiveLeads}
                categories={categories}
                nextPull={nextPull}
                clearedLeads={clearedLeads}
                confirmedCount={confirmedCount}
                targetCulprits={targetCulprits}
                loading={loading}
                autonomySettings={autonomySettings}
                onOpenSettings={() => setSettingsOpen(true)}
                onSelectLead={handleSelectLead}
                onInspectCachedLead={handleInspectCachedLead}
                onInspectEntry={(id, leadId) => {
                  if (hideApiAccusations && dataset === 'practice') {
                    recordSessionRequestedTxs([id]);
                  }
                  navigate(
                    makeStepRoute(3, {
                      leadId: leadId ?? null,
                      inspectEntryId: id,
                      docId: null,
                    }),
                  );
                }}
                onClearLead={handleClearLead}
                onClearLeadSilent={handleClearLeadSilent}
                onRestoreCleared={handleRestoreCleared}
                onRefresh={() => loadDataset(dataset, true)}
                onDataChanged={() => loadDataset(dataset, false)}
                onRecordSessionAccusation={recordSessionAccusation}
                onRecordSessionRequest={recordSessionRequestedTxs}
                onEditProposalInDraft={handleEditProposalInDraft}
                onOpenDossiers={() => navigate(dossiersRoute)}
              />
            )}

            {step === 2 && (
              <Step2RequestPBC
                dataset={dataset}
                lead={activeLead}
                loadingLead={Boolean(route.leadId) && !activeLead && (loading || !status)}
                directEntryId={directEntryId}
                onBack={() => navigate(makeStepRoute(1, { leadId: null, directEntryId: null }))}
                onClearLead={handleClearLead}
                onProceedToInspect={(primaryId, selectedIds, fetchedInfo) => {
                  setCitedTxIds((prev) => Array.from(new Set([...prev, ...selectedIds])));
                  setInspectedBatchEntryIds(selectedIds);
                  if (fetchedInfo) {
                    markDocsUnseenNew(fetchedInfo.newDocIds, fetchedInfo.fetchedEntryIds);
                  }
                  navigate(
                    makeStepRoute(3, {
                      inspectEntryId: primaryId,
                      docId: null,
                    }),
                  );
                }}
                onPBCFetched={() => loadDataset(dataset, false)}
                onRecordSessionRequest={recordSessionRequestedTxs}
                onOpenRecords={() => setDrawer('records')}
              />
            )}

            {step === 3 && (
              <Step3InspectEvidence
                dataset={dataset}
                entryId={inspectEntryId}
                selectedDocId={route.docId}
                findQuery={route.find}
                onClearFind={() => navigate((prev) => ({ ...prev, find: null }), { replace: true })}
                activeLead={activeLead}
                staffList={staffList}
                pinnedDocIds={pinnedDocIds}
                citedTxIds={citedTxIds}
                batchEntryIds={inspectedBatchEntryIds}
                unseenNewDocIds={unseenNewDocIds}
                unseenNewEntryIds={unseenNewEntryIds}
                viewedDocIds={viewedDocIds}
                onMarkDocsUnseenNew={markDocsUnseenNew}
                onMarkDocViewed={markDocViewed}
                onMarkEntryViewed={markEntryViewed}
                assessments={assessments}
                onTogglePinDoc={(docId) =>
                  setPinnedDocIds((prev) =>
                    prev.includes(docId) ? prev.filter((d) => d !== docId) : [...prev, docId],
                  )
                }
                onAddCitedTx={(txId) =>
                  setCitedTxIds((prev) => (prev.includes(txId) ? prev : [...prev, txId]))
                }
                onUpdateAssessment={(pid, patch) =>
                  setAssessments((prev) => ({ ...prev, [pid]: patch }))
                }
                onSelectDoc={(docId) =>
                  navigate((prev) => ({
                    ...prev,
                    step: 3,
                    inspectEntryId,
                    docId,
                    find: docId === prev.docId ? prev.find : null,
                  }))
                }
                onSwitchEntry={(id, docId) =>
                  navigate(
                    makeStepRoute(3, {
                      inspectEntryId: id,
                      docId: docId ?? null,
                    }),
                  )
                }
                onRequestEntry={(id) =>
                  navigate(makeStepRoute(2, { leadId: null, directEntryId: id }))
                }
                onBackToLeads={() => navigate(homeRoute)}
                onBackToStep2={() =>
                  navigate(
                    makeStepRoute(2, {
                      leadId: route.leadId,
                      directEntryId: route.leadId ? null : inspectEntryId,
                    }),
                  )
                }
                onClearLead={handleClearLead}
                onProceedToVerdict={() => {
                  navigate(makeStepRoute(4, { dossierMode: 'draft' }));
                }}
              />
            )}

            {step === 4 && (
              <Step4Dossier
                dataset={dataset}
                staffList={staffList}
                initialTxIds={citedTxIds}
                initialDocIds={pinnedDocIds}
                assessments={assessments}
                initialMode={dossierMode}
                hideApiAccusations={hideApplies}
                sessionAccusationIds={sessionAccusationIds}
                onToggleHideApiAccusations={toggleHideApiAccusations}
                onRecordSessionAccusation={recordSessionAccusation}
                onModeChange={handleDossierModeChange}
                onInspectEntry={(id) => {
                  navigate(
                    makeStepRoute(3, {
                      leadId: null,
                      inspectEntryId: id,
                      docId: null,
                    }),
                  );
                }}
                onAccusationsChanged={() => loadDataset(dataset, false)}
                onResetCaseDraft={resetCaseDraft}
              />
            )}
          </div>
        )}
      </main>

      <UtilityDrawers
        dataset={dataset}
        mode={drawer === 'ledger' || drawer === 'records' ? drawer : null}
        record={route.record}
        recordFind={route.recordFind}
        onSelectRecord={(path) =>
          navigate((prev) => ({ ...prev, record: path, recordFind: null }), { replace: true })
        }
        onClearRecordFind={() => navigate((prev) => ({ ...prev, recordFind: null }), { replace: true })}
        onClose={() => setDrawer(null)}
        onInvestigateEntry={handleInvestigateDirectEntry}
      />

      <DevPipelineDrawer
        dataset={dataset}
        open={drawer === 'dev'}
        onClose={() => setDrawer(null)}
        onInspectEntry={(id) =>
          navigate(
            makeStepRoute(3, {
              leadId: null,
              inspectEntryId: id,
              docId: null,
              drawer: null,
            }),
          )
        }
      />

      <LedgerStatsModal dataset={dataset} open={statsOpen} onClose={() => setStatsOpen(false)} />

      <AutonomySettingsModal
        open={settingsOpen}
        settings={autonomySettings}
        onChange={updateAutonomySettings}
        onClose={() => setSettingsOpen(false)}
      />

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        dataset={dataset}
        searchTxIds={hideApplies ? sessionRequestedTxIds : null}
        onOpenDocument={handleOpenSearchDocument}
        onOpenRecord={handleOpenSearchRecord}
        leads={effectiveLeads}
        staffList={staffList}
        presentationMode={presentationMode}
        onTogglePresentationMode={() => setPresentationMode((v) => !v)}
        onNavigateStep={(targetStep, opts) =>
          navigate(
            makeStepRoute(targetStep, {
              ...(opts?.dossierMode ? { dossierMode: opts.dossierMode } : {}),
              drawer: null,
            }),
          )
        }
        onOpenDrawer={(d) => setDrawer(d)}
        onOpenStats={() => setStatsOpen(true)}
        onOpenSettings={() => setSettingsOpen(true)}
        onSelectLead={handleSelectLead}
        onSelectStaff={setPaletteProfileId}
        onInspectEntry={(id, leadId) => {
          if (hideApplies) recordSessionRequestedTxs([id]);
          navigate(
            makeStepRoute(3, {
              leadId: leadId ?? null,
              inspectEntryId: id,
              docId: null,
              drawer: null,
            }),
          );
        }}
      />

      <PersonProfileModal
        dataset={dataset}
        personId={paletteProfileId}
        onClose={() => setPaletteProfileId(null)}
        onInspectEntry={(id, docId) => {
          if (hideApplies) recordSessionRequestedTxs([id]);
          navigate(makeStepRoute(3, { leadId: null, inspectEntryId: id, docId: docId ?? null, drawer: null }));
        }}
      />
    </div>
  );
};

export default App;
