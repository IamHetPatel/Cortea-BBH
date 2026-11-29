import React, { useState } from 'react';
import { useMotion } from './MotionContext';

interface Props {
  personLabel: string;
  entries: string[];
  documents: string[];
  cleared?: boolean;
  onClickEntry?: (entryId: string) => void;
}

/**
 * Feature 1: Evidence Chain Thread (presentation-only).
 * Draws an SVG thread from Person/Entity -> Ledger Entries (amber token)
 * -> Source Documents (cool teal token). Red is never used.
 */
export const EvidenceChainThread: React.FC<Props> = ({
  personLabel,
  entries,
  documents,
  cleared = false,
  onClickEntry,
}) => {
  const { motionEnabled } = useMotion();
  const [hoveredKey, setHoveredKey] = useState<string | null>(null);

  const visibleEntries = entries.slice(0, 3);
  const visibleDocs = documents.slice(0, 3);
  if (visibleEntries.length === 0) return null;

  const rowCount = Math.max(visibleEntries.length, visibleDocs.length, 1);
  const height = Math.max(76, rowCount * 34 + 16);
  const personY = height / 2;

  const entryY = (i: number) =>
    visibleEntries.length === 1 ? height / 2 : 20 + (i * (height - 40)) / (visibleEntries.length - 1);
  const docY = (i: number) =>
    visibleDocs.length === 1 ? height / 2 : 20 + (i * (height - 40)) / (visibleDocs.length - 1);

  const dimIfOther = (key: string) => {
    if (!hoveredKey) return cleared ? 0.25 : 1;
    return hoveredKey === key ? 1 : 0.22;
  };

  return (
    <div
      className="rounded-lg border border-stone-200 bg-white px-3 py-2.5"
      style={{
        opacity: cleared ? 0.45 : 1,
        transition: motionEnabled ? 'opacity 300ms ease' : undefined,
      }}
      aria-label="Evidence chain thread"
    >
      <div className="mb-1.5 flex items-center justify-between text-[10px] font-medium tracking-wide text-stone-400 uppercase">
        <span>Evidence Chain</span>
        <span className="flex items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span className="h-1.5 w-3 rounded-full bg-amber-600" /> Person → Entry
          </span>
          {visibleDocs.length > 0 && (
            <span className="inline-flex items-center gap-1">
              <span className="h-1.5 w-3 rounded-full bg-teal-700" /> Entry → Document
            </span>
          )}
        </span>
      </div>

      <svg
        viewBox={`0 0 680 ${height}`}
        className="w-full overflow-visible"
        style={{ height: `${height}px` }}
        role="img"
        aria-label={`Chain from ${personLabel} through ${visibleEntries.length} entries`}
      >
        {/* Person -> Entry threads (Amber token) */}
        {visibleEntries.map((eid, i) => {
          const y2 = entryY(i);
          const key = `entry:${eid}`;
          const isHov = hoveredKey === key || hoveredKey === 'person';
          const pathD = `M 165 ${personY} C 215 ${personY}, 215 ${y2}, 265 ${y2}`;
          return (
            <path
              key={key}
              d={pathD}
              fill="none"
              stroke="var(--fp-token-person, #d97706)"
              strokeWidth={isHov ? 2.6 : 1.5}
              strokeLinecap="round"
              opacity={hoveredKey ? (isHov ? 1 : 0.2) : cleared ? 0.25 : 0.85}
              className="fp-thread-path"
              style={
                {
                  '--thread-len': 160,
                  animationDelay: `${i * 120}ms`,
                  transition: motionEnabled ? 'stroke-width 180ms ease, opacity 180ms ease' : undefined,
                } as React.CSSProperties
              }
            />
          );
        })}

        {/* Entry -> Document threads (Cool teal token) */}
        {visibleDocs.map((docLabel, j) => {
          const srcIdx = Math.min(j, visibleEntries.length - 1);
          const y1 = entryY(srcIdx);
          const y2 = docY(j);
          const key = `doc:${docLabel}`;
          const isHov = hoveredKey === key || hoveredKey === `entry:${visibleEntries[srcIdx]}`;
          const pathD = `M 415 ${y1} C 455 ${y1}, 455 ${y2}, 495 ${y2}`;
          return (
            <path
              key={key}
              d={pathD}
              fill="none"
              stroke="var(--fp-token-doc, #0f766e)"
              strokeWidth={isHov ? 2.6 : 1.5}
              strokeLinecap="round"
              opacity={hoveredKey ? (isHov ? 1 : 0.2) : cleared ? 0.25 : 0.85}
              className="fp-thread-path"
              style={
                {
                  '--thread-len': 140,
                  animationDelay: `${(visibleEntries.length + j) * 120}ms`,
                  transition: motionEnabled ? 'stroke-width 180ms ease, opacity 180ms ease' : undefined,
                } as React.CSSProperties
              }
            />
          );
        })}

        {/* Person node */}
        <g
          onMouseEnter={() => setHoveredKey('person')}
          onMouseLeave={() => setHoveredKey(null)}
          style={{ opacity: dimIfOther('person'), cursor: 'default' }}
        >
          <circle
            cx={165}
            cy={personY}
            r={4.5}
            fill="var(--fp-token-person, #d97706)"
            className="fp-thread-pin"
          />
          <text
            x={154}
            y={personY + 4}
            textAnchor="end"
            className="fill-stone-900 text-[11px] font-semibold fp-thread-text"
            style={{ animationDelay: '60ms' }}
          >
            {personLabel.length > 22 ? `${personLabel.slice(0, 21)}…` : personLabel}
          </text>
        </g>

        {/* Entry nodes */}
        {visibleEntries.map((eid, i) => {
          const y = entryY(i);
          const key = `entry:${eid}`;
          return (
            <g
              key={key}
              onMouseEnter={() => setHoveredKey(key)}
              onMouseLeave={() => setHoveredKey(null)}
              onClick={() => onClickEntry?.(eid)}
              style={{
                opacity: dimIfOther(key),
                cursor: onClickEntry ? 'pointer' : 'default',
              }}
            >
              <circle
                cx={265}
                cy={y}
                r={4}
                fill="var(--fp-token-person, #d97706)"
                className="fp-thread-pin"
                style={{ animationDelay: `${120 + i * 120}ms` }}
              />
              <text
                x={276}
                y={y + 4}
                className="fill-stone-800 font-mono text-[11px] font-medium fp-thread-text"
                style={{ animationDelay: `${180 + i * 120}ms` }}
              >
                {eid}
              </text>
            </g>
          );
        })}

        {/* Document nodes */}
        {visibleDocs.map((docLabel, j) => {
          const y = docY(j);
          const key = `doc:${docLabel}`;
          return (
            <g
              key={key}
              onMouseEnter={() => setHoveredKey(key)}
              onMouseLeave={() => setHoveredKey(null)}
              style={{ opacity: dimIfOther(key) }}
            >
              <circle
                cx={495}
                cy={y}
                r={4}
                fill="var(--fp-token-doc, #0f766e)"
                className="fp-thread-pin"
                style={{ animationDelay: `${260 + j * 120}ms` }}
              />
              <text
                x={506}
                y={y + 4}
                className="fill-teal-900 font-mono text-[10.5px] fp-thread-text"
                style={{ animationDelay: `${320 + j * 120}ms` }}
              >
                {docLabel.length > 24 ? `${docLabel.slice(0, 23)}…` : docLabel}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};
