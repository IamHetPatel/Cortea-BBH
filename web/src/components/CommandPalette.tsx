import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Command,
  FileSearch,
  GitFork,
  Keyboard,
  LayoutDashboard,
  ListChecks,
  Monitor,
  Moon,
  Palette,
  Play,
  Presentation,
  Search,
  Sun,
  Trophy,
  User,
  Users,
  X,
} from "lucide-react";
import { getAdapter } from "@/api/client";
import { useWorkspaceStore } from "@/store/workspaceStore";

const ROUTES = [
  { label: "Command Center", path: "/", shortcut: "g c", icon: LayoutDashboard },
  { label: "People and Case Dossiers", path: "/people", shortcut: "g p", icon: Users },
  { label: "Evidence Viewer and Ledger Explorer", path: "/evidence", shortcut: "g e", icon: FileSearch },
  { label: "Request Planner", path: "/requests", shortcut: "g r", icon: ListChecks },
  { label: "Scoreboard and Replay", path: "/scoreboard", shortcut: "g s", icon: Trophy },
  { label: "Entity Graph", path: "/graph", shortcut: "g g", icon: GitFork },
  { label: "Present a case (conclusion to source)", path: "/present", shortcut: "g v", icon: Presentation },
  { label: "Design System", path: "/design", shortcut: "g d", icon: Palette },
];

export function CommandPalette() {
  const navigate = useNavigate();
  const {
    mode,
    colorMode,
    toggleColorMode,
    presentationMode,
    togglePresentationMode,
    commandPaletteOpen,
    setCommandPaletteOpen,
    shortcutsOpen,
    setShortcutsOpen,
    setGuidedDemoOpen,
    setGuidedDemoStep,
  } = useWorkspaceStore();

  const [query, setQuery] = useState("");
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const { data: peopleDir } = useQuery({
    queryKey: ["people-directory-cmd", mode, dataset],
    queryFn: () => adapter.getPeopleDirectory(dataset, { includeSampleFixture: false }),
    enabled: commandPaletteOpen,
  });

  useEffect(() => {
    let gPrefix = false;
    let gTimer: number | null = null;

    function onKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable);

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandPaletteOpen(!commandPaletteOpen);
        setShortcutsOpen(false);
        return;
      }

      if (e.key === "Escape") {
        setCommandPaletteOpen(false);
        setShortcutsOpen(false);
        return;
      }

      if (inInput) return;

      if (e.key === "?") {
        e.preventDefault();
        setShortcutsOpen(!shortcutsOpen);
        setCommandPaletteOpen(false);
        return;
      }

      if (e.key.toLowerCase() === "g" && !e.metaKey && !e.ctrlKey) {
        gPrefix = true;
        if (gTimer) window.clearTimeout(gTimer);
        gTimer = window.setTimeout(() => {
          gPrefix = false;
        }, 900);
        return;
      }

      if (gPrefix) {
        gPrefix = false;
        const k = e.key.toLowerCase();
        if (k === "c") navigate("/");
        else if (k === "p") navigate("/people");
        else if (k === "e") navigate("/evidence");
        else if (k === "r") navigate("/requests");
        else if (k === "s") navigate("/scoreboard");
        else if (k === "g") navigate("/graph");
        else if (k === "v") navigate("/present");
        else if (k === "d") navigate("/design");
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      if (gTimer) window.clearTimeout(gTimer);
    };
  }, [commandPaletteOpen, shortcutsOpen, navigate, setCommandPaletteOpen, setShortcutsOpen]);

  const matchingRoutes = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return ROUTES;
    return ROUTES.filter((r) => r.label.toLowerCase().includes(q));
  }, [query]);

  const matchingPeople = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !peopleDir) return [];
    return peopleDir.people
      .filter((p) =>
        `${p.id} ${p.name} ${p.role} ${p.department}`.toLowerCase().includes(q),
      )
      .slice(0, 6);
  }, [query, peopleDir]);

  if (!commandPaletteOpen && !shortcutsOpen) return null;

  if (shortcutsOpen) {
    return (
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="shortcuts-title"
        className="fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
        style={{ background: "var(--color-scrim)" }}
        onClick={() => setShortcutsOpen(false)}
      >
        <div
          className="overlay-surface w-full max-w-md p-5"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Keyboard className="h-4 w-4 text-cool" aria-hidden="true" />
              <h2 id="shortcuts-title" className="text-[var(--text-lg)] text-ink">
                Keyboard shortcuts
              </h2>
            </div>
            <button
              type="button"
              onClick={() => setShortcutsOpen(false)}
              className="btn min-h-[2rem] px-2"
              aria-label="Close shortcuts"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <dl className="mt-4 divide-y divide-rule text-[var(--text-sm)]">
            {[
              ["Cmd / Ctrl + K", "Open command palette"],
              ["?", "Toggle shortcuts cheat-sheet"],
              ["Esc", "Close active dialog or palette"],
              ["g then c", "Go to Command Center"],
              ["g then p", "Go to People and Case Dossiers"],
              ["g then e", "Go to Evidence and Ledger"],
              ["g then r", "Go to Request Planner"],
              ["g then s", "Go to Scoreboard and Replay"],
              ["g then g", "Go to Relationship Graph"],
            ].map(([keys, desc]) => (
              <div key={keys} className="flex items-center justify-between py-2">
                <dt className="text-ink-2">{desc}</dt>
                <dd className="measured rounded-[var(--radius-chip)] border border-rule bg-paper-3 px-2 py-0.5 text-[var(--text-xs)] text-ink">
                  {keys}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
    );
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
      className="fixed inset-0 z-[var(--z-modal)] flex items-start justify-center p-4 pt-20"
      style={{ background: "var(--color-scrim)" }}
      onClick={() => setCommandPaletteOpen(false)}
    >
      <div
        className="overlay-surface w-full max-w-lg overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 border-b border-rule px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to screen, search person or p-#####..."
            className="w-full bg-transparent text-[var(--text-sm)] text-ink outline-none"
            autoFocus
          />
          <button
            type="button"
            onClick={() => setCommandPaletteOpen(false)}
            className="btn min-h-[2rem] px-2 text-[var(--text-xs)]"
            aria-label="Close command palette"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-80 overflow-y-auto p-2 space-y-3">
          <div>
            <p className="px-2 py-1 text-[var(--text-xs)] font-medium text-muted">
              Navigation
            </p>
            <div className="space-y-0.5">
              {matchingRoutes.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.path}
                    type="button"
                    onClick={() => {
                      navigate(item.path);
                      setCommandPaletteOpen(false);
                      setQuery("");
                    }}
                    className="flex min-h-[2.25rem] w-full items-center justify-between rounded-[var(--radius-chip)] px-2.5 py-1.5 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
                  >
                    <span className="flex items-center gap-2">
                      <Icon className="h-4 w-4 text-cool" aria-hidden="true" />
                      <span>{item.label}</span>
                    </span>
                    <span className="measured text-[var(--text-xs)] text-muted">
                      {item.shortcut}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {matchingPeople.length > 0 && (
            <div>
              <p className="px-2 py-1 text-[var(--text-xs)] font-medium text-muted">
                People (real staff-to-ledger directory)
              </p>
              <div className="space-y-0.5">
                {matchingPeople.map((person) => (
                  <button
                    key={person.id}
                    type="button"
                    onClick={() => {
                      navigate(`/people/${encodeURIComponent(person.id)}`);
                      setCommandPaletteOpen(false);
                      setQuery("");
                    }}
                    className="flex min-h-[2.25rem] w-full items-center justify-between rounded-[var(--radius-chip)] px-2.5 py-1.5 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <User className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
                      <span className="truncate">
                        {person.staffMatched ? person.name : "ID only"}
                      </span>
                    </span>
                    <span className="measured text-[var(--text-xs)] text-muted">
                      {person.id}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          <div>
            <p className="px-2 py-1 text-[var(--text-xs)] font-medium text-muted">
              Workspace actions
            </p>
            <div className="space-y-0.5">
              <button
                type="button"
                onClick={() => {
                  setGuidedDemoStep(0);
                  setGuidedDemoOpen(true);
                  setCommandPaletteOpen(false);
                  navigate("/");
                }}
                className="flex min-h-[2.25rem] w-full items-center gap-2 whitespace-nowrap rounded-[var(--radius-chip)] px-2.5 py-1.5 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
              >
                <Play className="h-4 w-4 text-accent" aria-hidden="true" />
                <span>Start Guided Demo</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  toggleColorMode();
                  setCommandPaletteOpen(false);
                }}
                className="flex min-h-[2.25rem] w-full items-center gap-2 rounded-[var(--radius-chip)] px-2.5 py-1.5 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
              >
                {colorMode === "dark" ? (
                  <Sun className="h-4 w-4 text-cool" aria-hidden="true" />
                ) : (
                  <Moon className="h-4 w-4 text-cool" aria-hidden="true" />
                )}
                <span>
                  Switch to {colorMode === "dark" ? "Paper (light)" : "Graphite (dark)"} mode
                </span>
              </button>
              <button
                type="button"
                onClick={() => {
                  togglePresentationMode();
                  setCommandPaletteOpen(false);
                }}
                className="flex min-h-[2.25rem] w-full items-center gap-2 rounded-[var(--radius-chip)] px-2.5 py-1.5 text-left text-[var(--text-sm)] text-ink hover:bg-paper-3"
              >
                <Monitor className="h-4 w-4 text-cool" aria-hidden="true" />
                <span>
                  {presentationMode ? "Exit" : "Enter"} Presentation mode (125%)
                </span>
              </button>
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-rule bg-paper-3 px-4 py-2 text-[var(--text-xs)] text-muted">
          <span className="inline-flex items-center gap-1">
            <Command className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Press ? for all shortcuts</span>
          </span>
          <span>Esc to close</span>
        </div>
      </div>
    </div>
  );
}
