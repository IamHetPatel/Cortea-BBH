import React from 'react';

interface Props {
  requestedCount: number;
  totalEntries: number;
}

/**
 * Feature 3b: Request efficiency hairline meter (display-only).
 * Shows "N of TOTAL entries requested" and a magnified sliver callout when N < 1%.
 */
export const RequestEfficiencyMeter: React.FC<Props> = ({ requestedCount, totalEntries }) => {
  if (!totalEntries || totalEntries <= 0) return null;
  const pct = (requestedCount / totalEntries) * 100;
  const underOnePercent = pct < 1.0;
  const barWidthPct = Math.min(100, Math.max(pct, requestedCount > 0 ? 0.5 : 0));

  return (
    <div
      className="rounded-lg border border-stone-200 bg-stone-50/70 px-3.5 py-2.5 text-xs space-y-2"
      aria-label="Request efficiency meter"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-stone-600">
          <strong className="font-mono text-stone-900 tabular-nums">
            {requestedCount.toLocaleString()}
          </strong>{' '}
          of{' '}
          <strong className="font-mono text-stone-900 tabular-nums">
            {totalEntries.toLocaleString()}
          </strong>{' '}
          entries requested
        </span>
        <span className="font-mono text-[11px] font-medium text-teal-800 tabular-nums">
          {pct < 0.01 && requestedCount > 0 ? '<0.01%' : `${pct.toFixed(2)}%`} of ledger
        </span>
      </div>

      {/* Hairline efficiency bar */}
      <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-stone-200">
        <div
          style={{
            transform: `scaleX(${barWidthPct / 100})`,
            transformOrigin: 'left center',
            transition: 'transform 300ms cubic-bezier(0.22, 1, 0.36, 1)',
          }}
          className="h-full w-full rounded-full bg-teal-700"
        />
      </div>

      {/* Magnified sliver callout when requested < 1% */}
      {underOnePercent && (
        <div className="fp-eff-zoom inline-flex items-center gap-2 rounded-md border border-teal-200 bg-white px-2.5 py-1 text-[11px] text-teal-900">
          <span className="inline-flex h-1.5 w-8 overflow-hidden rounded-full bg-stone-200">
            <span
              className="h-full rounded-full bg-teal-700"
              style={{ width: `${Math.min(100, Math.max(12, pct * 100))}%` }}
            />
          </span>
          <span className="font-mono text-[10.5px]">
            100× zoom · {(100 - pct).toFixed(2)}% of ledger skipped at 0 units
          </span>
        </div>
      )}
    </div>
  );
};
