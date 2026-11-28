import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ExternalLink, FileText, Quote, X } from "lucide-react";
import {
  humanKind,
  rawDocumentUrl,
  useApiDocument,
  useEngineHealth,
  viewableDocumentUrl,
  type ApiDocField,
} from "@/api/engine";

export interface FieldHighlight {
  label?: string | null;
  value?: string | null;
}

type RawKind = "html" | "csv" | "pdf" | "image" | "other";

function rawKind(contentType: string | null | undefined, filename: string | undefined): RawKind {
  const ct = (contentType ?? "").toLowerCase();
  const name = (filename ?? "").toLowerCase();
  if (ct.includes("html") || name.endsWith(".html") || name.endsWith(".htm")) return "html";
  if (ct.includes("csv") || name.endsWith(".csv")) return "csv";
  if (ct.includes("pdf") || name.endsWith(".pdf")) return "pdf";
  if (ct.startsWith("image/") || /\.(png|jpe?g|gif|webp)$/.test(name)) return "image";
  return "other";
}

function norm(text: string | null | undefined): string {
  return (text ?? "").replace(/\s+/g, " ").trim().toLowerCase();
}

/** True when a parsed field is the cited one. */
export function isHighlightedField(field: ApiDocField, h: FieldHighlight | undefined): boolean {
  if (!h || (!h.label && !h.value)) return false;
  const labelOk = !h.label || norm(field.label) === norm(h.label);
  const valueOk = !h.value || norm(field.value) === norm(h.value);
  return labelOk && valueOk;
}

/** Candidate strings to find in the original document, most specific first. */
function needles(value: string | null | undefined): string[] {
  const v = (value ?? "").replace(/\s+/g, " ").trim();
  if (!v) return [];
  const out = [v];
  const paren = /^(.*?)\s*\(([^()]+)\)\s*$/.exec(v);
  if (paren) {
    if (paren[1].trim().length >= 3) out.push(paren[1].trim());
    if (paren[2].trim().length >= 3) out.push(paren[2].trim());
  }
  return out;
}

function tokenColor(name: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

/**
 * The HTML document as inert markup with the cited value wrapped in <mark>. Parsed with DOMParser (never
 * executed), scripts and event handlers removed, network blocked by a CSP meta, shown in a sandboxed
 * iframe without allow-scripts.
 */
function highlightedHtml(html: string, h: FieldHighlight | undefined): { srcdoc: string; found: boolean } {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("script, iframe, object, embed, link[rel='import']").forEach((el) => el.remove());
  doc.querySelectorAll("*").forEach((el) => {
    for (const attr of Array.from(el.attributes)) {
      if (attr.name.toLowerCase().startsWith("on")) el.removeAttribute(attr.name);
    }
  });
  const csp = doc.createElement("meta");
  csp.setAttribute("http-equiv", "Content-Security-Policy");
  csp.setAttribute("content", "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:");
  doc.head.prepend(csp);
  const style = doc.createElement("style");
  const fill = tokenColor("--color-accent-soft", "Highlight");
  const edge = tokenColor("--color-accent", "CanvasText");
  style.textContent = `mark.ac-cite{background:${fill};color:inherit;outline:2px solid ${edge};outline-offset:1px;border-radius:2px;padding:0 2px}
mark.ac-cite-label{background:transparent;color:inherit;text-decoration:underline 2px ${edge};text-underline-offset:3px}`;
  doc.head.append(style);

  let found = false;
  const body = doc.body;
  if (body && h) {
    const textNodes: Text[] = [];
    const walker = doc.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    let n = walker.nextNode();
    while (n) {
      if ((n.nodeValue ?? "").trim()) textNodes.push(n as Text);
      n = walker.nextNode();
    }
    const labelNorm = norm(h.label);
    const nearLabel = (t: Text): boolean => {
      if (!labelNorm) return true;
      let el: Element | null = t.parentElement;
      for (let i = 0; i < 4 && el; i += 1) {
        if (norm(el.textContent).includes(labelNorm)) return true;
        el = el.parentElement;
      }
      return false;
    };
    const wrap = (t: Text, needle: string, cls: string): boolean => {
      const text = t.nodeValue ?? "";
      let idx = text.indexOf(needle);
      if (idx < 0) idx = text.toLowerCase().indexOf(needle.toLowerCase());
      if (idx < 0) return false;
      const after = t.splitText(idx);
      after.splitText(needle.length);
      const mark = doc.createElement("mark");
      mark.className = cls;
      after.parentNode?.replaceChild(mark, after);
      mark.appendChild(after);
      return true;
    };
    for (const needle of needles(h.value)) {
      const hits = textNodes.filter((t) => (t.nodeValue ?? "").toLowerCase().includes(needle.toLowerCase()));
      if (hits.length === 0) continue;
      const preferred = hits.filter(nearLabel);
      const chosen = (preferred.length ? preferred : hits).slice(0, 3);
      for (const t of chosen) found = wrap(t, needle, "ac-cite") || found;
      if (found) break;
    }
    if (h.label) {
      const labelHit = textNodes.find((t) => norm(t.nodeValue) === labelNorm || norm(t.nodeValue) === `${labelNorm}:`);
      if (labelHit) {
        wrap(labelHit, (labelHit.nodeValue ?? "").trim(), "ac-cite-label");
        if (!found && !h.value) found = true;
      }
    }
  }
  return { srcdoc: `<!doctype html>${doc.documentElement.outerHTML}`, found };
}

function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else if (ch === '"') {
        quoted = false;
      } else {
        cell += ch;
      }
      continue;
    }
    if (ch === '"') quoted = true;
    else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += ch;
  }
  if (cell || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

function useRawText(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["api", "raw-text", id],
    queryFn: async () => {
      const res = await fetch(rawDocumentUrl(id));
      if (!res.ok) throw new Error(`Could not load the original file (HTTP ${res.status}).`);
      return res.text();
    },
    enabled,
    staleTime: 5 * 60_000,
  });
}

function HtmlOriginal({ id, html, highlight, heightClass }: { id: string; html: string; highlight?: FieldHighlight; heightClass: string }) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const { srcdoc, found } = useMemo(() => highlightedHtml(html, highlight), [html, highlight]);

  function onLoad() {
    // allow-same-origin without allow-scripts: the page cannot run code; the parent may scroll it.
    try {
      const mark = frameRef.current?.contentDocument?.querySelector("mark.ac-cite, mark.ac-cite-label");
      mark?.scrollIntoView({ block: "center" });
    } catch {
      // ignore: nothing to scroll
    }
  }

  return (
    <div className="space-y-1.5">
      <iframe
        ref={frameRef}
        key={`${id}-${highlight?.label ?? ""}-${highlight?.value ?? ""}`}
        title={`Original document ${id}`}
        sandbox="allow-same-origin"
        srcDoc={srcdoc}
        onLoad={onLoad}
        className={`${heightClass} w-full rounded-[var(--radius-pill)] border border-rule bg-white`}
      />
      {highlight?.value && !found && (
        <p className="text-[var(--text-xs)] text-muted">
          The quoted value is split across the layout of this file, so it is not marked above; the parsed field below is the exact text.
        </p>
      )}
    </div>
  );
}

function CsvOriginal({ text, highlight, heightClass }: { text: string; highlight?: FieldHighlight; heightClass: string }) {
  const rows = useMemo(() => parseCsv(text), [text]);
  const boxRef = useRef<HTMLDivElement>(null);
  const valueN = norm(highlight?.value);
  const labelN = norm(highlight?.label);

  const cellHit = (cell: string) => Boolean(valueN) && norm(cell) === valueN;
  const rowHit = (row: string[]) =>
    (Boolean(labelN) && norm(row[0]) === labelN && (!valueN || row.some((c) => norm(c) === valueN))) ||
    (!labelN && row.some(cellHit));

  useEffect(() => {
    const box = boxRef.current;
    const hit = box?.querySelector<HTMLElement>("[data-cite='row'], [data-cite='cell']");
    if (box && hit) box.scrollTop = Math.max(0, hit.offsetTop - box.clientHeight / 2);
  }, [rows, valueN, labelN]);

  return (
    <div ref={boxRef} className={`${heightClass} overflow-auto rounded-[var(--radius-pill)] border border-rule bg-paper-3`}>
      <table className="w-full border-collapse text-left text-[var(--text-xs)]">
        <tbody>
          {rows.map((row, ri) => {
            if (row.length === 1 && row[0] === "") {
              return (
                <tr key={ri} aria-hidden="true">
                  <td className="h-2" colSpan={8} />
                </tr>
              );
            }
            const hitRow = rowHit(row);
            return (
              <tr
                key={ri}
                data-cite={hitRow ? "row" : undefined}
                className={`border-b border-rule last:border-0 ${hitRow ? "bg-accent-soft" : ""}`}
              >
                {row.map((cell, ci) => {
                  const hit = cellHit(cell);
                  return (
                    <td
                      key={ci}
                      data-cite={hit && !hitRow ? "cell" : undefined}
                      className={`whitespace-nowrap px-2.5 py-1.5 ${ci === 0 ? "text-muted" : "measured text-ink"} ${
                        hit ? "font-medium text-ink outline outline-2 outline-accent" : ""
                      }`}
                    >
                      {cell}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/**
 * One held document from the engine: the quoted field, the original file with that field marked, and
 * every parsed field (the cited one flagged). Read-only.
 */
export function SourceDocumentView({
  documentId,
  highlight,
  compact = false,
  showFields = true,
  heightClass,
}: {
  documentId: string;
  highlight?: FieldHighlight;
  compact?: boolean;
  showFields?: boolean;
  heightClass?: string;
}) {
  const { data, isLoading, error } = useApiDocument(documentId);
  const { data: health } = useEngineHealth();
  const kind = rawKind(data?.document.content_type, data?.document.filename);
  const raw = useRawText(documentId, Boolean(data) && (kind === "html" || kind === "csv"));
  const [allFields, setAllFields] = useState(false);
  const height = heightClass ?? (compact ? "h-64" : "h-[26rem]");

  if (isLoading) {
    return (
      <div className="space-y-2" aria-busy="true">
        <div className="skeleton-block h-5 w-56" />
        <div className={`skeleton-block ${height} w-full`} />
      </div>
    );
  }
  if (error || !data) {
    return (
      <div role="alert" className="flex items-start gap-2 rounded-[var(--radius-pill)] border border-bad bg-bad-soft p-3 text-[var(--text-xs)] text-bad">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{error instanceof Error ? error.message : `Document ${documentId} could not be loaded.`}</span>
      </div>
    );
  }

  const d = data.document;
  const cited = data.fields.filter((f) => isHighlightedField(f, highlight));
  const others = data.fields.filter((f) => !isHighlightedField(f, highlight));
  const shown = allFields ? others : others.slice(0, compact ? 0 : 10);
  const dataset = health?.dataset ?? "practice";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex items-center gap-1.5 text-[var(--text-sm)] font-medium text-ink">
            <FileText className="h-4 w-4 shrink-0 text-cool" aria-hidden="true" />
            <span>{humanKind(d.kind)}</span>
          </p>
          <p className="measured mt-0.5 truncate text-[var(--text-xs)] text-muted" title={d.content_sha ?? undefined}>
            {d.document_id} · {d.filename}
            {d.content_sha ? ` · sha256 ${d.content_sha.slice(0, 12)}…` : ""}
          </p>
        </div>
        <a
          href={kind === "pdf" || kind === "image" ? viewableDocumentUrl(dataset, d.document_id) : rawDocumentUrl(d.document_id)}
          target="_blank"
          rel="noreferrer noopener"
          className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] no-underline whitespace-nowrap"
        >
          <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Open original</span>
        </a>
      </div>

      {(highlight?.label || highlight?.value) && (
        <figure className="rounded-[var(--radius-pill)] border border-accent bg-accent-soft px-3.5 py-2.5">
          <figcaption className="flex items-center gap-1.5 text-[var(--text-xs)] font-medium text-accent">
            <Quote className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{highlight.label ?? "Quoted value"}</span>
          </figcaption>
          <blockquote className="measured mt-1 break-words text-[var(--text-sm)] font-medium text-ink">
            {highlight.value || "(blank)"}
          </blockquote>
          {highlight.value && cited.length === 0 && data.fields.length > 0 && (
            <p className="mt-1 text-[var(--text-xs)] text-ink-2">Quoted by the engine; not one of the parsed label and value pairs below.</p>
          )}
        </figure>
      )}

      {kind === "html" && raw.data != null && <HtmlOriginal id={d.document_id} html={raw.data} highlight={highlight} heightClass={height} />}
      {kind === "csv" && raw.data != null && <CsvOriginal text={raw.data} highlight={highlight} heightClass={height} />}
      {(kind === "html" || kind === "csv") && raw.isLoading && <div className={`skeleton-block ${height} w-full`} />}
      {(kind === "html" || kind === "csv") && raw.error instanceof Error && (
        <p className="text-[var(--text-xs)] text-bad">{raw.error.message}</p>
      )}
      {kind === "pdf" && (
        <iframe
          title={`Original document ${d.document_id}`}
          src={viewableDocumentUrl(dataset, d.document_id)}
          className={`${height} w-full rounded-[var(--radius-pill)] border border-rule bg-white`}
        />
      )}
      {kind === "image" && (
        <div className={`${height} overflow-auto rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-2`}>
          <img src={viewableDocumentUrl(dataset, d.document_id)} alt={`${humanKind(d.kind)} ${d.document_id}`} className="mx-auto w-auto max-w-full" />
        </div>
      )}
      {kind === "other" && (
        <p className="text-[var(--text-xs)] text-muted">This file type is not previewed here; use Open original.</p>
      )}

      {showFields && data.fields.length > 0 && (
        <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
          <p className="border-b border-rule px-3.5 py-2 text-[var(--text-xs)] font-medium text-muted">
            Parsed fields ({data.fields.length.toLocaleString()})
          </p>
          <dl className="divide-y divide-rule text-[var(--text-xs)]">
            {cited.map((f) => (
              <div key={f.id} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-3 bg-accent-soft px-3.5 py-1.5">
                <dt className="truncate font-medium text-accent" title={f.label}>
                  {f.label}
                </dt>
                <dd className="measured break-words font-medium text-ink">{f.value || "-"}</dd>
              </div>
            ))}
            {shown.map((f) => (
              <div key={f.id} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-3 px-3.5 py-1.5">
                <dt className="truncate text-muted" title={f.label}>
                  {f.section ? `${f.section} · ` : ""}
                  {f.label}
                </dt>
                <dd className="break-words text-ink">{f.value || "-"}</dd>
              </div>
            ))}
          </dl>
          {others.length > shown.length && (
            <button
              type="button"
              onClick={() => setAllFields(true)}
              className="w-full border-t border-rule px-3.5 py-2 text-left text-[var(--text-xs)] font-medium text-ink-2 hover:text-ink"
            >
              Show all {data.fields.length.toLocaleString()} fields
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export interface SourceDocumentTarget {
  documentId: string;
  highlight?: FieldHighlight;
  entryNumber?: string | null;
  /** One line on why this document is open (slot, edge, evidence row). */
  context?: string;
}

/** A modal over SourceDocumentView, with a way out to the full Evidence viewer. */
export function SourceDocumentDialog({ target, onClose }: { target: SourceDocumentTarget | null; onClose: () => void }) {
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!target) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.stopPropagation();
        onCloseRef.current();
      }
    }
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [target]);

  if (!target) return null;
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="source-doc-title"
      className="ac-scrim fixed inset-0 z-[var(--z-modal)] flex items-center justify-center p-4"
      style={{ background: "var(--color-scrim)" }}
      onClick={(e) => {
        // stop here: this dialog may sit inside another modal whose scrim also closes on click
        e.stopPropagation();
        onClose();
      }}
    >
      <div className="ac-modal overlay-surface flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 border-b border-rule px-5 py-3.5">
          <div className="min-w-0">
            <h2 id="source-doc-title" className="editorial-dialog-title text-ink">
              Source document
            </h2>
            {target.context && <p className="mt-0.5 text-[var(--text-xs)] text-ink-2">{target.context}</p>}
          </div>
          <button type="button" onClick={onClose} className="btn min-h-[2rem] px-2" aria-label="Close source document">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          <SourceDocumentView documentId={target.documentId} highlight={target.highlight} />
        </div>
        {target.entryNumber && (
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-rule px-5 py-3">
            <Link
              to={`/evidence?entry=${encodeURIComponent(target.entryNumber)}&doc=${encodeURIComponent(target.documentId)}`}
              onClick={onClose}
              className="btn min-h-[2rem] px-3 text-[var(--text-xs)] no-underline"
            >
              <span>Open entry {target.entryNumber} in the Evidence viewer</span>
            </Link>
          </div>
        )}
      </div>
    </div>
  );
}
