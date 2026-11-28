import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowLeft, ArrowRight, Compass, X } from "lucide-react";
import { useWorkspaceStore } from "@/store/workspaceStore";

const DEMO_STEPS = [
  {
    title: "1. Real ledger scope and metered efficiency",
    route: "/",
    body: "Start at Command Center: 45,165 real Anron Manufacturing FY2025 entries across 13 posting months. Metered units stay at 0 in Fixture mode vs the 45,165-unit naive baseline.",
  },
  {
    title: "2. Joined staff directory without guessed identities",
    route: "/people",
    body: "Every ledger Preparer and Approver ID is joined to company/staff-directory.csv. Unmatched IDs such as SYSTEM display honestly as ID only.",
  },
  {
    title: "3. Conclusion to source document in 3 clicks",
    route: "/people/p-00262",
    body: "Open a Case Dossier to inspect the unbroken Evidence Chain spine (person to signal to ledger entry to document) alongside Why not them? explaining cleared colleagues.",
  },
  {
    title: "4. Virtualised ledger beside source document",
    route: "/evidence",
    body: "Browse all 45,165 real entries at 60fps, pin entries for comparison, verify X-Content-SHA256 checksums, and trace extracted facts directly to ledger fields.",
  },
  {
    title: "5. Cost-checked request batching and Scoreboard",
    route: "/scoreboard",
    body: "Batches are capped at 3 IDs with cached entries excluded for free. Review efficiency vs naive baseline and run the Investigation Replay for the backup demo video.",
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
      aria-label="Guided demo walkthrough"
      className="no-print fixed bottom-4 right-4 z-[var(--z-toast)] w-[calc(100vw-2rem)] max-w-md"
    >
      <div className="overlay-surface p-4 space-y-3">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <Compass className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
            <span className="text-[var(--text-xs)] font-medium text-accent">
              Guided demo ({guidedDemoStep + 1} of {DEMO_STEPS.length})
            </span>
          </div>
          <button
            type="button"
            onClick={() => setGuidedDemoOpen(false)}
            className="btn min-h-[2rem] px-2"
            aria-label="Exit guided demo"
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
            className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Back</span>
          </button>
          <span className="text-[var(--text-xs)] text-muted">
            Use arrow keys
          </span>
          {guidedDemoStep < DEMO_STEPS.length - 1 ? (
            <button
              type="button"
              onClick={() => goToStep(guidedDemoStep + 1)}
              className="btn btn-primary min-h-[2rem] px-2.5 text-[var(--text-xs)]"
            >
              <span>Next</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setGuidedDemoOpen(false)}
              className="btn btn-primary min-h-[2rem] px-2.5 text-[var(--text-xs)]"
            >
              <span>Finish</span>
            </button>
          )}
        </div>
      </div>
    </aside>
  );
}
