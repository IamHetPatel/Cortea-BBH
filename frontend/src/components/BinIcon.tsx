import React from 'react';

interface Props {
  lidOpen: boolean;
  slamming: boolean;
  burping: boolean;
}

/** Crisp SVG Audit Bin icon with hinged lid, occasional circling fly, and 3 burp puffs. */
export const BinIcon: React.FC<Props> = ({ lidOpen, slamming, burping }) => {
  return (
    <div className={`relative flex h-11 w-11 shrink-0 items-center justify-center ${burping ? 'bin-burp' : ''}`}>
      {/* Occasional dry circling fly */}
      <svg
        viewBox="0 0 12 12"
        className="pointer-events-none absolute -top-1 right-0 h-2.5 w-2.5 text-stone-400 bin-fly"
        fill="currentColor"
        aria-hidden="true"
      >
        <ellipse cx="6" cy="6" rx="2.1" ry="1.3" />
        <ellipse cx="5" cy="4.2" rx="1.6" ry="0.8" opacity="0.55" />
        <ellipse cx="7.2" cy="4.2" rx="1.6" ry="0.8" opacity="0.55" />
      </svg>

      {/* 3 fading puffs on burp */}
      {burping && (
        <>
          <span
            aria-hidden="true"
            style={{ '--puff-x': '-14px', '--puff-y': '-24px' } as React.CSSProperties}
            className="pointer-events-none absolute top-0 left-3 h-2 w-2 rounded-full bg-stone-300 bin-puff"
          />
          <span
            aria-hidden="true"
            style={{ '--puff-x': '0px', '--puff-y': '-30px', animationDelay: '70ms' } as React.CSSProperties}
            className="pointer-events-none absolute top-0 left-5 h-2.5 w-2.5 rounded-full bg-stone-300 bin-puff"
          />
          <span
            aria-hidden="true"
            style={{ '--puff-x': '14px', '--puff-y': '-22px', animationDelay: '130ms' } as React.CSSProperties}
            className="pointer-events-none absolute top-0 right-3 h-2 w-2 rounded-full bg-stone-300 bin-puff"
          />
        </>
      )}

      <svg viewBox="0 0 36 36" className="h-8 w-8" fill="none" aria-hidden="true">
        <g
          className={`bin-lid ${
            slamming ? 'bin-lid--slam' : lidOpen ? 'bin-lid--open' : ''
          }`}
        >
          <path d="M7 11H29" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
          <path
            d="M14 11V8.5C14 7.67 14.67 7 15.5 7H20.5C21.33 7 22 7.67 22 8.5V11"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
          />
        </g>
        <path
          d="M10 14L11.5 29C11.6 30.1 12.5 31 13.6 31H22.4C23.5 31 24.4 30.1 24.5 29L26 14"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M15 18V26M18 18V26M21 18V26"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          opacity="0.7"
        />
      </svg>
    </div>
  );
};
