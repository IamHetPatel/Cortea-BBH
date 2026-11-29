import React from 'react';

interface VouchIconProps {
  className?: string;
  /** 'tile' renders the full warm-charcoal rounded-square app icon; 'mark' renders the standalone V-checkmark mark. */
  variant?: 'tile' | 'mark';
}

export const VouchIcon: React.FC<VouchIconProps> = ({ className = 'h-6 w-6', variant = 'tile' }) => {
  if (variant === 'mark') {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        viewBox="0 0 512 512"
        aria-hidden="true"
        className={className}
      >
        <path
          fill="currentColor"
          d="M 112 150 L 184 150 L 243 292 L 299 194 L 340.7 217.8 L 240 394 Z"
        />
        <path
          fill="#007A55"
          className="fill-emerald-700"
          d="M 304.5 184.4 L 344.7 114 L 400 114 L 346.2 208.2 Z"
        />
      </svg>
    );
  }

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 512 512"
      aria-hidden="true"
      className={className}
    >
      <rect x="0" y="0" width="512" height="512" rx="112" ry="112" fill="#1C1917" className="fill-stone-900" />
      <path
        fill="#FAFAF9"
        d="M 112 150 L 184 150 L 243 292 L 299 194 L 340.7 217.8 L 240 394 Z"
      />
      <path
        fill="#007A55"
        className="fill-emerald-700"
        d="M 304.5 184.4 L 344.7 114 L 400 114 L 346.2 208.2 Z"
      />
    </svg>
  );
};
