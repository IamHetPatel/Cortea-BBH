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
      title: '1. Scan the books for free',
      body: 'Every ledger line is checked by 20+ rules for warning signs, like a payment someone approved for themselves or claims kept just under a limit. Nothing is requested yet, so this costs 0 units.',
      actionLabel: 'Open the lead list',
      onJump: onJumpLeads,
    },
    {
      title: '2. Ask for one document at a time',
      body: 'Supporting documents cost 1 unit per ledger entry, so the app picks the single entry most likely to settle each lead. On the practice case this found all 6 culprits in 11 units.',
      actionLabel: 'See the top pick',
      onJump: onJumpLeads,
    },
    {
      title: '3. Read the evidence',
      body: 'Open a flagged entry to read the original documents beside the books. Five proof boxes track the case: who acted, who benefited, a document that contradicts the books, innocent explanations checked, and a document behind every claim.',
      actionLabel: 'Inspect a flagged entry',
      onJump: onJumpInspectCulprit,
    },
    {
      title: '4. See how the leads were found',
      body: 'The pipeline view shows how the whole ledger shrinks to a short list of leads, which rule raised each one, and where the same bank account or address turns up in two places.',
      actionLabel: 'Open the pipeline view',
      onJump: onJumpPipelineEngine,
    },
    {
      title: '5. A safety check before any accusation',
      body: 'Before anyone is accused, the app checks the five proof boxes and blocks people who only typed the entry or who openly declared the conflict. Going past a warning needs a written reason.',
      actionLabel: 'Open the draft form',
      onJump: onJumpDraft,
    },
    {
      title: '6. Every conclusion links to its source',
      body: 'Each filed case links straight back to its ledger entries and documents. It says “Confirmed” only when the Audit Clue grader marked the accusation correct; otherwise it says “Standing”.',
      actionLabel: 'Open filed cases',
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
