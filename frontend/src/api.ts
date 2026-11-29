import type {
  Accusation,
  AccusationSafetyCheck,
  AutonomyMode,
  AutopilotProposalResponse,
  AutopilotStepResponse,
  DatasetName,
  EngineHypothesis,
  EngineKGCollision,
  EnginePlanRow,
  EngineSummary,
  EntryDetail,
  EvidenceGraph,
  LeadsResponse,
  LedgerEntry,
  OverviewData,
  PBCDocument,
  PipelineTrace,
  StaffMember,
  SystemStatus,
} from './types';

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const raw = await res.text();
      if (raw) {
        try {
          const data = JSON.parse(raw);
          msg = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data);
        } catch {
          msg = raw;
        }
      }
    } catch {
      // keep default HTTP status message
    }
    throw new Error(msg);
  }
  return res.json();
}

export const api = {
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

  fetchPBC: (ds: DatasetName, transaction_ids: string[]) =>
    apiFetch<{
      metered_units_spent_now: number;
      served_from_cache: string[];
      fetched_from_api: string[];
      documents: PBCDocument[];
      smoking_guns: any[];
    }>(`/api/datasets/${ds}/pbc`, {
      method: 'POST',
      body: JSON.stringify({ transaction_ids, download_docs: true }),
    }),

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
};
