import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Pause, Play, RotateCcw, SkipForward } from "lucide-react";
import { getAdapter } from "@/api/client";
import { FixtureTag } from "@/components/FixtureTag";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

const REPLAY_TIMELINE = [
  {
    step: 1,
    timestamp: "09:00:05 UTC",
    label: "Ingested general ledger and company records zip",
    detail: "Parsed 45,165 distinct entries and joined 350 real staff records (0 metered units).",
    units: 0,
  },
  {
    step: 2,
    timestamp: "09:02:14 UTC",
    label: "Ranked high-signal leads from free ledger fingerprints",
    detail: "Identified candidate Entry numbers for targeted PBC verification.",
    units: 0,
  },
  {
    step: 3,
    timestamp: "09:04:30 UTC",
    label: "Requested first max-3 PBC batch with Idempotency-Key",
    detail: "Sample fixture replay: 2 new Entry numbers requested, 1 cached entry excluded.",
    units: 2,
  },
  {
    step: 4,
    timestamp: "09:05:12 UTC",
    label: "Verified SHA-256 document checksum and extracted contradiction",
    detail: "Document payee IBAN contradicted supplier master; neighbouring AP clerk cleared.",
    units: 2,
  },
  {
    step: 5,
    timestamp: "09:06:00 UTC",
    label: "Completed accusation gate checklist and human sign-off",
    detail: "All 5 gate conditions met (dry-run only in Fixture mode).",
    units: 2,
  },
];

export function ScoreboardPage() {
  const { mode, includeSampleFixture, sessionAccusations } = useWorkspaceStore();
  const dataset = mode === "final-live" ? "final" : "practice";
  const adapter = getAdapter(mode);

  const [replayIndex, setReplayIndex] = useState(Number.MAX_SAFE_INTEGER);   // start with every step shown
  const [playing, setPlaying] = useState(false);

  const { data } = useQuery({
    queryKey: ["command-center", mode, dataset, includeSampleFixture],
    queryFn: () => adapter.getCommandCenter(dataset, { includeSampleFixture }),
  });

  // Live engine: replay what really happened (engine sync, logged requests, accusations sent).
  const liveTimeline = useMemo(() => {
    if (mode === "fixture" || !data?.engineConnected) return null;
    let units = 0;
    return [...data.activity]
      .sort((a, b) => a.timestamp.localeCompare(b.timestamp))
      .map((event, idx) => {
        units += event.unitsDelta ?? 0;
        return {
          step: idx + 1,
          timestamp: event.timestamp.replace("T", " ").replace("Z", " UTC"),
          label: event.summary,
          detail: [event.entryNumbers?.slice(0, 3).join(", "), event.documentIds?.slice(0, 3).join(", ")]
            .filter(Boolean)
            .join(" / "),
          units,
        };
      });
  }, [mode, data]);
  const timeline = liveTimeline && liveTimeline.length > 0 ? liveTimeline : REPLAY_TIMELINE;
  const lastStep = timeline.length - 1;
  const shownIndex = Math.min(replayIndex, lastStep);

  useEffect(() => {
    if (!playing) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      setReplayIndex(lastStep);
      setPlaying(false);
      return;
    }
    const timer = window.setInterval(() => {
      setReplayIndex((prev) => {
        if (prev >= lastStep) {
          setPlaying(false);
          return prev;
        }
        return prev + 1;
      });
    }, 1100);
    return () => window.clearInterval(timer);
  }, [playing, lastStep]);

  const sessionStanding = Object.values(sessionAccusations).filter(
    (a) => a.status === "standing",
  ).length;
  const engineAccused = (data?.people ?? []).filter((p) => p.status === "accused").length;
  // Live: the engine marks a hypothesis accused once Cortea accepted it, so it already counts session ones.
  const standingCount = data?.engineConnected ? Math.max(sessionStanding, engineAccused) : sessionStanding;
  const wronglyAccused = Object.values(sessionAccusations).filter(
    (a) => a.practiceResult && !a.practiceResult.correct,
  ).length;

  const meteredUnits = mode === "fixture" ? 0 : (data?.usage.meteredUnits ?? 0);
  const naiveBaseline = data?.usage.naiveBaselineUnits ?? 45165;
  const people = data?.people ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-4">
        <div className="min-w-0">
          <h1>Scoreboard and Investigation Replay</h1>
          <p className="mt-1 text-[var(--text-sm)] text-ink-2">
            Tracks standing accusations, false-accusation precision, metered unit efficiency, and chronological replay for demo verification.
          </p>
        </div>
        {timeline === REPLAY_TIMELINE && <FixtureTag />}
      </div>

      {/* Primary KPI strip */}
      <section className="console-seam-grid grid-cols-2 lg:grid-cols-4" aria-label="Scoreboard figures">
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Standing accusations
          </p>
          <p className="stat-figure mt-1.5 text-ink">{standingCount}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            {mode === "fixture" ? "Local dry-run count" : "Submitted to dataset"}
          </p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Wrongly accused
          </p>
          <p className="stat-figure mt-1.5 text-ok">{wronglyAccused}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            Precision-first gate active
          </p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Metered units spent
          </p>
          <p className="stat-figure mt-1.5 text-ink">{meteredUnits.toLocaleString()}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            {mode === "fixture" ? "0 in Fixture mode" : "From GET /usage"}
          </p>
        </div>
        <div className="p-4">
          <p className="text-[var(--text-xs)] font-medium text-muted">
            Naive baseline
          </p>
          <p className="stat-figure mt-1.5 text-ink-2">{naiveBaseline.toLocaleString()}</p>
          <p className="mt-1 text-[var(--text-xs)] text-muted">
            entry count × 1 unit
          </p>
        </div>
      </section>

      {/* Hypothesis funnel */}
      <section className="console-panel p-5" aria-label="Hypothesis funnel">
        <h2>Hypothesis funnel</h2>
        <p className="mt-1 text-[var(--text-xs)] text-muted">
          Counts reflect current workspace state (cleared colleagues are preserved as a first-class outcome).
        </p>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {(["unproven", "ready", "accused", "cleared"] as const).map((status) => {
            const count =
              status === "accused"
                ? data?.engineConnected
                  ? standingCount
                  : standingCount + engineAccused
                : people.filter((p) => p.status === status).length;
            return (
              <div
                key={status}
                className="console-well flex items-center justify-between px-3.5 py-2.5"
              >
                <StatusBadge status={status} />
                <span className="num text-[var(--text-lg)] font-medium text-ink">
                  {count}
                </span>
              </div>
            );
          })}
        </div>
      </section>

      {/* Investigation Replay */}
      <section className="console-panel p-5 space-y-4" aria-label="Investigation replay">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2>Investigation replay</h2>
            <p className="mt-0.5 text-[var(--text-xs)] text-muted">
              Chronological step-through of the audit workflow for backup demo recording.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                if (shownIndex >= lastStep) setReplayIndex(0);
                setPlaying(!playing);
              }}
              className="btn btn-primary whitespace-nowrap"
            >
              {playing ? (
                <>
                  <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Pause</span>
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Play replay</span>
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => {
                setPlaying(false);
                setReplayIndex((i) => Math.min(lastStep, i + 1));
              }}
              disabled={shownIndex >= lastStep}
              className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
            >
              <SkipForward className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Step</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setPlaying(false);
                setReplayIndex(0);
              }}
              className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)]"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Reset</span>
            </button>
          </div>
        </div>

        <ol className="audit-spine space-y-3">
          {timeline.slice(0, shownIndex + 1).map((item) => (
            <li key={item.step} className="console-well p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-[var(--text-xs)]">
                <span className="measured text-cool">{item.timestamp}</span>
                <span className="text-muted">
                  Cumulative units: <strong className="num text-ink">{item.units}</strong>
                </span>
              </div>
              <p className="mt-1 text-[var(--text-sm)] font-medium text-ink">
                {item.label}
              </p>
              <p className="mt-0.5 text-[var(--text-xs)] text-ink-2">
                {item.detail}
              </p>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
