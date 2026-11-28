import { create } from "zustand";

export type ColorMode = "light" | "dark";

interface UiState {
  colorMode: ColorMode;
  trayEntries: string[];
  activeEntryNumber: string | null;
  activeDocumentId: string | null;
  accuseHypothesisId: number | null;
  toggleColorMode: () => void;
  toggleTrayEntry: (entryNumber: string) => void;
  clearTray: () => void;
  openEntry: (entryNumber: string, documentId?: string | null) => void;
  closeEntry: () => void;
  openAccusation: (hypothesisId: number) => void;
  closeAccusation: () => void;
}

function initialColorMode(): ColorMode {
  if (typeof window === "undefined") return "light";
  const saved = window.localStorage.getItem("audit-clue-theme");
  const mode: ColorMode = saved === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-mode", mode);
  return mode;
}

export const useUiStore = create<UiState>((set) => ({
  colorMode: initialColorMode(),
  trayEntries: [],
  activeEntryNumber: null,
  activeDocumentId: null,
  accuseHypothesisId: null,

  toggleColorMode: () =>
    set((s) => {
      const next: ColorMode = s.colorMode === "light" ? "dark" : "light";
      document.documentElement.setAttribute("data-mode", next);
      window.localStorage.setItem("audit-clue-theme", next);
      return { colorMode: next };
    }),

  toggleTrayEntry: (entryNumber) =>
    set((s) => {
      if (s.trayEntries.includes(entryNumber)) {
        return { trayEntries: s.trayEntries.filter((id) => id !== entryNumber) };
      }
      if (s.trayEntries.length >= 3) {
        return { trayEntries: [...s.trayEntries.slice(1), entryNumber] };
      }
      return { trayEntries: [...s.trayEntries, entryNumber] };
    }),

  clearTray: () => set({ trayEntries: [] }),

  openEntry: (entryNumber, documentId = null) =>
    set({ activeEntryNumber: entryNumber, activeDocumentId: documentId }),

  closeEntry: () => set({ activeEntryNumber: null, activeDocumentId: null }),

  openAccusation: (hypothesisId) => set({ accuseHypothesisId: hypothesisId }),

  closeAccusation: () => set({ accuseHypothesisId: null }),
}));
