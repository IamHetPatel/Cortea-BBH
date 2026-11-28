import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Compass,
  GitFork,
  Keyboard,
  Monitor,
  Moon,
  MoreHorizontal,
  Palette,
  Search,
  ShieldAlert,
  Sun,
  Trophy,
} from "lucide-react";
import type { Usage, WorkspaceMode } from "@/api/types";
import { CommandPalette } from "@/components/CommandPalette";
import { CorteaLogo } from "@/components/CorteaLogo";
import { GuidedDemoOverlay } from "@/components/GuidedDemoOverlay";
import { useWorkspaceStore } from "@/store/workspaceStore";

const FLOW_STEPS = [
  { to: "/evidence", label: "Scan" },
  { to: "/", label: "Leads" },
  { to: "/requests", label: "Verify" },
  { to: "/scoreboard", label: "Accuse" },
];

const MODES: { id: WorkspaceMode; label: string }[] = [
  { id: "fixture", label: "Fixture" },
  { id: "practice-live", label: "Practice" },
  { id: "final-live", label: "Final" },
];

export function AppShell({
  usage,
  children,
}: {
  usage?: Usage;
  standingAccusations?: number;
  children: ReactNode;
}) {
  const location = useLocation();
  const {
    mode,
    setMode,
    colorMode,
    toggleColorMode,
    presentationMode,
    togglePresentationMode,
    setCommandPaletteOpen,
    setShortcutsOpen,
    guidedDemoOpen,
    setGuidedDemoOpen,
    setGuidedDemoStep,
  } = useWorkspaceStore();

  const [menuOpen, setMenuOpen] = useState(false);
  const [finalConfirmOpen, setFinalConfirmOpen] = useState(false);
  const [finalConfirmInput, setFinalConfirmInput] = useState("");
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!menuOpen) return;
    function onDocClick(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [menuOpen]);

  function handleModeSelect(target: WorkspaceMode) {
    if (target === "final-live" && mode !== "final-live") {
      setMenuOpen(false);
      setFinalConfirmInput("");
      setFinalConfirmOpen(true);
      return;
    }
    setMode(target);
  }

  function confirmFinalMode() {
    if (finalConfirmInput.trim().toUpperCase() === "FINAL-LIVE") {
      setMode("final-live");
      setFinalConfirmOpen(false);
      setFinalConfirmInput("");
    }
  }

  const meteredUnits = mode === "fixture" ? 0 : (usage?.meteredUnits ?? 0);
  const baseline = usage?.naiveBaselineUnits ?? 45165;
  const isHomeWorkspace = location.pathname === "/";

  return (
    <div className="audit-canvas min-h-screen text-ink">
      {/* Persistent safety bar only in live API modes */}
      {mode !== "fixture" && (
        <div
          role="status"
          className={`border-b px-4 py-2 text-[var(--text-xs)] font-medium ${
            mode === "final-live"
              ? "border-bad bg-bad-soft text-bad"
              : "border-accent bg-accent-soft text-accent"
          }`}
        >
          <div className="mx-auto flex max-w-[82rem] flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                {mode === "final-live"
                  ? "Final-live active: PBC requests spend scored units and accusations stand until withdrawn."
                  : "Practice-live active: connected to Cortea practice API (instant feedback)."}
              </span>
            </span>
            <button
              type="button"
              onClick={() => setMode("fixture")}
              className="btn min-h-[1.75rem] px-2.5 py-0.5 text-[var(--text-xs)]"
            >
              Return to Fixture
            </button>
          </div>
        </div>
      )}

      {/* Calm editorial top bar */}
      <header className="sticky top-0 z-[var(--z-sticky-nav)] border-b border-rule bg-paper-2">
        <div className="mx-auto flex h-14 max-w-[82rem] items-center justify-between gap-2 px-4 sm:px-6">
          {/* Left: Cortea + Audit Clue */}
          <NavLink to="/" className="flex shrink-0 items-center gap-2 text-ink no-underline">
            <CorteaLogo className="h-3.5 w-auto text-ink sm:h-4" />
            <span className="hidden h-3.5 w-px bg-rule sm:inline-block" aria-hidden="true" />
            <span className="text-[var(--text-sm)] font-medium tracking-[-0.02em] text-ink">
              Audit Clue
            </span>
          </NavLink>

          {/* Center: Engagement + Session pill */}
          <div className="hidden items-center gap-2.5 md:flex">
            <span className="text-[var(--text-sm)] font-medium text-ink">
              {mode === "final-live"
                ? "Final Engagement"
                : "Anron Manufacturing (2025)"}
            </span>
            <span className="inline-flex items-center rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] font-medium text-ink-2">
              Session: {mode === "fixture" ? "Fixture" : mode === "practice-live" ? "Practice" : "Final Live"}
            </span>
          </div>

          {/* Right: PBC Units counter + Search + Workspace popover */}
          <div className="flex items-center gap-1.5 sm:gap-2">
            <Link
              to="/requests"
              className="measured inline-flex min-h-[2rem] items-center whitespace-nowrap rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] font-medium text-ink no-underline hover:border-rule-2"
              title="Metered PBC units spent vs naive baseline"
            >
              <span>{meteredUnits}</span>
              <span className="hidden sm:inline">&nbsp;/ {baseline.toLocaleString()}</span>
              <span>&nbsp;PBC Units</span>
            </Link>

            <button
              type="button"
              onClick={() => setCommandPaletteOpen(true)}
              className="hidden h-8 w-8 items-center justify-center rounded-[var(--radius-pill)] border border-transparent text-muted transition-colors duration-[var(--dur-micro)] hover:border-rule hover:bg-paper-3 hover:text-ink sm:inline-flex"
              aria-label="Search workspace (Cmd+K)"
              title="Search (Cmd/Ctrl+K)"
            >
              <Search className="h-4 w-4" />
            </button>

            <div className="relative" ref={menuRef}>
              <button
                type="button"
                onClick={() => setMenuOpen(!menuOpen)}
                aria-expanded={menuOpen}
                aria-label="Workspace settings and tools"
                className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-pill)] border border-transparent text-muted transition-colors duration-[var(--dur-micro)] hover:border-rule hover:bg-paper-3 hover:text-ink"
              >
                <MoreHorizontal className="h-4 w-4" />
              </button>

              {menuOpen && (
                <div className="overlay-surface absolute right-0 mt-2 w-64 p-3 space-y-3 z-[var(--z-dropdown)]">
                  <div>
                    <p className="px-1.5 text-[var(--text-xs)] font-medium text-muted">
                      Session mode
                    </p>
                    <div className="mt-1.5 grid grid-cols-3 gap-1 rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-0.5">
                      {MODES.map((m) => {
                        const active = mode === m.id;
                        return (
                          <button
                            key={m.id}
                            type="button"
                            onClick={() => handleModeSelect(m.id)}
                            className={`min-h-[1.875rem] rounded-[var(--radius-chip)] px-2 py-1 text-[var(--text-xs)] font-medium ${
                              active
                                ? m.id === "final-live"
                                  ? "bg-bad-soft text-bad"
                                  : m.id === "practice-live"
                                    ? "bg-accent text-accent-ink"
                                    : "bg-paper-2 text-ink"
                                : "text-muted hover:text-ink"
                            }`}
                          >
                            {m.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="border-t border-rule pt-2 space-y-0.5">
                    <Link
                      to="/people"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <Search className="h-4 w-4 text-cool" aria-hidden="true" />
                      <span>Full Staff Directory (351)</span>
                    </Link>
                    <Link
                      to="/scoreboard"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <Trophy className="h-4 w-4 text-cool" aria-hidden="true" />
                      <span>Scoreboard and Replay</span>
                    </Link>
                    <Link
                      to="/graph"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <GitFork className="h-4 w-4 text-cool" aria-hidden="true" />
                      <span>Relationship Graph</span>
                    </Link>
                    <Link
                      to="/design"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <Palette className="h-4 w-4 text-muted" aria-hidden="true" />
                      <span>Design System</span>
                    </Link>
                  </div>

                  <div className="border-t border-rule pt-2 space-y-0.5">
                    <button
                      type="button"
                      onClick={() => {
                        if (!guidedDemoOpen) setGuidedDemoStep(0);
                        setGuidedDemoOpen(!guidedDemoOpen);
                        setMenuOpen(false);
                      }}
                      className="flex min-h-[2.25rem] w-full items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
                    >
                      <Compass className="h-4 w-4 text-accent" aria-hidden="true" />
                      <span>{guidedDemoOpen ? "Stop Guided Demo" : "Start Guided Demo"}</span>
                    </button>
                    <button
                      type="button"
                      onClick={toggleColorMode}
                      className="flex min-h-[2.25rem] w-full items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
                    >
                      {colorMode === "dark" ? (
                        <Sun className="h-4 w-4 text-muted" aria-hidden="true" />
                      ) : (
                        <Moon className="h-4 w-4 text-muted" aria-hidden="true" />
                      )}
                      <span>
                        {colorMode === "dark" ? "Paper (light)" : "Graphite (dark)"}
                      </span>
                    </button>
                    <button
                      type="button"
                      onClick={togglePresentationMode}
                      className="flex min-h-[2.25rem] w-full items-center justify-between rounded-[var(--radius-chip)] px-2 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
                    >
                      <span className="flex items-center gap-2.5">
                        <Monitor className="h-4 w-4 text-muted" aria-hidden="true" />
                        <span>Stage 125%</span>
                      </span>
                      <span className="text-[var(--text-xs)] text-muted">
                        {presentationMode ? "On" : "Off"}
                      </span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setShortcutsOpen(true);
                        setMenuOpen(false);
                      }}
                      className="flex min-h-[2.25rem] w-full items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
                    >
                      <Keyboard className="h-4 w-4 text-muted" aria-hidden="true" />
                      <span>Shortcuts (?)</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* 4-step workflow rail: Scan -> Leads -> Verify -> Accuse */}
        <nav
          aria-label="Investigation workflow steps"
          className="border-t border-rule bg-paper"
        >
          <div className="mx-auto flex h-10 max-w-[82rem] items-center justify-center gap-2 px-4 text-[var(--text-xs)] sm:gap-3">
            {FLOW_STEPS.map((step, idx) => (
              <div key={step.to} className="flex items-center gap-2 sm:gap-3">
                <NavLink
                  to={step.to}
                  end={step.to === "/"}
                  className={({ isActive }) =>
                    `inline-flex min-h-[2rem] items-center px-1.5 font-medium no-underline transition-colors duration-[var(--dur-micro)] ${
                      isActive
                        ? "text-ink underline decoration-accent decoration-2 underline-offset-4"
                        : "text-muted hover:text-ink"
                    }`
                  }
                >
                  {step.label}
                </NavLink>
                {idx < FLOW_STEPS.length - 1 && (
                  <ArrowRight className="h-3 w-3 text-muted" aria-hidden="true" />
                )}
              </div>
            ))}
          </div>
        </nav>
      </header>

      {/* Main workspace (home uses full-bleed split for docked dossier sidebar) */}
      <main
        className={
          isHomeWorkspace
            ? "mx-auto max-w-[82rem]"
            : "mx-auto max-w-[74rem] px-4 py-8 sm:px-6"
        }
      >
        {children}
      </main>

      <CommandPalette />
      <GuidedDemoOverlay />

      {/* Final-live typed confirmation dialog */}
      {finalConfirmOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="final-confirm-title"
          className="fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
          style={{ background: "var(--color-scrim)" }}
        >
          <div className="overlay-surface w-full max-w-md p-6">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" aria-hidden="true" />
              <div className="min-w-0">
                <h2 id="final-confirm-title" className="text-[var(--text-lg)] text-ink">
                  Confirm Final-live mode
                </h2>
                <p className="mt-2 text-[var(--text-sm)] text-ink-2">
                  Every PBC request spends scored metered units and every accusation stands until withdrawn.
                </p>
                <label
                  htmlFor="final-confirm-input"
                  className="mt-4 block text-[var(--text-xs)] font-medium text-muted"
                >
                  Type FINAL-LIVE to continue
                </label>
                <input
                  id="final-confirm-input"
                  type="text"
                  value={finalConfirmInput}
                  onChange={(e) => setFinalConfirmInput(e.target.value)}
                  placeholder="FINAL-LIVE"
                  className="console-input mt-1.5 font-mono"
                  autoFocus
                />
                <div className="mt-5 flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setFinalConfirmOpen(false)}
                    className="btn"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={confirmFinalMode}
                    disabled={finalConfirmInput.trim().toUpperCase() !== "FINAL-LIVE"}
                    className="btn btn-destructive"
                  >
                    Enable Final-live
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
