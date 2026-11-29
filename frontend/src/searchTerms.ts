/**
 * Query parsing for file search. Mirrors `backend/file_search.py` so the palette and the viewers
 * mark exactly what the server matched.
 */
const MIN_QUERY_CHARS = 2;
const MAX_TERMS = 8;

export function parseSearchTerms(query: string): string[] {
  const q = (query || '').trim();
  if (q.length < MIN_QUERY_CHARS) return [];
  const terms = new Map<string, string>();
  for (const m of q.matchAll(/"([^"]*)"|(\S+)/g)) {
    const raw = m[1] ?? m[2].replace(/^"+|"+$/g, '');
    const term = raw.split(/\s+/).filter(Boolean).join(' ');
    if (term && !terms.has(term.toLowerCase())) terms.set(term.toLowerCase(), term);
  }
  return Array.from(terms.values()).slice(0, MAX_TERMS);
}

const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Literal match; whitespace is flexible and numbers also match with thousands separators. */
function termSource(term: string): string {
  const number = /^\$?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?$/.exec(term);
  if (!number) return term.split(' ').map(escapeRegExp).join('\\s+');
  const digits = number[1].replace(/,/g, '');
  const head = digits.length % 3 || 3;
  const groups = [digits.slice(0, head)];
  for (let i = head; i < digits.length; i += 3) groups.push(digits.slice(i, i + 3));
  return groups.join(',?') + escapeRegExp(number[2] || '');
}

/** One global, case-insensitive pattern for every term in the query, or null for a too-short query. */
export function buildSearchRegex(query: string | null | undefined): RegExp | null {
  const sources = parseSearchTerms(query || '')
    .map(termSource)
    .sort((a, b) => b.length - a.length);
  return sources.length ? new RegExp(sources.join('|'), 'gi') : null;
}

export interface TextPart {
  text: string;
  hit: boolean;
}

export function splitByRegex(text: string, rx: RegExp | null): TextPart[] {
  if (!rx) return [{ text, hit: false }];
  const parts: TextPart[] = [];
  let cursor = 0;
  for (const m of text.matchAll(rx)) {
    if (m.index > cursor) parts.push({ text: text.slice(cursor, m.index), hit: false });
    parts.push({ text: m[0], hit: true });
    cursor = m.index + m[0].length;
  }
  if (cursor < text.length) parts.push({ text: text.slice(cursor), hit: false });
  return parts;
}
