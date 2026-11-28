import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowLeft, ArrowRight, Compass, X } from "lucide-react";
import { useWorkspaceStore } from "@/store/workspaceStore";

const DEMO_STEPS = [
  {
    time: "0:00",
    title: "Real ledger scope at a glance",
    route: "/",
    body: "Start on Case Home: 45,165 real Anron Manufacturing FY2025 entries across 13 posting months, plotted as real monthly dollar volume. Metered units stay at 0 until we request a document.",
  },
  {
    time: "0:15",
    title: "Load leads and open the top case",
    route: "/",
    body: "Load the sample fixture (or connect engine output) to rank flagged leads with bracketed risk bars. Click a lead to morph smoothly into the right-hand dossier sidebar.",
  },
  {
    time: "0:40",
    title: "Trace the unbroken evidence chain",
    route: "/",
    body: "Follow the vertical spine from signal to ledger entry to source document, and expand Why not them? in place to confirm neighbouring colleagues are cleared.",
  },
  {
    time: "1:00",
    title: "Inspect source document beside ledger",
    route: "/evidence",
    body: "Open the Evidence overlay to compare ledger fields against the circled source document facts. Hover any verification row to cross-highlight both sides and verify SHA-256 integrity.",
  },
  {
    time: "1:20",
    title: "Cost-checked batching vs naive baseline",
    route: "/requests",
    body: "Select up to 3 entries in the Request tray. Cached entries cost 0 units, and the hairline ratio bar shows how tiny our targeted requests are compared to requesting all 45,165 entries.",
  },
  {
    time: "1:45",
    title: "Four-step precision accusation gate",
    route: "/",
    body: "Prepare an accusation with cited entry IDs, received document IDs, and 50 to 4,000 characters of reasoning. Live modes require a deliberate 0.8s press-and-hold confirmation.",
  },
  {
    time: "1:55",
    title: "Audit trail and scoreboard efficiency",
    route: "/scoreboard",
    body: "Finish on the Scoreboard to show metered efficiency versus the 45,165-unit naive baseline and print-ready case files for every standing finding.",
  },
];

export function GuidedDemoOverlay() {
  const navigate = useNavigate();
  const { guidedDemoOpen, setGuidedDemoOpen, guidedDemoStep, setGuidedDemoStep } =
    useWorkspaceStore();

  const step = DEMO_STEPS[guidedDemoStep] ?? DEMO_STEPS[0];

  function goToStep(nextIdx: number) {
    const clamped = Math.max(0, Math.min(DEMO_STEPS.length - 1, nextIdx));
    setGuidedDemoStep(clamped);
    navigate(DEMO_STEPS[clamped].route);
  }

  useEffect(() => {
    if (!guidedDemoOpen) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "ArrowRight") {
        e.preventDefault();
        goToStep(guidedDemoStep + 1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        goToStep(guidedDemoStep - 1);
      } else if (e.key === "Escape") {
        setGuidedDemoOpen(false);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [guidedDemoOpen, guidedDemoStep]);

  if (!guidedDemoOpen) return null;

  return (
    <aside
      aria-label="2-minute presentation demo storyboard"
      className="no-print ac-popover fixed bottom-4 right-4 z-[var(--z-toast)] w-[calc(100vw-2rem)] max-w-md"
    >
      <div className="overlay-surface p-4 space-y-3">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <Compass className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
            <span className="measured rounded-[var(--radius-chip)] bg-paper-3 px-1.5 py-0.5 text-[var(--text-xs)] text-ink">
              {step.time}
            </span>
            <span className="text-[var(--text-xs)] font-medium text-muted">
              Beat {guidedDemoStep + 1} of {DEMO_STEPS.length}
            </span>
          </div>
          <button
            type="button"
            onClick={() => setGuidedDemoOpen(false)}
            className="btn min-h-[2rem] px-2"
            aria-label="Exit demo mode"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>

        <div>
          <h3 className="text-[var(--text-sm)] font-medium text-ink">
            {step.title}
          </h3>
          <p className="mt-1 text-[var(--text-xs)] text-ink-2 leading-relaxed">
            {step.body}
          </p>
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-rule pt-2.5">
          <button
            type="button"
            disabled={guidedDemoStep === 0}
            onClick={() => goToStep(guidedDemoStep - 1)}
            className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back</span>
          </button>
          <span className="text-[var(--text-xs)] text-muted">
            Arrow keys
          </span>
          {guidedDemoStep < DEMO_STEPS.length - 1 ? (
            <button
              type="button"
              onClick={() => goToStep(guidedDemoStep + 1)}
              className="btn btn-primary min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
            >
              <span>Next</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setGuidedDemoOpen(false)}
              className="btn btn-primary min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
            >
              <span>Finish</span>
            </button>
          )}
        </div>
      </div>
    </aside>
  );
}
