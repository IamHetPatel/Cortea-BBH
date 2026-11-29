import type React from 'react';
import type { DatasetName } from './types';

export type StepNum = 1 | 2 | 3 | 4;
export type DrawerMode = 'ledger' | 'records' | 'dev' | null;
export type DossierMode = 'dossier' | 'draft';

export interface RouteState {
  dataset: DatasetName;
  step: StepNum;
  leadId: string | null;
  directEntryId: string | null;
  inspectEntryId: string | null;
  docId: string | null;
  /** Search query to mark inside `docId` on Inspect. */
  find: string | null;
  /** Company record open in the records drawer, and the search query to mark inside it. */
  record: string | null;
  recordFind: string | null;
  dossierMode: DossierMode;
  drawer: DrawerMode;
  statsOpen: boolean;
}

export const DEFAULT_INSPECT_ENTRY = 'GJ-2025-0010262';

export function parseRoute(pathname: string, search: string): RouteState {
  const segments = pathname
    .replace(/^\/+|\/+$/g, '')
    .split('/')
    .filter(Boolean)
    .map((s) => {
      try {
        return decodeURIComponent(s);
      } catch {
        return s; // a malformed %-sequence must not blank the whole app
      }
    });

  const params = new URLSearchParams(search);

  let idx = 0;
  let dataset: DatasetName = 'practice';
  if (segments[0] === 'practice' || segments[0] === 'final') {
    dataset = segments[0];
    idx = 1;
  }

  const section = segments[idx] || 'leads';
  const sub = segments[idx + 1] || null;

  let step: StepNum = 1;
  let inspectEntryId: string | null = null;
  let dossierMode: DossierMode = 'dossier';

  if (section === 'request') {
    step = 2;
  } else if (section === 'inspect') {
    step = 3;
    inspectEntryId = sub || params.get('entry') || null;
  } else if (section === 'dossier') {
    step = 4;
    dossierMode = sub === 'draft' ? 'draft' : 'dossier';
  } else {
    step = 1;
  }

  const rawDrawer = params.get('drawer');
  const drawer: DrawerMode =
    rawDrawer === 'ledger' || rawDrawer === 'records' || rawDrawer === 'dev' ? rawDrawer : null;
  const statsOpen = params.get('stats') === '1';

  const docId = step === 3 ? params.get('doc') || null : null;
  const record = drawer === 'records' ? params.get('record') || null : null;

  return {
    dataset,
    step,
    leadId: params.get('lead') || null,
    directEntryId: step === 2 ? params.get('entry') || null : null,
    inspectEntryId,
    docId,
    find: docId ? params.get('find') || null : null,
    record,
    recordFind: record ? params.get('recordFind') || null : null,
    dossierMode,
    drawer,
    statsOpen,
  };
}

export function buildUrl(route: RouteState): string {
  const ds = route.dataset === 'final' ? 'final' : 'practice';
  const params = new URLSearchParams();
  let path = `/${ds}/leads`;

  if (route.step === 2) {
    path = `/${ds}/request`;
    if (route.leadId) params.set('lead', route.leadId);
    if (route.directEntryId) params.set('entry', route.directEntryId);
  } else if (route.step === 3) {
    const entry = route.inspectEntryId || (ds === 'practice' ? DEFAULT_INSPECT_ENTRY : '');
    path = entry ? `/${ds}/inspect/${encodeURIComponent(entry)}` : `/${ds}/inspect`;
    if (route.leadId) params.set('lead', route.leadId);
    if (route.docId) {
      params.set('doc', route.docId);
      if (route.find) params.set('find', route.find);
    }
  } else if (route.step === 4) {
    path = route.dossierMode === 'draft' ? `/${ds}/dossier/draft` : `/${ds}/dossier`;
  }

  if (route.drawer) params.set('drawer', route.drawer);
  if (route.drawer === 'records' && route.record) {
    params.set('record', route.record);
    if (route.recordFind) params.set('recordFind', route.recordFind);
  }
  if (route.statsOpen) params.set('stats', '1');

  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

export function getDocumentTitle(route: RouteState): string {
  const dsLabel = route.dataset === 'final' ? 'Final' : 'Practice';
  if (route.drawer === 'ledger') return `Ledger Explorer · ${dsLabel} · Vouch`;
  if (route.drawer === 'records') return `Company Records · ${dsLabel} · Vouch`;
  if (route.drawer === 'dev') return `Dev Pipeline · ${dsLabel} · Vouch`;
  if (route.statsOpen) return `Ledger Statistics · ${dsLabel} · Vouch`;
  switch (route.step) {
    case 1:
      return `Leads · ${dsLabel} · Vouch`;
    case 2:
      return `Request Documents · ${dsLabel} · Vouch`;
    case 3:
      return `Inspect ${route.inspectEntryId || 'Evidence'} · ${dsLabel} · Vouch`;
    case 4:
      return `${route.dossierMode === 'draft' ? 'Draft Verdict' : 'Audit Dossiers'} · ${dsLabel} · Vouch`;
  }
}

export function isPlainLeftClick(e: React.MouseEvent): boolean {
  return !e.defaultPrevented && e.button === 0 && !e.metaKey && !e.altKey && !e.ctrlKey && !e.shiftKey;
}
