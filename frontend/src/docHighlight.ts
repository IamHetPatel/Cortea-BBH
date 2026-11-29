import type { DocumentHighlight } from './types';

const SEV_RANK: Record<DocumentHighlight['severity'], number> = {
  fraud: 3,
  caution: 2,
  cleared: 1,
};

const INJECTED_HIGHLIGHT_CSS = `
<style id="fp-highlight-styles">
  .fp-hl-row-fraud { background: #fff1f2 !important; box-shadow: inset 3px 0 0 #e11d48 !important; }
  .fp-hl-row-caution { background: #fffbeb !important; box-shadow: inset 3px 0 0 #d97706 !important; }
  .fp-hl-row-cleared { background: #ecfdf5 !important; box-shadow: inset 3px 0 0 #059669 !important; }
  tr.fp-hl-row-fraud > td, tr.fp-hl-row-fraud > th { background: #fff1f2 !important; }
  tr.fp-hl-row-caution > td, tr.fp-hl-row-caution > th { background: #fffbeb !important; }
  tr.fp-hl-row-cleared > td, tr.fp-hl-row-cleared > th { background: #ecfdf5 !important; }
  mark.fp-hl-mark { padding: 1px 3px; border-radius: 3px; font-weight: 600; cursor: help; }
  mark.fp-hl-fraud { background: #ffe4e6; color: #881337; }
  mark.fp-hl-caution { background: #fef3c7; color: #78350f; }
  mark.fp-hl-cleared { background: #d1fae5; color: #065f46; }
  .fp-hl-active { outline: 2px solid #1c1917 !important; outline-offset: 2px; border-radius: 3px; }
  mark.fp-find { background: #bae6fd !important; color: #082f49 !important; padding: 0; border-radius: 2px; }
  mark.fp-find.fp-find-active { outline: 2px solid #0369a1; outline-offset: 1px; }
</style>`;

/**
 * The search layer is deliberately separate from evidence highlights: it marks only the matched words (no row
 * tint, no severity) and is numbered on its own. Matches are found per block so that they still work where an
 * evidence <mark> has split the text, and may sit inside such a mark.
 */
function markSearchInHtml(doc: Document, rx: RegExp): number {
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  const blocks = new Map<Element, Text[]>();
  let node: Node | null;
  while ((node = walker.nextNode())) {
    const parent = node.parentElement;
    if (!parent || parent.closest('style, script')) continue;
    const block = parent.closest('td, th, p, li, h1, h2, h3, h4, h5, h6, div, caption, dt, dd, pre') || doc.body;
    const nodes = blocks.get(block);
    if (nodes) nodes.push(node as Text);
    else blocks.set(block, [node as Text]);
  }

  let count = 0;
  for (const nodes of blocks.values()) {
    const joined = nodes.map((n) => n.nodeValue || '').join('');
    const matches = Array.from(joined.matchAll(rx), (m) => ({
      start: m.index,
      end: m.index + m[0].length,
      idx: count++,
    }));
    if (matches.length === 0) continue;

    let offset = 0;
    for (const textNode of nodes) {
      const text = textNode.nodeValue || '';
      const from = offset;
      offset += text.length;
      const inside = matches.filter((m) => m.start < offset && m.end > from);
      if (inside.length === 0) continue;

      const frag = doc.createDocumentFragment();
      let cursor = 0;
      for (const m of inside) {
        const start = Math.max(0, m.start - from);
        const end = Math.min(text.length, m.end - from);
        if (start > cursor) frag.appendChild(doc.createTextNode(text.slice(cursor, start)));
        const mark = doc.createElement('mark');
        mark.className = 'fp-find';
        mark.setAttribute('data-fp-find-idx', String(m.idx));
        mark.textContent = text.slice(start, end);
        frag.appendChild(mark);
        cursor = end;
      }
      if (cursor < text.length) frag.appendChild(doc.createTextNode(text.slice(cursor)));
      textNode.parentNode?.replaceChild(frag, textNode);
    }
  }
  return count;
}

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function buildFlexiblePattern(match: string): RegExp | null {
  const trimmed = match.trim();
  if (trimmed.length < 3) return null;
  // Allow flexible whitespace so multi-word or line-wrapped phrases still match cleanly
  const parts = trimmed.split(/\s+/).map(escapeRegExp);
  try {
    return new RegExp(parts.join('\\s+'), 'gi');
  } catch {
    return null;
  }
}

function upgradeRowSeverity(el: Element, sev: DocumentHighlight['severity'], reason: string) {
  const cur = el.getAttribute('data-fp-row-sev') as DocumentHighlight['severity'] | null;
  if (cur && SEV_RANK[cur] >= SEV_RANK[sev]) return;
  if (cur) el.classList.remove(`fp-hl-row-${cur}`);
  el.classList.add(`fp-hl-row-${sev}`);
  el.setAttribute('data-fp-row-sev', sev);
  if (!el.getAttribute('title')) {
    el.setAttribute('title', reason);
  }
}

/**
 * Safely injects editorial line & token highlights into a sanitized HTML document
 * using DOMParser (never runs scripts, never corrupts tags/attributes).
 */
export function applyHtmlHighlights(
  sanitizedHtml: string,
  highlights: DocumentHighlight[],
  searchRx: RegExp | null = null,
): { html: string; hitCount: number; hitReasons: string[]; findCount: number } {
  const unchanged = { html: sanitizedHtml, hitCount: 0, hitReasons: [] as string[], findCount: 0 };
  if ((!highlights?.length && !searchRx) || typeof DOMParser === 'undefined') {
    return unchanged;
  }

  const ordered = [...(highlights || [])].sort(
    (a, b) => SEV_RANK[b.severity] - SEV_RANK[a.severity] || b.match.length - a.match.length,
  );
  const compiled = ordered
    .map((h) => ({ h, rx: buildFlexiblePattern(h.match) }))
    .filter((x): x is { h: DocumentHighlight; rx: RegExp } => x.rx !== null);

  if (compiled.length === 0 && !searchRx) {
    return unchanged;
  }

  const parser = new DOMParser();
  const doc = parser.parseFromString(sanitizedHtml, 'text/html');
  if (!doc.body) {
    return unchanged;
  }

  // Inject highlight CSS into <head>
  const styleHolder = doc.createElement('div');
  styleHolder.innerHTML = INJECTED_HIGHLIGHT_CSS;
  const styleEl = styleHolder.firstElementChild;
  if (styleEl && doc.head) {
    doc.head.appendChild(styleEl);
  }

  let hitCount = 0;
  const hitReasons: string[] = [];

  // Collect all eligible text nodes first (so DOM mutations don't disturb traversal)
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  const textNodes: Text[] = [];
  let node: Node | null;
  while ((node = walker.nextNode())) {
    const parent = node.parentElement;
    if (!parent) continue;
    const tag = parent.tagName.toLowerCase();
    if (tag === 'style' || tag === 'script' || tag === 'mark') continue;
    if (!node.nodeValue || !node.nodeValue.trim()) continue;
    textNodes.push(node as Text);
  }

  for (const textNode of textNodes) {
    const text = textNode.nodeValue || '';
    // Find non-overlapping matches across all highlights, prioritizing higher severity / longer match
    type Span = { start: number; end: number; h: DocumentHighlight };
    const spans: Span[] = [];

    for (const { h, rx } of compiled) {
      rx.lastIndex = 0;
      let m: RegExpExecArray | null;
      while ((m = rx.exec(text)) !== null) {
        if (m[0].length === 0) break;
        const start = m.index;
        const end = start + m[0].length;
        const overlaps = spans.some((s) => start < s.end && end > s.start);
        if (!overlaps) {
          spans.push({ start, end, h });
        }
      }
    }

    if (spans.length === 0) continue;
    spans.sort((a, b) => a.start - b.start);

    const frag = doc.createDocumentFragment();
    let cursor = 0;
    const rowHost = textNode.parentElement?.closest('tr, p, li, .cell');

    for (const sp of spans) {
      if (sp.start > cursor) {
        frag.appendChild(doc.createTextNode(text.slice(cursor, sp.start)));
      }
      const mark = doc.createElement('mark');
      mark.className = `fp-hl-mark fp-hl-${sp.h.severity}`;
      mark.setAttribute('data-fp-hl-idx', String(hitCount));
      mark.setAttribute('title', sp.h.reason);
      mark.textContent = text.slice(sp.start, sp.end);
      frag.appendChild(mark);
      hitReasons.push(sp.h.reason);
      hitCount += 1;

      if (rowHost) {
        upgradeRowSeverity(rowHost, sp.h.severity, sp.h.reason);
      }
      cursor = sp.end;
    }

    if (cursor < text.length) {
      frag.appendChild(doc.createTextNode(text.slice(cursor)));
    }
    textNode.parentNode?.replaceChild(frag, textNode);
  }

  const findCount = searchRx ? markSearchInHtml(doc, searchRx) : 0;

  return {
    html: `<!doctype html>\n${doc.documentElement.outerHTML}`,
    hitCount,
    hitReasons,
    findCount,
  };
}

export interface HighlightedTextSegment {
  text: string;
  highlight?: DocumentHighlight;
  /** Index of the search match this piece belongs to (independent of evidence highlights). */
  find?: number;
}

export interface HighlightedTextLine {
  lineNo: number;
  raw: string;
  severity: DocumentHighlight['severity'] | null;
  reason: string | null;
  hitIndex: number | null;
  segments: HighlightedTextSegment[];
}

/**
 * Splits extracted text / CSV into line records with inline highlight segments
 * and sequential hit indices for auto-scroll and Prev/Next navigation.
 */
/** Adjacent segments of one evidence highlight (split by search matches) belong to a single evidence mark. */
export function groupByHighlight(segments: HighlightedTextSegment[]): HighlightedTextSegment[][] {
  const groups: HighlightedTextSegment[][] = [];
  for (const seg of segments) {
    const last = groups[groups.length - 1];
    if (last && seg.highlight && last[0].highlight === seg.highlight) last.push(seg);
    else groups.push([seg]);
  }
  return groups;
}

/** Cuts search matches into the existing segments, keeping each piece's evidence highlight. */
function overlaySearch(lines: HighlightedTextLine[], rx: RegExp): number {
  let count = 0;
  for (const line of lines) {
    const matches = Array.from(line.raw.matchAll(rx), (m) => ({
      start: m.index,
      end: m.index + m[0].length,
      idx: count++,
    }));
    if (matches.length === 0) continue;
    let offset = 0;
    line.segments = line.segments.flatMap((seg) => {
      const from = offset;
      offset += seg.text.length;
      const pieces: HighlightedTextSegment[] = [];
      let cursor = 0;
      for (const m of matches) {
        if (m.start >= offset || m.end <= from) continue;
        const start = Math.max(0, m.start - from);
        const end = Math.min(seg.text.length, m.end - from);
        if (start > cursor) pieces.push({ ...seg, text: seg.text.slice(cursor, start) });
        pieces.push({ ...seg, text: seg.text.slice(start, end), find: m.idx });
        cursor = end;
      }
      if (cursor < seg.text.length) pieces.push({ ...seg, text: seg.text.slice(cursor) });
      return pieces;
    });
  }
  return count;
}

export function buildHighlightedTextLines(
  text: string,
  highlights: DocumentHighlight[],
  searchRx: RegExp | null = null,
): { lines: HighlightedTextLine[]; hitCount: number; hitReasons: string[]; findCount: number } {
  const rawLines = (text || '').split(/\r?\n/);
  if (!highlights || highlights.length === 0) {
    const lines: HighlightedTextLine[] = rawLines.map((raw, i) => ({
      lineNo: i + 1,
      raw,
      severity: null,
      reason: null,
      hitIndex: null,
      segments: [{ text: raw }],
    }));
    return {
      lines,
      hitCount: 0,
      hitReasons: [],
      findCount: searchRx ? overlaySearch(lines, searchRx) : 0,
    };
  }

  const ordered = [...highlights].sort(
    (a, b) => SEV_RANK[b.severity] - SEV_RANK[a.severity] || b.match.length - a.match.length,
  );
  const compiled = ordered
    .map((h) => ({ h, rx: buildFlexiblePattern(h.match) }))
    .filter((x): x is { h: DocumentHighlight; rx: RegExp } => x.rx !== null);

  let hitCount = 0;
  const hitReasons: string[] = [];

  const lines: HighlightedTextLine[] = rawLines.map((raw, i) => {
    type Span = { start: number; end: number; h: DocumentHighlight };
    const spans: Span[] = [];
    for (const { h, rx } of compiled) {
      rx.lastIndex = 0;
      let m: RegExpExecArray | null;
      while ((m = rx.exec(raw)) !== null) {
        if (m[0].length === 0) break;
        const start = m.index;
        const end = start + m[0].length;
        if (!spans.some((s) => start < s.end && end > s.start)) {
          spans.push({ start, end, h });
        }
      }
    }

    if (spans.length === 0) {
      return {
        lineNo: i + 1,
        raw,
        severity: null,
        reason: null,
        hitIndex: null,
        segments: [{ text: raw }],
      };
    }

    spans.sort((a, b) => a.start - b.start);
    let topSev: DocumentHighlight['severity'] = spans[0].h.severity;
    let topReason: string = spans[0].h.reason;
    for (const sp of spans) {
      if (SEV_RANK[sp.h.severity] > SEV_RANK[topSev]) {
        topSev = sp.h.severity;
        topReason = sp.h.reason;
      }
    }

    const segments: HighlightedTextSegment[] = [];
    let cursor = 0;
    for (const sp of spans) {
      if (sp.start > cursor) {
        segments.push({ text: raw.slice(cursor, sp.start) });
      }
      segments.push({ text: raw.slice(sp.start, sp.end), highlight: sp.h });
      cursor = sp.end;
    }
    if (cursor < raw.length) {
      segments.push({ text: raw.slice(cursor) });
    }

    const thisHit = hitCount;
    hitCount += 1;
    hitReasons.push(topReason);

    return {
      lineNo: i + 1,
      raw,
      severity: topSev,
      reason: topReason,
      hitIndex: thisHit,
      segments,
    };
  });

  return { lines, hitCount, hitReasons, findCount: searchRx ? overlaySearch(lines, searchRx) : 0 };
}
