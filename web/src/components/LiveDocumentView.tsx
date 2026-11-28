import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, ExternalLink, FileText, ShieldCheck } from "lucide-react";
import type { Doc, EntryEvidenceSnapshot, ExtractedFact } from "@/api/types";

/**
 * Held PBC documents from the live engine: the original file (HTML in a sandboxed iframe, images,
 * CSV as a table, PDF via the browser) next to the parsed fields, with the fields the engine's
 * evidence cites flagged and linked back to the hypothesis that uses them.
 */
export function LiveDocumentView({
  docs,
  initialDocId,
  citations = [],
  compact = false,
}: {
  docs: Doc[];
  initialDocId?: string;
  citations?: EntryEvidenceSnapshot["evidence"];
  compact?: boolean;
}) {
  const [activeId, setActiveId] = useState<string>(initialDocId ?? docs[0]?.id ?? "");
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    const preferred = docs.find((d) => d.id === initialDocId) ?? docs.find((d) => d.facts.some(isCited));
    setActiveId(preferred?.id ?? docs[0]?.id ?? "");
    setShowAll(false);
  }, [docs, initialDocId]);

  const doc = docs.find((d) => d.id === activeId) ?? docs[0];
  if (!doc) return null;

  const cited = doc.facts.filter(isCited);
  const context = doc.facts.filter((f) => !isCited(f));
  const shownContext = showAll ? context : context.slice(0, compact ? 8 : 14);
  const docCitations = citations.filter((c) => c.documentId === doc.id);

  return (
    <div className="space-y-3">
      {docs.length > 1 && (
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Held documents for this entry">
          {docs.map((d) => {
            const active = d.id === doc.id;
            const flagged = d.facts.some(isCited);
            return (
              <button
                key={d.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setActiveId(d.id)}
                title={d.title ?? d.id}
                className={`min-h-[2rem] rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] font-medium ${
                  active
                    ? "border-accent bg-accent-soft text-accent"
                    : flagged
                      ? "border-bad bg-bad-soft text-bad"
                      : "border-rule bg-paper-3 text-muted hover:text-ink"
                }`}
              >
                {d.docKind ? d.docKind.replace(/_/g, " ") : d.kind}
              </button>
            );
          })}
        </div>
      )}

      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[var(--text-sm)] font-medium text-ink">{doc.title ?? doc.id}</p>
          <p className="measured truncate text-[var(--text-xs)] text-muted" title={doc.sha256}>
            {doc.id}
            {doc.sha256 ? ` · sha256 ${doc.sha256.slice(0, 12)}…` : ""}
            {doc.entries && doc.entries.length > 1 ? ` · covers ${doc.entries.length} entries` : ""}
          </p>
        </div>
        <a
          href={doc.viewPath ?? doc.downloadPath}
          target="_blank"
          rel="noreferrer noopener"
          className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] no-underline whitespace-nowrap"
        >
          <ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <span>Open original</span>
        </a>
      </div>

      <DocumentPreview doc={doc} compact={compact} />

      {cited.length > 0 && (
        <div className="space-y-2">
          <p className="text-[var(--text-xs)] font-medium text-ink">Fields the engine cites</p>
          {cited.map((fact) => (
            <CitedFact key={fact.id} fact={fact} />
          ))}
        </div>
      )}

      {docCitations.length > 0 && (
        <ul className="space-y-1 text-[var(--text-xs)] text-ink-2">
          {docCitations.slice(0, 6).map((c) => (
            <li key={c.id}>
              Evidence {c.id} on hypothesis {c.hypothesisId}
              {c.personId && (
                <>
                  {" "}
                  (
                  <Link to={`/people/${encodeURIComponent(c.personId)}`} className="text-cool hover:text-accent">
                    {c.personName ?? c.personId}
                  </Link>
                  )
                </>
              )}
              : {c.kind.replace(/_/g, " ")}
              {c.slot && c.slot !== "none" ? `, ${c.slot}` : ""}
            </li>
          ))}
        </ul>
      )}

      {context.length > 0 && (
        <div className="overflow-hidden rounded-[var(--radius-pill)] border border-rule bg-paper">
          <p className="border-b border-rule px-3.5 py-2 text-[var(--text-xs)] font-medium text-muted">
            Parsed fields ({context.length.toLocaleString()}
            {doc.factsTruncated ? ` of ${(context.length + doc.factsTruncated).toLocaleString()}` : ""})
          </p>
          <dl className="divide-y divide-rule text-[var(--text-xs)]">
            {shownContext.map((fact) => (
              <div key={fact.id} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-3 px-3.5 py-1.5">
                <dt className="truncate text-muted" title={fact.label}>
                  {fact.label}
                </dt>
                <dd className="break-words text-ink">{fact.value || "-"}</dd>
              </div>
            ))}
          </dl>
          {context.length > shownContext.length && (
            <button
              type="button"
              onClick={() => setShowAll(true)}
              className="w-full border-t border-rule px-3.5 py-2 text-left text-[var(--text-xs)] font-medium text-ink-2 hover:text-ink"
            >
              Show all {context.length.toLocaleString()} fields
            </button>
          )}
        </div>
      )}

      {doc.facts.length === 0 && (
        <p className="text-[var(--text-xs)] text-muted">
          No parsed fields for this document yet (scanned PDF or image awaiting extraction). The original file is above.
        </p>
      )}
    </div>
  );
}

function isCited(f: ExtractedFact): boolean {
  return f.evidenceId != null || f.relation !== "context";
}

function CitedFact({ fact }: { fact: ExtractedFact }) {
  const against = fact.relation === "contradiction";
  return (
    <div
      className={`rounded-[var(--radius-pill)] border p-3 ${
        against ? "border-bad bg-bad-soft" : "border-ok bg-ok-soft"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className={`inline-flex items-center gap-1.5 text-[var(--text-xs)] font-medium ${against ? "text-bad" : "text-ok"}`}>
          {against ? (
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          ) : (
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          )}
          <span>{fact.label}</span>
        </span>
        <span className="measured text-[var(--text-xs)] text-muted">
          {[fact.slot && fact.slot !== "none" ? fact.slot : null, fact.evidenceKind?.replace(/_/g, " ")]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </div>
      <p className="measured mt-1 break-words text-[var(--text-xs)] text-ink">{fact.value || "-"}</p>
      {fact.note && <p className="mt-1 text-[var(--text-xs)] text-ink-2">{fact.note}</p>}
    </div>
  );
}

function DocumentPreview({ doc, compact }: { doc: Doc; compact: boolean }) {
  const height = compact ? "h-56" : "h-72";
  if (doc.kind === "html") {
    return (
      <iframe
        key={doc.id}
        title={doc.title ?? doc.id}
        sandbox=""
        src={doc.downloadPath}
        className={`${height} w-full rounded-[var(--radius-pill)] border border-rule bg-white`}
      />
    );
  }
  if (doc.kind === "image") {
    return (
      <div className="overflow-auto rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-2">
        <img src={doc.viewPath ?? doc.downloadPath} alt={doc.title ?? doc.id} className="mx-auto max-h-80 w-auto" />
      </div>
    );
  }
  if (doc.kind === "csv" && doc.csvRows && doc.csvRows.length > 0) {
    const [head, ...body] = doc.csvRows;
    return (
      <div className="max-h-72 overflow-auto rounded-[var(--radius-pill)] border border-rule bg-paper-3">
        <table className="w-full border-collapse text-left text-[var(--text-xs)]">
          <thead className="sticky top-0 bg-paper-3">
            <tr className="border-b border-rule">
              {head.map((h, i) => (
                <th key={`${h}-${i}`} className="whitespace-nowrap px-2.5 py-2 font-medium text-muted">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {body.map((r, ri) => (
              <tr key={ri} className="border-b border-rule last:border-0">
                {r.map((cell, ci) => (
                  <td key={ci} className="whitespace-nowrap px-2.5 py-1.5 text-ink">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  if (doc.kind === "pdf" && doc.viewPath) {
    return (
      <iframe
        key={doc.id}
        title={doc.title ?? doc.id}
        src={doc.viewPath}
        className={`${compact ? "h-72" : "h-96"} w-full rounded-[var(--radius-pill)] border border-rule bg-white`}
      />
    );
  }
  return (
    <div className="flex items-center gap-2.5 rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-4 text-[var(--text-xs)] text-ink-2">
      <FileText className="h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
      <span>
        {doc.kind === "pdf" ? "PDF document" : "Document"} ({doc.contentType ?? doc.kind}). Use Open original to view the file;
        its parsed fields are listed below.
      </span>
    </div>
  );
}
