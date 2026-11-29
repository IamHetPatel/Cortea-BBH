import type {
  Accusation,
  AccusationSafetyCheck,
  AuditorUser,
  AuthConfig,
  AutonomyMode,
  AutopilotProposalResponse,
  AutopilotStepResponse,
  ClickHouseOlapAnalytics,
  ClickHouseQueryResult,
  DatasetName,
  EngineHypothesis,
  EngineKGCollision,
  EnginePlanRow,
  EngineSummary,
  EntryDetail,
  FileSearchResponse,
  EvidenceGraph,
  LeadsResponse,
  LedgerEntry,
  OAuthAuthorizeResponse,
  OAuthTokenResponse,
  OAuthVerifyResponse,
  OverviewData,
  PartnersStatus,
  PBCDocument,
  PipelineTrace,
  StaffMember,
  SystemStatus,
  VonageChannel,
} from './types';

let _accessToken: string | null = null;
let _onUnauthorized: (() => void) | null = null;

export function setAuthToken(token: string | null): void {
  _accessToken = token;
}

export function getAuthToken(): string | null {
  return _accessToken;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  _onUnauthorized = handler;
}

function toBase64Url(bytes: Uint8Array): string {
  let str = '';
  for (let i = 0; i < bytes.length; i += 1) {
    str += String.fromCharCode(bytes[i]);
  }
  return btoa(str).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

export async function generatePkcePair(): Promise<{
  verifier: string;
  challenge: string;
  method: 'S256' | 'plain';
  state: string;
}> {
  const randomBytes = new Uint8Array(32);
  const stateBytes = new Uint8Array(16);
  window.crypto.getRandomValues(randomBytes);
  window.crypto.getRandomValues(stateBytes);
  const verifier = toBase64Url(randomBytes);
  const state = toBase64Url(stateBytes);

  if (window.crypto?.subtle) {
    const digest = await window.crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    return {
      verifier,
      challenge: toBase64Url(new Uint8Array(digest)),
      method: 'S256',
      state,
    };
  }
  return { verifier, challenge: verifier, method: 'plain', state };
}

/** Team rule: one PBC request may carry at most this many transaction ids (1 unit each). */
export const MAX_PBC_IDS_PER_REQUEST = 3;

/** Minimum length of a typed reason to file an accusation the safety gate flagged. */
export const MIN_OVERRIDE_REASON_CHARS = 20;

/** Structured 409 body returned when the server-side accusation gate refuses to file. */
export interface AccusationGateDetail {
  code: 'accusation_gate_blocked' | 'already_accused' | string;
  message: string;
  blockers: string[];
  engine_status: string | null;
}

/** Error thrown by every api.* call; keeps the HTTP status and any structured `detail`. */
export class ApiError extends Error {
  status: number;
  code?: string;
  blockers: string[];
  engineStatus: string | null;

  constructor(
    message: string,
    status: number,
    opts?: { code?: string; blockers?: string[]; engineStatus?: string | null },
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = opts?.code;
    this.blockers = opts?.blockers ?? [];
    this.engineStatus = opts?.engineStatus ?? null;
  }
}

/** Returns the gate detail when `err` is the server's 409 accusation refusal, otherwise null. */
export function getAccusationGateBlock(err: unknown): AccusationGateDetail | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  return {
    code: err.code || 'accusation_gate_blocked',
    message: err.message,
    blockers: err.blockers,
    engine_status: err.engineStatus,
  };
}

/** FastAPI validation errors arrive as `detail: [{msg, loc}]`; turn them into one readable line. */
function formatValidationDetail(items: unknown[]): string {
  const msgs = items
    .map((it) => {
      if (it && typeof it === 'object' && typeof (it as { msg?: unknown }).msg === 'string') {
        return String((it as { msg: string }).msg).replace(/^Value error,\s*/i, '');
      }
      return typeof it === 'string' ? it : '';
    })
    .filter(Boolean);
  return msgs.length > 0 ? msgs.join('; ') : JSON.stringify(items);
}

async function apiFetch<T>(url: string, init?: RequestInit, opts?: { skipAuthEvent?: boolean }): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init?.headers as Record<string, string>) || {}),
  };
  if (_accessToken && !headers.Authorization) {
    headers.Authorization = `Bearer ${_accessToken}`;
  }
  const res = await fetch(url, {
    credentials: 'include',
    ...init,
    headers,
  });
  if (!res.ok) {
    if (res.status === 401 && !opts?.skipAuthEvent && !url.startsWith('/api/auth/')) {
      _accessToken = null;
      _onUnauthorized?.();
    }
    let msg = `HTTP ${res.status}`;
    let errorCode: string | undefined;
    let blockers: string[] = [];
    let engineStatus: string | null = null;
    try {
      const raw = await res.text();
      if (raw) {
        try {
          const data = JSON.parse(raw);
          const det = data?.detail ?? data;
          if (typeof det === 'string') {
            msg = det;
          } else if (Array.isArray(det)) {
            msg = formatValidationDetail(det);
          } else if (det && typeof det === 'object' && typeof det.message === 'string') {
            msg = det.message;
            if (typeof det.code === 'string') errorCode = det.code;
            if (Array.isArray(det.blockers)) {
              blockers = det.blockers.filter((b: unknown): b is string => typeof b === 'string' && b.trim() !== '');
            }
            if (typeof det.engine_status === 'string') engineStatus = det.engine_status;
          } else {
            msg = JSON.stringify(det);
          }
        } catch {
          msg = raw;
        }
      }
    } catch {
      // keep default HTTP status message
    }
    throw new ApiError(msg, res.status, { code: errorCode, blockers, engineStatus });
  }
  return res.json();
}

export const api = {
  auth: {
    getConfig: () => apiFetch<AuthConfig>('/api/auth/config', undefined, { skipAuthEvent: true }),

    me: () => apiFetch<{ authenticated: boolean; user: AuditorUser }>('/api/auth/me', undefined, { skipAuthEvent: true }),

    authorize: (payload: {
      name: string;
      email?: string;
      phone?: string;
      channel?: VonageChannel;
      state?: string;
      code_challenge?: string;
      code_challenge_method?: 'S256' | 'plain';
    }) =>
      apiFetch<OAuthAuthorizeResponse>(
        '/api/auth/oauth/authorize',
        { method: 'POST', body: JSON.stringify(payload) },
        { skipAuthEvent: true },
      ),

    resend: (payload: { request_id: string; state?: string; channel?: VonageChannel }) =>
      apiFetch<OAuthAuthorizeResponse>(
        '/api/auth/oauth/resend',
        { method: 'POST', body: JSON.stringify(payload) },
        { skipAuthEvent: true },
      ),

    verify: (payload: { request_id: string; state?: string; code: string }) =>
      apiFetch<OAuthVerifyResponse>(
        '/api/auth/oauth/verify',
        { method: 'POST', body: JSON.stringify(payload) },
        { skipAuthEvent: true },
      ),

    exchangeToken: (payload: { grant_type?: 'authorization_code'; code: string; code_verifier?: string }) =>
      apiFetch<OAuthTokenResponse>(
        '/api/auth/oauth/token',
        {
          method: 'POST',
          body: JSON.stringify({ grant_type: 'authorization_code', ...payload }),
        },
        { skipAuthEvent: true },
      ),

    devSkip: (payload?: { name?: string; email?: string }) =>
      apiFetch<OAuthTokenResponse>(
        '/api/auth/dev-skip',
        { method: 'POST', body: JSON.stringify(payload || {}) },
        { skipAuthEvent: true },
      ),

    logout: () =>
      apiFetch<{ status: string }>('/api/auth/logout', { method: 'POST' }, { skipAuthEvent: true }),
  },

  getStatus: () => apiFetch<SystemStatus>('/api/status'),

  setBlockApiRequests: (blocked: boolean) =>
    apiFetch<{ block_api_requests: boolean }>('/api/dev/block-api', {
      method: 'POST',
      body: JSON.stringify({ blocked }),
    }),

  syncDataset: (ds: DatasetName, rebuild = false) =>
    apiFetch<{ sync: any; elapsed_seconds: number; overview: OverviewData }>(
      `/api/datasets/${ds}/sync?rebuild=${rebuild}`,
      { method: 'POST' },
    ),

  getOverview: (ds: DatasetName) => apiFetch<OverviewData>(`/api/datasets/${ds}/overview`),

  getStatistics: (ds: DatasetName) => apiFetch<any>(`/api/datasets/${ds}/statistics`),

  getPipeline: (ds: DatasetName) => apiFetch<PipelineTrace>(`/api/datasets/${ds}/pipeline`),

  getLeads: (ds: DatasetName, params?: { category?: string; severity?: string; q?: string; refresh?: boolean }) => {
    const sp = new URLSearchParams();
    if (params?.category) sp.set('category', params.category);
    if (params?.severity) sp.set('severity', params.severity);
    if (params?.q) sp.set('q', params.q);
    if (params?.refresh) sp.set('refresh', 'true');
    const qs = sp.toString();
    return apiFetch<LeadsResponse>(
      `/api/datasets/${ds}/leads${qs ? `?${qs}` : ''}`,
    );
  },

  searchLedger: (
    ds: DatasetName,
    params: {
      q?: string;
      source?: string;
      account?: string;
      preparer?: string;
      approver?: string;
      date_from?: string;
      date_to?: string;
      min_amount?: string;
      max_amount?: string;
      sort?: string;
      limit?: number;
      offset?: number;
    },
  ) => {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== '') sp.set(k, String(v));
    });
    return apiFetch<{ total: number; limit: number; offset: number; items: LedgerEntry[] }>(
      `/api/datasets/${ds}/ledger?${sp.toString()}`,
    );
  },

  getEntryDetail: (ds: DatasetName, entryId: string) =>
    apiFetch<EntryDetail>(`/api/datasets/${ds}/entries/${encodeURIComponent(entryId)}`),

  previewPBC: (ds: DatasetName, transaction_ids: string[]) =>
    apiFetch<{
      already_cached: string[];
      new_to_bill: string[];
      estimated_metered_units: number;
      units_saved_by_cache: number;
    }>(`/api/datasets/${ds}/pbc/preview`, {
      method: 'POST',
      body: JSON.stringify({ transaction_ids }),
    }),

  fetchPBC: (ds: DatasetName, transaction_ids: string[]) => {
    if (transaction_ids.length > MAX_PBC_IDS_PER_REQUEST) {
      return Promise.reject(
        new ApiError(`Up to ${MAX_PBC_IDS_PER_REQUEST} entries per request (1 unit each).`, 422),
      );
    }
    return apiFetch<{
      metered_units_spent_now: number;
      served_from_cache: string[];
      fetched_from_api: string[];
      documents: PBCDocument[];
      smoking_guns: any[];
    }>(`/api/datasets/${ds}/pbc`, {
      method: 'POST',
      body: JSON.stringify({ transaction_ids, download_docs: true }),
    });
  },

  getDocuments: (ds: DatasetName, params?: { q?: string; flagged_only?: boolean }) => {
    const sp = new URLSearchParams();
    if (params?.q) sp.set('q', params.q);
    if (params?.flagged_only) sp.set('flagged_only', 'true');
    const qs = sp.toString();
    return apiFetch<{ total: number; documents: PBCDocument[] }>(
      `/api/datasets/${ds}/documents${qs ? `?${qs}` : ''}`,
    );
  },

  getDocumentDetail: (ds: DatasetName, docId: string) =>
    apiFetch<PBCDocument>(`/api/datasets/${ds}/documents/${encodeURIComponent(docId)}`),

  analyzeDocumentAI: (ds: DatasetName, docId: string, force = false) =>
    apiFetch<{ document_id: string; filename: string; parsed: PBCDocument['parsed'] }>(
      `/api/datasets/${ds}/documents/${encodeURIComponent(docId)}/analyze?force=${force}`,
      { method: 'POST' },
    ),

  documentRawUrl: (ds: DatasetName, docId: string) =>
    `/api/datasets/${ds}/documents/${encodeURIComponent(docId)}/raw`,

  /** Full-text file search (0 units). `tx_ids: null` = all retrieved documents, `[]` = none. */
  searchFiles: (ds: DatasetName, body: { q: string; tx_ids: string[] | null; limit?: number }) =>
    apiFetch<FileSearchResponse>(`/api/datasets/${ds}/search`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getRecords: (ds: DatasetName, q = '') =>
    apiFetch<{ total: number; records: Record<string, string>[] }>(
      `/api/datasets/${ds}/records${q ? `?q=${encodeURIComponent(q)}` : ''}`,
    ),

  readRecordFile: (ds: DatasetName, path: string) =>
    apiFetch<{ path: string; size: number; kind: string; text: string }>(
      `/api/datasets/${ds}/records/file?path=${encodeURIComponent(path)}`,
    ),

  getGraph: (ds: DatasetName, params?: { tx_ids?: string; person_id?: string }) => {
    const sp = new URLSearchParams();
    if (params?.tx_ids) sp.set('tx_ids', params.tx_ids);
    if (params?.person_id) sp.set('person_id', params.person_id);
    const qs = sp.toString();
    return apiFetch<EvidenceGraph>(`/api/datasets/${ds}/graph${qs ? `?${qs}` : ''}`);
  },

  getStaff: (ds: DatasetName, q = '') =>
    apiFetch<{ total: number; staff: StaffMember[] }>(
      `/api/datasets/${ds}/staff${q ? `?q=${encodeURIComponent(q)}` : ''}`,
    ),

  getPersonProfile: (ds: DatasetName, personId: string) =>
    apiFetch<import('./types').PersonProfile>(
      `/api/datasets/${ds}/staff/${encodeURIComponent(personId)}`,
    ),

  getGlassBox: (ds: DatasetName) => apiFetch<any>(`/api/datasets/${ds}/glassbox`),

  getAccusations: (ds: DatasetName) =>
    apiFetch<{ accusations: Accusation[]; summary?: any }>(`/api/datasets/${ds}/accusations`),

  draftReasoning: (ds: DatasetName, payload: { person_id: string; transaction_ids: string[]; document_ids: string[] }) =>
    apiFetch<{ name: string; employee_id: string; total_amount: number; smoking_gun_count: number; reasoning: string }>(
      `/api/datasets/${ds}/accusations/draft`,
      { method: 'POST', body: JSON.stringify(payload) },
    ),

  preflightAccusation: (ds: DatasetName, payload: { person_id: string; transaction_ids: string[]; document_ids: string[] }) =>
    apiFetch<AccusationSafetyCheck>(
      `/api/datasets/${ds}/accusations/preflight`,
      { method: 'POST', body: JSON.stringify(payload) },
    ),

  submitAccusation: (
    ds: DatasetName,
    payload: {
      name: string;
      employee_id?: string | null;
      transaction_ids: string[];
      document_ids: string[];
      reasoning: string;
      /** Typed reason (>= 20 chars) to file even though the safety gate flagged it; logged server-side. */
      override_reason?: string;
    },
  ) =>
    apiFetch<any>(`/api/datasets/${ds}/accusations`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  withdrawAccusation: (ds: DatasetName, accusationId: string) =>
    apiFetch<any>(`/api/datasets/${ds}/accusations/${encodeURIComponent(accusationId)}`, {
      method: 'DELETE',
    }),

  getAutopilotProposal: (ds: DatasetName, excludeLeadIds: string[] = []) => {
    const qs = excludeLeadIds.length > 0 ? `?exclude=${encodeURIComponent(excludeLeadIds.join(','))}` : '';
    return apiFetch<AutopilotProposalResponse>(`/api/datasets/${ds}/autopilot/proposal${qs}`);
  },

  runAutopilotStep: (
    ds: DatasetName,
    payload: {
      mode: AutonomyMode;
      lead_id?: string | null;
      entry_id?: string | null;
      auto_submit_accusation?: boolean;
      require_multi_doc?: boolean;
      exclude_lead_ids?: string[];
    },
  ) =>
    apiFetch<AutopilotStepResponse>(`/api/datasets/${ds}/autopilot/step`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Deterministic 5-Slot Proof Engine & Knowledge Graph (`engine/`)
  getEngineSummary: (ds: DatasetName) =>
    apiFetch<EngineSummary>(`/api/datasets/${ds}/engine/summary`),

  getEngineHypotheses: (ds: DatasetName, params?: { status?: string; limit?: number }) => {
    const sp = new URLSearchParams();
    if (params?.status) sp.set('status', params.status);
    if (params?.limit) sp.set('limit', String(params.limit));
    const qs = sp.toString();
    return apiFetch<{
      ready: boolean;
      dataset: DatasetName;
      total: number;
      matched: number;
      hypotheses: EngineHypothesis[];
    }>(`/api/datasets/${ds}/engine/hypotheses${qs ? `?${qs}` : ''}`);
  },

  getEnginePlan: (ds: DatasetName, n = 15) =>
    apiFetch<{ ready: boolean; dataset: DatasetName; n: number; plan: EnginePlanRow[] }>(
      `/api/datasets/${ds}/engine/plan?n=${n}`,
    ),

  getEngineKGCollisions: (ds: DatasetName, params?: { person_id?: string; limit?: number; doc_only?: boolean }) => {
    const sp = new URLSearchParams();
    if (params?.person_id) sp.set('person_id', params.person_id);
    if (params?.limit) sp.set('limit', String(params.limit));
    if (params?.doc_only) sp.set('doc_only', 'true');
    const qs = sp.toString();
    return apiFetch<{
      ready: boolean;
      dataset: DatasetName;
      count: number;
      total: number;
      kg_counts: EngineSummary['kg_counts'];
      collisions: EngineKGCollision[];
    }>(`/api/datasets/${ds}/engine/kg/collisions${qs ? `?${qs}` : ''}`);
  },

  getEngineReasoning: (ds: DatasetName, hypothesisId: number, draft = false) =>
    apiFetch<{
      dataset: DatasetName;
      hypothesis_id: number;
      status: string | null;
      entry_numbers: string[];
      document_ids: string[];
      reasoning: string;
    }>(`/api/datasets/${ds}/engine/hypotheses/${hypothesisId}/reasoning?draft=${draft}`, {
      method: 'POST',
    }),

  refreshEngine: (ds: DatasetName, rebuild = false) =>
    apiFetch<{ ready: boolean; dataset: DatasetName; summary?: EngineSummary }>(
      `/api/datasets/${ds}/engine/refresh?rebuild=${rebuild}`,
      { method: 'POST' },
    ),

  // ClickHouse OLAP & Partner Stack
  getPartnersStatus: () => apiFetch<PartnersStatus>('/api/partners/status'),

  getClickHouseAnalytics: (ds: DatasetName, refresh = false) =>
    apiFetch<ClickHouseOlapAnalytics>(`/api/datasets/${ds}/clickhouse/analytics?refresh=${refresh}`),

  runClickHouseQuery: (ds: DatasetName, sql: string) =>
    apiFetch<ClickHouseQueryResult>(`/api/datasets/${ds}/clickhouse/query`, {
      method: 'POST',
      body: JSON.stringify({ sql }),
    }),
};
