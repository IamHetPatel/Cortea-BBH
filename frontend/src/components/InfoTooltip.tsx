import React from 'react';

interface Props {
  content: string;
  align?: 'center' | 'right' | 'left';
  position?: 'top' | 'bottom';
  children: React.ReactNode;
}

export const InfoTooltip: React.FC<Props> = ({
  content,
  align = 'center',
  position = 'top',
  children,
}) => {
  const alignClass =
    align === 'right'
      ? 'right-0'
      : align === 'left'
        ? 'left-0'
        : 'left-1/2 -translate-x-1/2';

  const posClass = position === 'bottom' ? 'top-full mt-2' : 'bottom-full mb-2';

  return (
    <span className="group/tip relative inline-flex items-center">
      {children}
      <span
        role="tooltip"
        className={`pointer-events-none invisible absolute z-50 w-64 rounded-lg bg-stone-900 px-3 py-2 text-left text-[11px] leading-relaxed font-normal text-stone-100 opacity-0 shadow-lg transition duration-150 group-hover/tip:visible group-hover/tip:opacity-100 group-focus-within/tip:visible group-focus-within/tip:opacity-100 ${alignClass} ${posClass}`}
      >
        {content}
      </span>
    </span>
  );
};
