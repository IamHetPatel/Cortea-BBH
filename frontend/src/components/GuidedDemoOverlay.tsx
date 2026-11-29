import React, { useEffect, useState } from 'react';
import { ArrowLeft, ArrowRight, Play, X } from 'lucide-react';

interface Beat {
  title: string;
  body: string;
  actionLabel: string;
  onJump: () => void;
}

interface Props {
  open: boolean;
  onClose: () => void;
  onJumpLeads: () => void;
  onJumpInspectCulprit: () => void;
  onJumpPipelineEngine: () => void;
  onJumpDossiers: () => void;
  onJumpDraft: () => void;
}

/** Optional 6-beat Guided Demo overlay adapted from Dev's branch; hidden until launched from ⋮ or ⌘K. */
export const GuidedDemoOverlay: React.FC<Props> = ({
  open,
  onClose,
  onJumpLeads,
  onJumpInspectCulprit,
  onJumpPipelineEngine,
  onJumpDossiers,
  onJumpDraft,
}) => {
  const [idx, setIdx] = useState(0);

  const beats: Beat[] = [
    {
      title: '1. Zero-Unit Triage & Dual Engines',
      body: 'DuckDB scans 107k+ ledger rows across 20 statistical/policy detectors in <0.4s at 0 PBC units, while the deterministic 5-slot proof engine cross-checks every lead against 8 Final-only scheme detectors.',
      actionLabel: 'Open Leads Queue',
      onJump: onJumpLeads,
    },
    {
      title: '2. Surgical 1-Unit Request Discipline',
      body: 'Empirical-Bayes Beta(5,5) Value-of-Information plus the deterministic slot-filling planner pick a single 1-unit entry at a time — finding 6/6 practice culprits in 11 units instead of bulk pulls.',
      actionLabel: 'View Queue Top Pick',
      onJump: onJumpLeads,
    },
    {
      title: '3. Glass-Box Evidence + S1–S5 Proof Slots',
      body: 'Inspecting an entry pairs Dominik’s cross-document checks and original sandboxed documents with Het’s 5-slot proof strip (S1 Acted, S2 Benefit, S3 Contradiction, S4 Innocents Tested, S5 Citable) and Knowledge Graph collisions.',
      actionLabel: 'Inspect Top Flagged Entry',
      onJump: onJumpInspectCulprit,
    },
    {
      title: '4. Pipeline, 5-Slot Matrix & Knowledge Graph',
      body: 'Open the Dev Pipeline Inspector to show judges both the 20-detector DuckDB reduction funnel and the 5-slot Proof Engine hypotheses, shared bank/address KG collisions, and slot-filling planner.',
      actionLabel: 'Open Pipeline & Proof Engine',
      onJump: onJumpPipelineEngine,
    },
    {
      title: '5. Hard False-Accusation Safety Gate',
      body: 'Before any verdict can be filed, both Dominik’s factual-contradiction / keyer-only gate AND Het’s 5-slot veto engine verify the person and block innocent clerks or disclosed conflicts.',
      actionLabel: 'Open Draft Verdict',
      onJump: onJumpDraft,
    },
    {
      title: '6. Conclusion → Source Audit Dossiers',
      body: 'Filed Dossiers trace every standing or API-confirmed verdict directly back to exact ledger entries and source documents, with strict API-only “Confirmed” vs “Standing” honesty.',
      actionLabel: 'Open Filed Dossiers',
      onJump: onJumpDossiers,
    },
  ];

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
      else if (e.key === 'ArrowRight') setIdx((v) => Math.min(beats.length - 1, v + 1));
      else if (e.key === 'ArrowLeft') setIdx((v) => Math.max(0, v - 1));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose, beats.length]);

  if (!open) return null;

  const beat = beats[idx];

  return (
    <aside
      aria-label="Guided demo walkthrough"
      className="fixed right-5 bottom-5 z-40 w-[min(24rem,calc(100vw-2.5rem))] rounded-xl border border-stone-300 bg-white/95 p-4 shadow-xl backdrop-blur-sm space-y-3"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 rounded bg-stone-900 px-2 py-0.5 font-mono text-[10px] font-semibold text-white uppercase">
          <Play className="h-2.5 w-2.5" /> Demo {idx + 1} / {beats.length}
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close guided demo"
          className="rounded p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-800"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-stone-900">{beat.title}</h3>
        <p className="text-xs leading-relaxed text-stone-600">{beat.body}</p>
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-stone-100 pt-2.5">
        <button
          type="button"
          onClick={beat.onJump}
          className="rounded-lg border border-stone-300 bg-stone-50 px-2.5 py-1 text-xs font-medium text-stone-800 transition hover:border-stone-900 hover:bg-white"
        >
          {beat.actionLabel}
        </button>
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={idx === 0}
            onClick={() => setIdx((v) => Math.max(0, v - 1))}
            aria-label="Previous step"
            className="rounded-lg border border-stone-200 p-1.5 text-stone-600 hover:border-stone-400 disabled:opacity-30"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            disabled={idx === beats.length - 1}
            onClick={() => setIdx((v) => Math.min(beats.length - 1, v + 1))}
            aria-label="Next step"
            className="rounded-lg bg-stone-900 p-1.5 text-white hover:bg-stone-800 disabled:opacity-30"
          >
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </aside>
  );
};
