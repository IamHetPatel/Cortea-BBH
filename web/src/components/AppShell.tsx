import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import {
  AlertTriangle,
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

const PRIMARY_TABS = [
  { to: "/", label: "Investigate" },
  { to: "/evidence", label: "Ledger" },
  { to: "/requests", label: "Requests" },
];

const MODES: { id: WorkspaceMode; label: string }[] = [
  { id: "fixture", label: "Fixture" },
  { id: "practice-live", label: "Practice" },
  { id: "final-live", label: "Final" },
];

export function AppShell({
  usage,
  standingAccusations = 0,
  children,
}: {
  usage?: Usage;
  standingAccusations?: number;
  children: ReactNode;
}) {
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

  return (
    <div className="min-h-screen bg-paper text-ink">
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
          <div className="mx-auto flex max-w-[72rem] flex-wrap items-center justify-between gap-2">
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

      {/* Calm, minimal 56px top navigation bar */}
      <header className="sticky top-0 z-[var(--z-sticky-nav)] border-b border-rule bg-paper-2">
        <div className="mx-auto flex h-14 max-w-[72rem] items-center justify-between gap-2 px-3 sm:gap-4 sm:px-6">
          {/* Left: Official Cortea mark */}
          <NavLink to="/" className="flex shrink-0 items-center gap-2 text-ink no-underline">
            <CorteaLogo className="h-3.5 w-auto text-ink sm:h-4" />
            <span className="hidden h-3.5 w-px bg-rule sm:inline-block" aria-hidden="true" />
            <span className="hidden text-[var(--text-sm)] font-medium text-ink-2 sm:inline">
              Audit Clue
            </span>
          </NavLink>

          {/* Center: 3 primary workspace tabs */}
          <nav aria-label="Primary navigation" className="flex h-full items-center gap-2.5 sm:gap-7">
            {PRIMARY_TABS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                className={({ isActive }) =>
                  `relative flex h-full items-center text-[var(--text-xs)] font-medium no-underline transition-colors duration-[var(--dur-micro)] sm:text-[var(--text-sm)] ${
                    isActive ? "text-ink" : "text-muted hover:text-ink"
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <span>{item.label}</span>
                    {isActive && (
                      <span className="absolute inset-x-0 bottom-0 h-0.5 bg-accent" />
                    )}
                  </>
                )}
              </NavLink>
            ))}
          </nav>

          {/* Right: quiet metered units + Search + Workspace settings popover */}
          <div className="flex items-center gap-1 sm:gap-2">
            <Link
              to="/requests"
              className="hidden items-center gap-1.5 rounded-[var(--radius-chip)] border border-rule bg-paper px-2.5 py-1 text-[var(--text-xs)] text-ink-2 no-underline hover:border-rule-2 hover:text-ink sm:inline-flex"
              title="Metered PBC units spent"
            >
              <span className="num font-medium text-ink">{meteredUnits}</span>
              <span className="text-muted">units</span>
              {standingAccusations > 0 && (
                <>
                  <span className="h-3 w-px bg-rule" aria-hidden="true" />
                  <span className="num font-medium text-cool">{standingAccusations}</span>
                  <span className="text-muted">accused</span>
                </>
              )}
            </Link>

            <button
              type="button"
              onClick={() => setCommandPaletteOpen(true)}
              className="hidden h-8 w-8 items-center justify-center rounded-[var(--radius-pill)] border border-transparent text-muted transition-colors duration-[var(--dur-micro)] hover:border-rule hover:bg-paper hover:text-ink sm:inline-flex"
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
                className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-pill)] border border-transparent text-muted transition-colors duration-[var(--dur-micro)] hover:border-rule hover:bg-paper hover:text-ink"
              >
                <MoreHorizontal className="h-4 w-4" />
              </button>

              {menuOpen && (
                <div className="overlay-surface absolute right-0 mt-2 w-64 p-3 space-y-3 z-[var(--z-dropdown)]">
                  {/* API Mode */}
                  <div>
                    <p className="px-1.5 text-[var(--text-xs)] font-medium text-muted">
                      API mode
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

                  {/* Secondary views */}
                  <div className="border-t border-rule pt-2 space-y-0.5">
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

                  {/* Display & Demo toggles */}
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
      </header>

      {/* Spacious centred single-column canvas */}
      <main className="mx-auto max-w-[72rem] px-4 py-8 sm:px-6">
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
