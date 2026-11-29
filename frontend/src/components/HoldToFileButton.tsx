import React, { useEffect, useRef, useState } from 'react';
import { Send } from 'lucide-react';
import { useMotion } from './MotionContext';

const HOLD_MS = 800;
const RING_R = 7.5;
const RING_C = 2 * Math.PI * RING_R;

interface Props {
  disabled: boolean;
  submitting: boolean;
  label: string;
  onConfirm: () => void;
}

/**
 * Feature 5a: 800ms press-and-hold submit button with SVG stroke-dashoffset ring.
 * Releasing early cancels with a quick ring reset.
 * Keyboard users can hold Enter or Space (800ms), or activate normally when motion is OFF.
 * When motionEnabled is OFF, acts as a standard immediate submit button.
 */
export const HoldToFileButton: React.FC<Props> = ({ disabled, submitting, label, onConfirm }) => {
  const { motionEnabled } = useMotion();
  const [progress, setProgress] = useState(0);
  const [holding, setHolding] = useState(false);
  const rafRef = useRef<number | null>(null);
  const startRef = useRef<number>(0);
  const firedRef = useRef(false);

  const cancelHold = () => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    setHolding(false);
    setProgress(0);
  };

  useEffect(() => () => cancelHold(), []);

  if (!motionEnabled) {
    return (
      <button
        type="submit"
        disabled={disabled || submitting}
        className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-40"
      >
        <Send className="h-3.5 w-3.5" />
        {submitting ? 'Submitting...' : label}
      </button>
    );
  }

  const startHold = () => {
    if (disabled || submitting || holding) return;
    firedRef.current = false;
    setHolding(true);
    startRef.current = performance.now();

    const tick = (now: number) => {
      const elapsed = now - startRef.current;
      const pct = Math.min(1, elapsed / HOLD_MS);
      setProgress(pct);
      if (pct >= 1) {
        if (!firedRef.current) {
          firedRef.current = true;
          cancelHold();
          onConfirm();
        }
        return;
      }
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
  };

  const dashOffset = RING_C * (1 - progress);

  return (
    <button
      type="button"
      disabled={disabled || submitting}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        startHold();
      }}
      onPointerUp={cancelHold}
      onPointerLeave={cancelHold}
      onPointerCancel={cancelHold}
      onBlur={cancelHold}
      onKeyDown={(e) => {
        // Filing is hard to undo: both activation keys need the full hold (a tap must never file).
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          if (!e.repeat) startHold();
        }
      }}
      onKeyUp={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          cancelHold();
        }
      }}
      aria-label={`Hold to ${label}`}
      className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-stone-900 px-4 py-2 text-xs font-medium text-white transition hover:bg-stone-800 disabled:opacity-40 select-none"
    >
      <svg viewBox="0 0 20 20" className="h-4 w-4 shrink-0 fp-hold-ring" fill="none" aria-hidden="true">
        <circle cx="10" cy="10" r={RING_R} stroke="rgba(255,255,255,0.22)" strokeWidth="2" />
        <circle
          cx="10"
          cy="10"
          r={RING_R}
          stroke="#ffffff"
          strokeWidth="2"
          strokeLinecap="round"
          strokeDasharray={RING_C}
          strokeDashoffset={dashOffset}
          className="fp-hold-ring-progress"
        />
      </svg>
      <span>
        {submitting
          ? 'Submitting...'
          : holding
            ? `Hold to file… ${Math.round(progress * 100)}%`
            : `Hold to ${label}`}
      </span>
    </button>
  );
};
