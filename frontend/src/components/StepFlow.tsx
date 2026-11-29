import React from 'react';

export type FlowStepNum = 1 | 2 | 3 | 4;

export interface FlowStep {
  num: FlowStepNum;
  label: string;
  href: string;
  onClick: (e: React.MouseEvent<HTMLAnchorElement>) => void;
}

interface NavProps {
  steps: FlowStep[];
  active: FlowStepNum;
}

/**
 * The four steps as one connected flow. Connectors leading into the current step carry a moving pulse toward it;
 * the current step has a soft ring. Every step is a real link, so Back/Forward and deep links keep working.
 * Motion follows the app's motion switch and the system's reduced-motion setting (motion.css).
 */
export const StepFlowNav: React.FC<NavProps> = ({ steps, active }) => (
  <nav className="hidden items-center md:flex" aria-label="Investigation steps">
    {steps.map((s, i) => {
      const isActive = s.num === active;
      const isBefore = s.num < active;
      return (
        <React.Fragment key={s.num}>
          {i > 0 && (
            <svg width="28" height="8" viewBox="0 0 28 8" aria-hidden="true" className="mx-0.5 shrink-0">
              <line x1="1" y1="4" x2="27" y2="4" strokeLinecap="round" strokeWidth="1.5"
                className={s.num <= active ? 'stroke-stone-300' : 'stroke-stone-200'} />
              {s.num <= active && (
                <line x1="1" y1="4" x2="27" y2="4" strokeLinecap="round" strokeWidth="1.5"
                  className="fp-step-edge-live stroke-stone-700" />
              )}
            </svg>
          )}
          <a
            href={s.href}
            onClick={s.onClick}
            aria-current={isActive ? 'step' : undefined}
            className={`relative inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm transition ${
              isActive
                ? 'bg-stone-900 font-medium text-white'
                : isBefore
                  ? 'text-stone-700 hover:bg-stone-100 hover:text-stone-900'
                  : 'text-stone-400 hover:bg-stone-100 hover:text-stone-900'
            }`}
          >
            {isActive && (
              <span aria-hidden="true" className="fp-step-pulse pointer-events-none absolute inset-0 rounded-full ring-2 ring-stone-900/40" />
            )}
            <span className={`font-mono text-xs ${isActive ? 'text-stone-300' : 'text-stone-400'}`}>{s.num}</span>
            <span>{s.label}</span>
          </a>
        </React.Fragment>
      );
    })}
  </nav>
);

interface GuideProps {
  active: FlowStepNum;
  leads: number;
  units: number;
  documentsHeld: number;
  filed: number;
  requestsBlocked: boolean;
}

const GUIDE: Record<FlowStepNum, { what: string; cost: string; tone: 'free' | 'paid' | 'care' }> = {
  1: { what: 'The scanner reads every ledger line and ranks who to look at first.', cost: 'Free', tone: 'free' },
  2: {
    what: 'Ask for the documents behind one ledger entry.',
    cost: '1 unit per entry · entries already held are free',
    tone: 'paid',
  },
  3: { what: 'Read the documents next to the books. Proof boxes tick when the facts match.', cost: 'Free', tone: 'free' },
  4: {
    what: 'File an accusation. You click; the server checks the proof first.',
    cost: 'No units · a wrong name costs points',
    tone: 'care',
  },
};

/** One quiet line under the header: what happens on this step, what it costs, and the live number that matters. */
export const StepGuide: React.FC<GuideProps> = ({ active, leads, units, documentsHeld, filed, requestsBlocked }) => {
  const g = GUIDE[active];
  const stat =
    active === 1
      ? `${leads.toLocaleString()} leads`
      : active === 2
        ? `${units.toLocaleString()} ${units === 1 ? 'unit' : 'units'} spent`
        : active === 3
          ? `${documentsHeld.toLocaleString()} documents held`
          : `${filed.toLocaleString()} filed`;
  return (
    <div className="border-t border-stone-100 bg-stone-50/70">
      <div className="mx-auto flex max-w-[1360px] flex-wrap items-center gap-x-3 gap-y-1 px-5 py-1.5 text-xs text-stone-600">
        <span className="font-mono text-[11px] text-stone-400">Step {active} of 4</span>
        <span className="text-stone-700">{g.what}</span>
        <span
          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
            g.tone === 'free'
              ? 'bg-emerald-50 text-emerald-800'
              : g.tone === 'paid'
                ? 'bg-amber-50 text-amber-800'
                : 'bg-stone-200/70 text-stone-700'
          }`}
        >
          {g.cost}
        </span>
        {active === 2 && requestsBlocked && (
          <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-800">
            Requests are blocked right now
          </span>
        )}
        <span className="ml-auto font-mono text-[11px] tabular-nums text-stone-500">{stat}</span>
      </div>
    </div>
  );
};
