import React from 'react';
import { splitByRegex } from '../searchTerms';

/** Sky = "this is what you searched for". Rose, amber and emerald are reserved for evidence. */
export const SEARCH_MARK_CLASS = 'rounded-xs bg-sky-200 text-sky-950';

export const SearchMarks: React.FC<{ text: string; pattern: RegExp | null }> = ({ text, pattern }) => (
  <>
    {splitByRegex(text, pattern).map((part, i) =>
      part.hit ? (
        <mark key={i} data-search-mark className={SEARCH_MARK_CLASS}>
          {part.text}
        </mark>
      ) : (
        <React.Fragment key={i}>{part.text}</React.Fragment>
      ),
    )}
  </>
);

/** Scroll `target` to the middle of `box` without moving the outer page. */
export function scrollWithin(box: HTMLElement, target: HTMLElement, behavior: ScrollBehavior = 'smooth') {
  const boxRect = box.getBoundingClientRect();
  const rect = target.getBoundingClientRect();
  const top = box.scrollTop + (rect.top - boxRect.top) - box.clientHeight / 2 + rect.height / 2;
  box.scrollTo({ top: Math.max(0, top), behavior });
}
