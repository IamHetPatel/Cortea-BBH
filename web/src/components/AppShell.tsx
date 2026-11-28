import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Compass,
  FileSearch,
  GitFork,
  Keyboard,
  ListChecks,
  Monitor,
  Moon,
  MoreHorizontal,
  Palette,
  Presentation,
  Search,
  ShieldAlert,
  Sun,
  Trophy,
  Users,
} from "lucide-react";
import type { Usage, WorkspaceMode } from "@/api/types";
import { CommandPalette } from "@/components/CommandPalette";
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

  function handleThemeToggle(e: ReactMouseEvent<HTMLButtonElement>) {
    const x = e.clientX || window.innerWidth - 40;
    const y = e.clientY || 28;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const doc = document as Document & {
      startViewTransition?: (cb: () => void) => { finished: Promise<void> };
    };
    if (!reduced && typeof doc.startViewTransition === "function") {
      document.documentElement.style.setProperty("--theme-x", `${x}px`);
      document.documentElement.style.setProperty("--theme-y", `${y}px`);
      document.documentElement.classList.add("ac-theme-transition");
      const vt = doc.startViewTransition(() => {
        toggleColorMode();
      });
      vt.finished.finally(() => {
        document.documentElement.classList.remove("ac-theme-transition");
      });
    } else {
      toggleColorMode();
    }
  }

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
  const totalEntries = usage?.naiveBaselineUnits ?? 45165;
  const reqMin = usage?.requestsThisMinute ?? 0;
  const maxReqMin = usage?.maxRequestsPerMinute ?? 60;
  const inFlight = usage?.inFlight ?? 0;
  const maxInFlight = usage?.maxInFlight ?? 4;
  const isHomeWorkspace = location.pathname === "/";

  const modeLabel =
    mode === "fixture"
      ? "Fixture"
      : mode === "practice-live"
        ? "Practice live"
        : "Final live";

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
                {usage?.liveApi === false
                  ? `${mode === "final-live" ? "Final" : "Practice"} live: real engine data, read-only. The engine was started without --live, so document requests and accusations are refused (0 units).`
                  : mode === "final-live"
                    ? "Final live active: PBC requests spend scored units and accusations stand until withdrawn."
                    : "Practice live active: connected to Cortea practice API (instant feedback)."}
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

      {/* Editorial top bar: serif Audit Clue left | dataset + session pill centre | mono units + Search + Session menu right */}
      <header className="ac-scroll-header sticky top-0 z-[var(--z-sticky-nav)] border-b border-rule bg-paper-2">
        <div className="mx-auto flex h-14 max-w-[82rem] items-center justify-between gap-2 px-4 sm:px-6">
          <NavLink
            to="/"
            className="editorial-serif shrink-0 text-[1.35rem] leading-none text-ink no-underline"
          >
            Audit Clue
          </NavLink>

          <div className="hidden items-center gap-2.5 md:flex">
            <span className="text-[var(--text-sm)] font-medium text-ink">
              {mode === "final-live"
                ? "Final Engagement"
                : "Anron Manufacturing (2025)"}
            </span>
            <span className="inline-flex items-center rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] font-medium text-ink-2">
              Session: {modeLabel}
            </span>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2">
            <Link
              to="/requests"
              className="measured inline-flex min-h-[2rem] items-center whitespace-nowrap rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1 text-[var(--text-xs)] font-medium text-ink no-underline hover:border-rule-2"
              title={`${meteredUnits} units used vs ${totalEntries.toLocaleString()} if requesting every ledger entry`}
            >
              {meteredUnits} units
            </Link>

            <button
              type="button"
              onClick={() => setCommandPaletteOpen(true)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-pill)] border border-transparent text-muted transition-colors duration-[var(--dur-micro)] hover:border-rule hover:bg-paper-3 hover:text-ink"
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
                aria-label="Session menu"
                className="inline-flex h-8 w-8 items-center justify-center rounded-[var(--radius-pill)] border border-transparent text-muted transition-colors duration-[var(--dur-micro)] hover:border-rule hover:bg-paper-3 hover:text-ink"
              >
                <MoreHorizontal className="h-4 w-4" />
              </button>

              {menuOpen && (
                <div className="overlay-surface ac-popover absolute right-0 mt-2 w-68 p-3 space-y-3 z-[var(--z-dropdown)]">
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
                                    ? "bg-accent-soft text-accent"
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

                  {/* Rate-limit telemetry inside Session menu */}
                  <div className="flex items-center gap-2 rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2.5 py-1.5 text-[var(--text-xs)] text-ink-2">
                    <Activity className="h-3.5 w-3.5 shrink-0 text-cool" aria-hidden="true" />
                    <span>
                      Rate limit: {reqMin}/{maxReqMin} min, {inFlight}/{maxInFlight} in flight
                    </span>
                  </div>

                  {/* Destinations */}
                  <div className="border-t border-rule pt-2 space-y-0.5">
                    <Link
                      to="/evidence"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <FileSearch className="h-4 w-4 text-cool" aria-hidden="true" />
                      <span>Ledger and Evidence</span>
                    </Link>
                    <Link
                      to="/requests"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <ListChecks className="h-4 w-4 text-cool" aria-hidden="true" />
                      <span>Document Requests</span>
                    </Link>
                    <Link
                      to="/people"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <Users className="h-4 w-4 text-cool" aria-hidden="true" />
                      <span>Staff Directory</span>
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
                      <span>Entity Graph</span>
                    </Link>
                    <Link
                      to="/present"
                      onClick={() => setMenuOpen(false)}
                      className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-ink no-underline hover:bg-paper-3"
                    >
                      <Presentation className="h-4 w-4 text-accent" aria-hidden="true" />
                      <span>Present a case</span>
                    </Link>
                    {import.meta.env.DEV && (
                      <Link
                        to="/design"
                        onClick={() => setMenuOpen(false)}
                        className="flex min-h-[2.25rem] items-center gap-2.5 rounded-[var(--radius-chip)] px-2 text-[var(--text-sm)] text-muted no-underline hover:bg-paper-3 hover:text-ink"
                      >
                        <Palette className="h-4 w-4" aria-hidden="true" />
                        <span>Design System (dev)</span>
                      </Link>
                    )}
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
                      <span>{guidedDemoOpen ? "Stop Demo mode" : "Start Demo mode"}</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleThemeToggle}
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

        {/* Quiet 4-step progress line: Scan -> Leads -> Verify -> Accuse */}
        <nav
          aria-label="Investigation progress"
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
                        ? "text-ink underline decoration-ink decoration-2 underline-offset-4"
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

      <main
        className={
          isHomeWorkspace
            ? "mx-auto max-w-[82rem]"
            : location.pathname === "/graph"
              ? "mx-auto max-w-[92rem] px-4 py-8 sm:px-6"
              : "mx-auto max-w-[74rem] px-4 py-8 sm:px-6"
        }
      >
        {children}
      </main>

      <CommandPalette />
      <GuidedDemoOverlay />

      {finalConfirmOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="final-confirm-title"
          className="ac-scrim fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
          style={{ background: "var(--color-scrim)" }}
        >
          <div className="overlay-surface ac-modal w-full max-w-md p-6">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-bad" aria-hidden="true" />
              <div className="min-w-0">
                <h2
                  id="final-confirm-title"
                  className="editorial-serif text-[var(--text-xl)] text-ink"
                >
                  Confirm Final live mode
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
                    className="btn btn-file-accusation"
                  >
                    Enable Final live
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
