import { useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  Command,
  Compass,
  FileSearch,
  GitFork,
  Keyboard,
  LayoutDashboard,
  ListChecks,
  Menu,
  Monitor,
  Moon,
  Palette,
  ShieldAlert,
  Sun,
  Trophy,
  Users,
  X,
} from "lucide-react";
import type { Usage, WorkspaceMode } from "@/api/types";
import { CommandPalette } from "@/components/CommandPalette";
import { CorteaLogo } from "@/components/CorteaLogo";
import { GuidedDemoOverlay } from "@/components/GuidedDemoOverlay";
import { useWorkspaceStore } from "@/store/workspaceStore";

const NAV_ITEMS = [
  { to: "/", label: "Command Center", icon: LayoutDashboard, ready: true },
  { to: "/people", label: "People and Dossiers", icon: Users, ready: true },
  { to: "/evidence", label: "Evidence and Ledger", icon: FileSearch, ready: true },
  { to: "/requests", label: "Request Planner", icon: ListChecks, ready: true },
  { to: "/scoreboard", label: "Scoreboard and Replay", icon: Trophy, ready: true },
  { to: "/graph", label: "Relationship Graph", icon: GitFork, ready: true },
  { to: "/design", label: "Design System", icon: Palette, ready: true },
];

const MODES: { id: WorkspaceMode; label: string }[] = [
  { id: "fixture", label: "Fixture" },
  { id: "practice-live", label: "Practice-live" },
  { id: "final-live", label: "Final-live" },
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
    navOpen,
    setNavOpen,
    setCommandPaletteOpen,
    setShortcutsOpen,
    guidedDemoOpen,
    setGuidedDemoOpen,
    setGuidedDemoStep,
  } = useWorkspaceStore();

  const [finalConfirmOpen, setFinalConfirmOpen] = useState(false);
  const [finalConfirmInput, setFinalConfirmInput] = useState("");

  function handleModeSelect(target: WorkspaceMode) {
    if (target === "final-live" && mode !== "final-live") {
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

  const reqMin = usage?.requestsThisMinute ?? 0;
  const maxReqMin = usage?.maxRequestsPerMinute ?? 60;
  const inFlight = usage?.inFlight ?? 0;
  const maxInFlight = usage?.maxInFlight ?? 4;
  const meteredUnits = mode === "fixture" ? 0 : (usage?.meteredUnits ?? 0);
  const isBackoff = Boolean(usage?.retryAfterSeconds && usage.retryAfterSeconds > 0);

  return (
    <div className="min-h-screen bg-paper text-ink">
      {/* Persistent live-mode safety banner */}
      {mode !== "fixture" && (
        <div
          role="status"
          className={`border-b px-4 py-2 text-[var(--text-sm)] font-medium ${
            mode === "final-live"
              ? "border-bad bg-bad-soft text-bad"
              : "border-accent bg-accent-soft text-accent"
          }`}
        >
          <div className="mx-auto flex max-w-[var(--container)] flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span>
                {mode === "final-live"
                  ? "Final-live mode active: every PBC request spends scored units and accusations stand until withdrawn."
                  : "Practice-live mode active: requests hit the Cortea practice API (Anron Manufacturing, instant feedback)."}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setMode("fixture")}
              className="btn min-h-[1.75rem] px-2.5 py-1 text-[var(--text-xs)]"
            >
              Return to Fixture mode
            </button>
          </div>
        </div>
      )}

      {/* Compact top bar */}
      <header className="sticky top-0 z-[var(--z-sticky-nav)] border-b border-rule bg-paper-2">
        <div className="mx-auto flex max-w-[var(--container)] flex-wrap items-center justify-between gap-3 px-4 py-2.5 lg:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setNavOpen(!navOpen)}
              className="btn lg:hidden"
              aria-label={navOpen ? "Close navigation menu" : "Open navigation menu"}
              aria-expanded={navOpen}
            >
              {navOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </button>
            <NavLink to="/" className="flex items-center gap-2.5 text-ink no-underline">
              <CorteaLogo className="h-5 w-auto text-ink" />
              <span className="h-4 w-px bg-rule" aria-hidden="true" />
              <span className="text-[var(--text-sm)] font-medium tracking-[-0.02em] text-ink-2">
                Audit Clue
              </span>
            </NavLink>
          </div>

          {/* Mode switch */}
          <div
            role="group"
            aria-label="Workspace API mode"
            className="inline-flex items-center rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-0.5"
          >
            {MODES.map((item) => {
              const active = mode === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleModeSelect(item.id)}
                  aria-pressed={active}
                  className={`min-h-[1.875rem] rounded-[var(--radius-chip)] px-2.5 py-1 text-[var(--text-xs)] font-medium transition-colors duration-[var(--dur-micro)] ${
                    active
                      ? item.id === "final-live"
                        ? "bg-bad-soft text-bad"
                        : item.id === "practice-live"
                          ? "bg-accent text-accent-ink"
                          : "bg-paper-2 text-ink"
                      : "text-muted hover:text-ink"
                  }`}
                >
                  {item.label}
                </button>
              );
            })}
          </div>

          {/* Telemetry & view controls */}
          <div className="flex flex-wrap items-center gap-2">
            <div
              className="inline-flex items-center gap-2 rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)]"
              title="Metered document request units"
            >
              <span className="text-muted">Units</span>
              <span className="num font-medium text-ink">{meteredUnits}</span>
            </div>

            <div
              className="hidden items-center gap-2 rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] sm:inline-flex"
              title="Standing accusations"
            >
              <span className="text-muted">Accused</span>
              <span className="num font-medium text-ink">{standingAccusations}</span>
            </div>

            <div
              className={`hidden items-center gap-1.5 rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] md:inline-flex ${
                isBackoff
                  ? "border-bad bg-bad-soft text-bad"
                  : "border-rule bg-paper-3 text-ink-2"
              }`}
              title="API rate limit window and concurrency"
            >
              <Activity className="h-3.5 w-3.5 shrink-0 text-cool" aria-hidden="true" />
              {isBackoff ? (
                <span>429 retry {usage?.retryAfterSeconds}s</span>
              ) : (
                <span>
                  {reqMin}/{maxReqMin} min, {inFlight}/{maxInFlight} in flight
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={() => setCommandPaletteOpen(true)}
              className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
              title="Open command palette (Cmd/Ctrl+K)"
              aria-label="Open command palette"
            >
              <Command className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="hidden xl:inline">Search</span>
            </button>

            <button
              type="button"
              onClick={() => {
                if (!guidedDemoOpen) setGuidedDemoStep(0);
                setGuidedDemoOpen(!guidedDemoOpen);
              }}
              aria-pressed={guidedDemoOpen}
              className={`btn min-h-[2rem] px-2.5 text-[var(--text-xs)] ${
                guidedDemoOpen ? "border-accent bg-accent-soft text-accent" : ""
              }`}
              title="Toggle 2-minute Guided Demo walkthrough"
            >
              <Compass className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="hidden xl:inline">Demo</span>
            </button>

            <button
              type="button"
              onClick={() => setShortcutsOpen(true)}
              className="btn hidden min-h-[2rem] px-2 text-[var(--text-xs)] sm:inline-flex"
              title="Keyboard shortcuts (?)"
              aria-label="Keyboard shortcuts"
            >
              <Keyboard className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            </button>

            <button
              type="button"
              onClick={togglePresentationMode}
              aria-pressed={presentationMode}
              className={`btn min-h-[2rem] px-2.5 text-[var(--text-xs)] ${
                presentationMode ? "border-accent bg-accent-soft text-accent" : ""
              }`}
              title="Toggle 125% stage presentation scale"
            >
              <Monitor className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="hidden xl:inline">Stage 125%</span>
            </button>

            <button
              type="button"
              onClick={toggleColorMode}
              className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
              aria-label={`Switch to ${colorMode === "dark" ? "paper light" : "graphite dark"} mode`}
              title="Switch between Graphite (dark) and Paper (light)"
            >
              {colorMode === "dark" ? (
                <>
                  <Sun className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span className="hidden sm:inline">Paper</span>
                </>
              ) : (
                <>
                  <Moon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span className="hidden sm:inline">Graphite</span>
                </>
              )}
            </button>
          </div>
        </div>
      </header>

      {/* Main layout: collapsible rail + workspace */}
      <div className="mx-auto grid max-w-[var(--container)] grid-cols-1 lg:grid-cols-[14rem_minmax(0,1fr)]">
        {/* Navigation rail */}
        <aside
          aria-label="Workspace navigation"
          className={`${
            navOpen ? "block" : "hidden"
          } border-b border-rule bg-paper-2 lg:block lg:min-h-[calc(100vh-3.5rem)] lg:border-r lg:border-b-0`}
        >
          <nav className="flex flex-col gap-1 p-3">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              if (!item.ready) {
                return (
                  <span
                    key={item.to}
                    aria-disabled="true"
                    className="flex min-h-[2.375rem] cursor-not-allowed items-center justify-between rounded-[var(--radius-pill)] border border-transparent px-3 py-2 text-[var(--text-sm)] font-medium text-muted opacity-65"
                  >
                    <span className="flex items-center gap-2.5">
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      <span>{item.label}</span>
                    </span>
                    <span className="text-[var(--text-xs)] text-muted">Soon</span>
                  </span>
                );
              }
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === "/"}
                  onClick={() => setNavOpen(false)}
                  className={({ isActive }) =>
                    `flex min-h-[2.375rem] items-center justify-between rounded-[var(--radius-pill)] border px-3 py-2 text-[var(--text-sm)] font-medium no-underline transition-colors duration-[var(--dur-micro)] ${
                      isActive
                        ? "border-accent bg-accent-soft text-accent"
                        : "border-transparent text-ink-2 hover:border-rule hover:bg-paper-3 hover:text-ink"
                    }`
                  }
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{item.label}</span>
                  </span>
                </NavLink>
              );
            })}
          </nav>

          <div className="mx-3 mt-4 border-t border-rule pt-3 text-[var(--text-xs)] text-muted">
            <p className="text-ink-2 font-medium">Audit principle</p>
            <p className="mt-1 leading-relaxed">
              Suspicion is a lead, not a verdict. Every finding links from conclusion to ledger entry to source document.
            </p>
          </div>
        </aside>

        {/* Main content */}
        <main className="min-w-0 px-4 py-6 lg:px-8 lg:py-7">{children}</main>
      </div>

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
          <div className="overlay-surface w-full max-w-md p-5">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" aria-hidden="true" />
              <div className="min-w-0">
                <h2 id="final-confirm-title" className="text-[var(--text-lg)] text-ink">
                  Confirm Final-live mode
                </h2>
                <p className="mt-2 text-[var(--text-sm)] text-ink-2">
                  In Final-live mode, every PBC document request spends scored metered units and every accusation stands on the Final leaderboard until withdrawn.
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
                <div className="mt-4 flex items-center justify-end gap-2">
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
