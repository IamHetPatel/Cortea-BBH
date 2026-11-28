import type { MouseEvent as ReactMouseEvent, ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Moon, Sun } from "lucide-react";
import { engineApi } from "@/api/engine";
import { AccusationModal } from "@/components/AccusationModal";
import { EntryModal } from "@/components/EntryModal";
import { RequestTray } from "@/components/RequestTray";
import { useUiStore } from "@/store/uiStore";

const STEPS = [
  { to: "/evidence", label: "Scan" },
  { to: "/", label: "Leads" },
  { to: "/requests", label: "Verify" },
  { to: "/accusations", label: "Accuse" },
];

export function AppShell({ children }: { children: ReactNode }) {
  const location = useLocation();
  const { colorMode, toggleColorMode } = useUiStore();

  const { data: summary } = useQuery({
    queryKey: ["engine-summary"],
    queryFn: engineApi.getSummary,
    retry: 1,
  });

  function handleThemeToggle(e: ReactMouseEvent<HTMLButtonElement>) {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const doc = document as Document & {
      startViewTransition?: (cb: () => void) => { finished: Promise<void> };
    };
    if (reduced || !doc.startViewTransition) {
      toggleColorMode();
      return;
    }
    const root = document.documentElement;
    root.style.setProperty("--theme-x", `${e.clientX}px`);
    root.style.setProperty("--theme-y", `${e.clientY}px`);
    root.classList.add("ac-theme-transition");
    const vt = doc.startViewTransition(() => toggleColorMode());
    vt.finished.finally(() => root.classList.remove("ac-theme-transition"));
  }

  const datasetTitle =
    summary?.dataset === "final"
      ? "Final Dataset"
      : "Anron Manufacturing (2025)";
  const unitsSpent = summary?.units_spent ?? 0;
  const totalEntries = summary?.entries ?? 45165;

  return (
    <div className="audit-canvas min-h-screen text-ink flex flex-col">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-ink focus:px-3 focus:py-2 focus:text-xs focus:text-paper-2"
      >
        Skip to main content
      </a>

      {/* Minimal Top Bar */}
      <header className="ac-scroll-header sticky top-0 z-[var(--z-sticky)] border-b border-rule bg-paper-2/95 backdrop-blur-sm">
        <div className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-8">
          <Link
            to="/"
            className="editorial-serif min-h-[2rem] inline-flex items-center text-[1.25rem] text-ink no-underline whitespace-nowrap"
          >
            Audit Clue
          </Link>

          <div className="hidden items-center gap-2.5 md:flex">
            <span className="text-[var(--text-sm)] font-medium text-ink">
              {datasetTitle}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] font-medium text-ink-2 whitespace-nowrap">
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  summary ? "bg-ok" : "bg-bad"
                }`}
                aria-hidden="true"
              />
              <span>{summary ? `Engine: ${summary.dataset}` : "Engine offline"}</span>
            </span>
          </div>

          <div className="flex items-center gap-2">
            <span
              title={`${unitsSpent.toLocaleString()} units spent vs requesting all ${totalEntries.toLocaleString()} entries`}
              className="measured inline-flex min-h-[2rem] items-center rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] text-ink whitespace-nowrap"
            >
              {unitsSpent.toLocaleString()} units
            </span>

            <button
              type="button"
              onClick={handleThemeToggle}
              className="btn min-h-[2rem] px-2.5"
              aria-label={colorMode === "light" ? "Switch to dark theme" : "Switch to paper theme"}
              title={colorMode === "light" ? "Dark theme" : "Paper theme"}
            >
              {colorMode === "light" ? (
                <Moon className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Sun className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>
        </div>

        {/* Quiet 4-step workflow rail */}
        <nav
          aria-label="Investigation stages"
          className="border-t border-rule/70 bg-paper/80"
        >
          <div className="mx-auto flex max-w-[1440px] items-center justify-center gap-2 px-4 py-1.5 sm:gap-4">
            {STEPS.map((step, idx) => {
              const active =
                step.to === "/"
                  ? location.pathname === "/"
                  : location.pathname.startsWith(step.to);
              return (
                <div key={step.to} className="flex items-center gap-2 sm:gap-4">
                  <NavLink
                    to={step.to}
                    className={`relative min-h-[2rem] inline-flex items-center px-1.5 text-[var(--text-xs)] no-underline whitespace-nowrap transition-colors ${
                      active
                        ? "font-medium text-ink"
                        : "text-muted hover:text-ink"
                    }`}
                  >
                    <span>{step.label}</span>
                    {active && (
                      <span
                        className="absolute inset-x-0 bottom-0.5 h-[1.5px] bg-ink"
                        aria-hidden="true"
                      />
                    )}
                  </NavLink>
                  {idx < STEPS.length - 1 && (
                    <ArrowRight
                      className="h-3 w-3 text-rule-2 shrink-0"
                      aria-hidden="true"
                    />
                  )}
                </div>
              );
            })}
          </div>
        </nav>
      </header>

      <main id="main-content" className="mx-auto w-full max-w-[1440px] flex-1">
        {children}
      </main>

      {/* Global Overlays & Floating Request Tray */}
      <RequestTray totalEntries={totalEntries} />
      <EntryModal />
      <AccusationModal />
    </div>
  );
}
