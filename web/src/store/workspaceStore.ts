import { create } from "zustand";
import type {
  Accusation,
  DatasetId,
  RequestQueueItem,
  WorkspaceMode,
} from "@/api/types";

export type ColorMode = "dark" | "light";

export interface SavedLedgerFilter {
  id: string;
  label: string;
  filter: string;
  query: string;
  source: string;
}

interface WorkspaceState {
  mode: WorkspaceMode;
  colorMode: ColorMode;
  presentationMode: boolean;
  includeSampleFixture: boolean;
  navOpen: boolean;
  commandPaletteOpen: boolean;
  shortcutsOpen: boolean;
  guidedDemoOpen: boolean;
  guidedDemoStep: number;
  reasoningDrafts: Record<string, string>;
  sessionAccusations: Record<string, Accusation>;
  pinnedEntries: string[];
  savedLedgerFilters: SavedLedgerFilter[];
  requestQueue: RequestQueueItem[];
  cachedEntryIds: string[];
  setMode: (mode: WorkspaceMode) => void;
  setColorMode: (colorMode: ColorMode) => void;
  toggleColorMode: () => void;
  togglePresentationMode: () => void;
  setIncludeSampleFixture: (enabled: boolean) => void;
  setNavOpen: (open: boolean) => void;
  setCommandPaletteOpen: (open: boolean) => void;
  setShortcutsOpen: (open: boolean) => void;
  setGuidedDemoOpen: (open: boolean) => void;
  setGuidedDemoStep: (step: number) => void;
  setReasoningDraft: (personId: string, text: string) => void;
  recordSessionAccusation: (accusation: Accusation) => void;
  withdrawSessionAccusation: (personId: string) => void;
  togglePinEntry: (entryNumber: string) => void;
  addSavedLedgerFilter: (filter: SavedLedgerFilter) => void;
  addToRequestQueue: (item: RequestQueueItem) => void;
  removeFromRequestQueue: (entryNumber: string) => void;
  updateRequestStatus: (
    entryNumbers: string[],
    status: RequestQueueItem["status"],
    idempotencyKey?: string,
  ) => void;
  activeDataset: () => DatasetId;
}

function readInitialColorMode(): ColorMode {
  if (typeof document !== "undefined") {
    const attr = document.documentElement.dataset.mode;
    if (attr === "light" || attr === "dark") return attr;
  }
  return "light";
}

const MODE_KEY = "cortea-workspace-mode";

/** Practice live survives a reload in the same tab; Final live never does (it needs the typed confirmation). */
function readInitialMode(): WorkspaceMode {
  try {
    return sessionStorage.getItem(MODE_KEY) === "practice-live" ? "practice-live" : "fixture";
  } catch {
    return "fixture";
  }
}

function readInitialPresentation(): boolean {
  if (typeof document !== "undefined") {
    return document.documentElement.dataset.presentation === "true";
  }
  return false;
}

export const useWorkspaceStore = create<WorkspaceState>((set, get) => ({
  mode: readInitialMode(),
  colorMode: readInitialColorMode(),
  presentationMode: readInitialPresentation(),
  includeSampleFixture: false,
  navOpen: false,
  commandPaletteOpen: false,
  shortcutsOpen: false,
  guidedDemoOpen: false,
  guidedDemoStep: 0,
  reasoningDrafts: {},
  sessionAccusations: {},
  pinnedEntries: [],
  savedLedgerFilters: [],
  requestQueue: [],
  cachedEntryIds: ["FIXTURE-0001"],

  setMode: (mode) => {
    try {
      sessionStorage.setItem(MODE_KEY, mode === "practice-live" ? "practice-live" : "fixture");
    } catch {
      // private contexts: the mode simply resets on reload
    }
    set({ mode });
  },

  setColorMode: (colorMode) => {
    if (typeof document !== "undefined") {
      document.documentElement.dataset.mode = colorMode;
      try {
        localStorage.setItem("cortea-mode", colorMode);
      } catch {
        // Ignore storage errors in private contexts
      }
    }
    set({ colorMode });
  },

  toggleColorMode: () => {
    const next: ColorMode = get().colorMode === "dark" ? "light" : "dark";
    get().setColorMode(next);
  },

  togglePresentationMode: () => {
    const next = !get().presentationMode;
    if (typeof document !== "undefined") {
      document.documentElement.dataset.presentation = next ? "true" : "false";
      try {
        localStorage.setItem("cortea-presentation", next ? "true" : "false");
      } catch {
        // Ignore storage errors
      }
    }
    set({ presentationMode: next });
  },

  setIncludeSampleFixture: (includeSampleFixture) =>
    set({ includeSampleFixture }),

  setNavOpen: (navOpen) => set({ navOpen }),

  setCommandPaletteOpen: (commandPaletteOpen) => set({ commandPaletteOpen }),

  setShortcutsOpen: (shortcutsOpen) => set({ shortcutsOpen }),

  setGuidedDemoOpen: (guidedDemoOpen) => set({ guidedDemoOpen }),

  setGuidedDemoStep: (guidedDemoStep) => set({ guidedDemoStep }),

  setReasoningDraft: (personId, text) =>
    set((state) => ({
      reasoningDrafts: { ...state.reasoningDrafts, [personId]: text },
    })),

  recordSessionAccusation: (accusation) =>
    set((state) => ({
      sessionAccusations: {
        ...state.sessionAccusations,
        [accusation.personId]: accusation,
      },
    })),

  withdrawSessionAccusation: (personId) =>
    set((state) => {
      const existing = state.sessionAccusations[personId];
      if (!existing) return state;
      return {
        sessionAccusations: {
          ...state.sessionAccusations,
          [personId]: { ...existing, status: "withdrawn" },
        },
      };
    }),

  togglePinEntry: (entryNumber) =>
    set((state) => ({
      pinnedEntries: state.pinnedEntries.includes(entryNumber)
        ? state.pinnedEntries.filter((id) => id !== entryNumber)
        : [entryNumber, ...state.pinnedEntries].slice(0, 10),
    })),

  addSavedLedgerFilter: (filter) =>
    set((state) => ({
      savedLedgerFilters: [filter, ...state.savedLedgerFilters].slice(0, 8),
    })),

  addToRequestQueue: (item) =>
    set((state) => {
      if (state.requestQueue.some((q) => q.entryNumber === item.entryNumber)) {
        return state;
      }
      const isCached = state.cachedEntryIds.includes(item.entryNumber);
      return {
        requestQueue: [
          { ...item, status: isCached ? "cached" : item.status },
          ...state.requestQueue,
        ],
      };
    }),

  removeFromRequestQueue: (entryNumber) =>
    set((state) => ({
      requestQueue: state.requestQueue.filter(
        (q) => q.entryNumber !== entryNumber,
      ),
    })),

  updateRequestStatus: (entryNumbers, status, idempotencyKey) =>
    set((state) => {
      const targetSet = new Set(entryNumbers);
      const nextCached =
        status === "received"
          ? Array.from(new Set([...state.cachedEntryIds, ...entryNumbers]))
          : state.cachedEntryIds;
      return {
        cachedEntryIds: nextCached,
        requestQueue: state.requestQueue.map((q) =>
          targetSet.has(q.entryNumber)
            ? {
                ...q,
                status,
                idempotencyKey: idempotencyKey ?? q.idempotencyKey,
                requestedAt: new Date().toISOString(),
              }
            : q,
        ),
      };
    }),

  activeDataset: () => (get().mode === "final-live" ? "final" : "practice"),
}));
