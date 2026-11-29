import React from 'react';
import { useMotion } from './MotionContext';

const DIGITS = ['0', '1', '2', '3', '4', '5', '6', '7', '8', '9'];

/**
 * Feature 3a: Odometer digit roller (presentation-only).
 * Rolls digits vertically using GPU transform when the numeric value changes.
 */
export const OdometerCounter: React.FC<{ value: number; className?: string }> = ({
  value,
  className = '',
}) => {
  const { motionEnabled } = useMotion();
  const formatted = Math.max(0, Math.round(value || 0)).toLocaleString();

  if (!motionEnabled) {
    return <span className={`tabular-nums ${className}`}>{formatted}</span>;
  }

  return (
    <span className={`inline-flex items-baseline tabular-nums ${className}`} aria-label={formatted}>
      {formatted.split('').map((ch, idx) => {
        if (!/\d/.test(ch)) {
          return (
            <span key={`sep-${idx}`} aria-hidden="true">
              {ch}
            </span>
          );
        }
        const digit = Number(ch);
        return (
          <span key={`col-${formatted.length - idx}`} className="fp-odo-col" aria-hidden="true">
            <span
              className="fp-odo-strip"
              style={{ transform: `translateY(-${digit * 10}%)` }}
            >
              {DIGITS.map((d) => (
                <span key={d} className="block h-[1.15em]">
                  {d}
                </span>
              ))}
            </span>
          </span>
        );
      })}
    </span>
  );
};
