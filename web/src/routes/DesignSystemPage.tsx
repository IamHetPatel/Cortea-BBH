import { useState } from "react";
import {
  AlertTriangle,
  Check,
  Database,
  FileText,
  Hash,
  Loader2,
  Monitor,
  RefreshCw,
  User,
} from "lucide-react";
import { CitationChip } from "@/components/CitationChip";
import { FixtureTag } from "@/components/FixtureTag";
import { SeverityMeter } from "@/components/SeverityMeter";
import { StatusBadge } from "@/components/StatusBadge";
import { useWorkspaceStore } from "@/store/workspaceStore";

const SURFACE_TOKENS = [
  { name: "--color-paper", label: "Canvas", cls: "bg-paper" },
  { name: "--color-paper-2", label: "Panel", cls: "bg-paper-2" },
  { name: "--color-paper-3", label: "Recessed well", cls: "bg-paper-3" },
];

const SEMANTIC_TOKENS = [
  {
    name: "--color-accent",
    role: "Person / primary human action",
    swatch: "bg-accent",
    soft: "bg-accent-soft border-accent text-accent",
  },
  {
    name: "--color-cool",
    role: "System record / ledger / document",
    swatch: "bg-cool",
    soft: "bg-cool-soft border-cool text-cool",
  },
  {
    name: "--color-ok",
    role: "Cleared colleague / gate passed",
    swatch: "bg-ok",
    soft: "bg-ok-soft border-ok text-ok",
  },
  {
    name: "--color-bad",
    role: "Proven contradiction / destructive only",
    swatch: "bg-bad",
    soft: "bg-bad-soft border-bad text-bad",
  },
];

export function DesignSystemPage() {
  const { colorMode, toggleColorMode, presentationMode, togglePresentationMode } =
    useWorkspaceStore();
  const [activeField, setActiveField] = useState<"payee" | "amount">("payee");

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule pb-5">
        <div className="min-w-0">
          <h1>Design system</h1>
          <p className="mt-1.5 max-w-[62ch] text-[var(--text-sm)] text-ink-2">
            Locked Hallmark Console system (graphite dark and paper light) for Cortea Audit Clue. Self-hosted Host Grotesk and Atkinson Hyperlegible Mono.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={toggleColorMode} className="btn">
            Active colourway: {colorMode === "dark" ? "Graphite (dark)" : "Paper (light)"}
          </button>
          <button
            type="button"
            onClick={togglePresentationMode}
            className={`btn ${presentationMode ? "btn-primary" : ""}`}
          >
            <Monitor className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>Presentation 125%: {presentationMode ? "On" : "Off"}</span>
          </button>
        </div>
      </div>

      {/* Surfaces & Semantic Tokens */}
      <section className="space-y-3" aria-labelledby="ds-tokens-heading">
        <h2 id="ds-tokens-heading">Surfaces and semantic signals</h2>
        <div className="console-seam-grid grid-cols-1 md:grid-cols-3">
          {SURFACE_TOKENS.map((token) => (
            <div key={token.name} className="p-4">
              <div
                className={`h-14 rounded-[var(--radius-pill)] border border-rule ${token.cls}`}
              />
              <div className="mt-3 flex items-baseline justify-between gap-2">
                <span className="text-[var(--text-sm)] font-medium text-ink">
                  {token.label}
                </span>
                <span className="measured text-[var(--text-xs)] text-muted">
                  {token.name}
                </span>
              </div>
            </div>
          ))}
        </div>

        <div className="console-seam-grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
          {SEMANTIC_TOKENS.map((item) => (
            <div key={item.name} className="p-4">
              <div className="flex items-center gap-2.5">
                <span
                  className={`h-4 w-4 shrink-0 rounded-[var(--radius-chip)] ${item.swatch}`}
                  aria-hidden="true"
                />
                <span className="measured text-[var(--text-xs)] text-ink">
                  {item.name}
                </span>
              </div>
              <p className="mt-2 text-[var(--text-xs)] text-ink-2">{item.role}</p>
              <div
                className={`mt-3 inline-flex rounded-[var(--radius-chip)] border px-2.5 py-1 text-[var(--text-xs)] font-medium ${item.soft}`}
              >
                Soft tint pairing
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Typography */}
      <section className="space-y-3" aria-labelledby="ds-type-heading">
        <h2 id="ds-type-heading">Typography and measured artifacts</h2>
        <div className="console-panel divide-y divide-rule">
          <div className="p-4">
            <p className="text-[var(--text-xs)] font-medium text-muted">
              Display and body (Host Grotesk 400 and 500, self-hosted woff2)
            </p>
            <p className="mt-2 text-[var(--text-xl)] font-medium tracking-[-0.03em] text-ink">
              Suspicion is a lead, not a verdict.
            </p>
            <p className="mt-1.5 text-[var(--text-sm)] text-ink-2">
              Body copy, table headers, labels, and buttons remain in Host Grotesk sentence case without tracked capitals or eyebrows.
            </p>
          </div>
          <div className="p-4">
            <p className="text-[var(--text-xs)] font-medium text-muted">
              Measured artifacts (--font-mono / Atkinson Hyperlegible Mono, tabular-nums slashed-zero)
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-3">
              <span className="measured text-[var(--text-lg)] text-ink">
                GJ-2025-0000123
              </span>
              <span className="measured text-[var(--text-lg)] text-cool">
                p-00159
              </span>
              <span className="measured text-[var(--text-lg)] text-ink">
                $200,310.12
              </span>
              <span className="measured text-[var(--text-sm)] text-muted">
                sha256:9f86d081884c7d65
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Status and Severity */}
      <section className="space-y-3" aria-labelledby="ds-status-heading">
        <h2 id="ds-status-heading">Status and colour-free severity</h2>
        <div className="console-seam-grid grid-cols-1 md:grid-cols-2">
          <div className="p-4">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              Person statuses (icon, text, and colour rule)
            </p>
            <p className="mt-1 text-[var(--text-xs)] text-muted">
              Red is never used for a merely suspected person.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <StatusBadge status="unproven" />
              <StatusBadge status="ready" />
              <StatusBadge status="accused" />
              <StatusBadge status="cleared" />
            </div>
          </div>
          <div className="p-4">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              Severity (3-segment bar plus word, zero colour)
            </p>
            <p className="mt-1 text-[var(--text-xs)] text-muted">
              Encoded strictly via segment fill count and label.
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-5">
              <SeverityMeter level="low" />
              <SeverityMeter level="medium" />
              <SeverityMeter level="high" />
            </div>
          </div>
        </div>
      </section>

      {/* Controls in all 8 states */}
      <section className="space-y-3" aria-labelledby="ds-controls-heading">
        <h2 id="ds-controls-heading">Interactive controls (eight states)</h2>
        <div className="console-panel p-4">
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="btn btn-primary">
              Primary default
            </button>
            <button type="button" className="btn btn-primary is-hover">
              Hover
            </button>
            <button type="button" className="btn btn-primary is-focus">
              Focus-visible
            </button>
            <button type="button" className="btn btn-primary is-active">
              Active
            </button>
            <button type="button" className="btn btn-primary" disabled>
              Disabled
            </button>
            <button type="button" className="btn" disabled>
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              <span>Loading</span>
            </button>
            <button type="button" className="btn btn-error">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Error</span>
            </button>
            <button type="button" className="btn btn-success">
              <Check className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Success</span>
            </button>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-rule pt-4">
            <button type="button" className="btn">
              Secondary outline
            </button>
            <button type="button" className="btn btn-destructive whitespace-nowrap">
              Withdraw accusation
            </button>
            <CitationChip value="GJ-2025-0000001" kind="entry" />
            <CitationChip value="doc-fixture-001" kind="document" />
            <CitationChip value="p-00262" kind="person" />
            <FixtureTag />
          </div>
        </div>
      </section>

      {/* Evidence Chain & Evidence Viewer grammar */}
      <section className="space-y-3" aria-labelledby="ds-evidence-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="ds-evidence-heading">Evidence chain nodes and evidence viewer grammar</h2>
          <FixtureTag />
        </div>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* Evidence chain */}
          <div className="console-panel p-4">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              Evidence chain spine (person to signal to ledger entry to document)
            </p>
            <div className="audit-spine mt-4 space-y-3">
              <div className="rounded-[var(--radius-pill)] border border-rule border-l-2 border-l-accent bg-paper-3 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-2 text-[var(--text-sm)] font-medium text-ink">
                    <User className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
                    <span>Sample Lead A (Fixture)</span>
                  </span>
                  <StatusBadge status="ready" />
                </div>
                <p className="measured mt-1 text-[var(--text-xs)] text-muted">
                  p-00001, Procurement Manager
                </p>
              </div>

              <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[var(--text-sm)] font-medium text-ink">
                    Signal: Payee account mismatch
                  </span>
                  <span className="measured text-[var(--text-xs)] text-ink-2">
                    LR 50x
                  </span>
                </div>
                <p className="mt-1 text-[var(--text-xs)] text-ink-2">
                  Fixture specimen showing signal explanation linked to cited entry.
                </p>
              </div>

              <div className="rounded-[var(--radius-pill)] border border-rule bg-paper-3 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-2 measured text-[var(--text-xs)] text-cool">
                    <Hash className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>GJ-2025-0000001</span>
                  </span>
                  <span className="measured text-[var(--text-xs)] text-ink">
                    2025-01-01
                  </span>
                </div>
              </div>

              <div className="rounded-[var(--radius-pill)] border border-bad bg-bad-soft p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-2 measured text-[var(--text-xs)] text-bad">
                    <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>doc-fixture-001 (PDF)</span>
                  </span>
                  <span className="text-[var(--text-xs)] font-medium text-bad">
                    Contradiction
                  </span>
                </div>
                <p className="measured mt-1 text-[var(--text-xs)] text-muted">
                  sha256:4e07408562bedb8b
                </p>
              </div>
            </div>
          </div>

          {/* Evidence viewer highlight grammar */}
          <div className="console-panel p-4">
            <p className="text-[var(--text-sm)] font-medium text-ink">
              Evidence viewer bidirectional field linking
            </p>
            <p className="mt-1 text-[var(--text-xs)] text-muted">
              Select a fact to highlight its linked ledger field using existing tokens only.
            </p>
            <div className="mt-4 space-y-2.5">
              <div
                className={`rounded-[var(--radius-pill)] border p-3 transition-colors duration-[var(--dur-micro)] ${
                  activeField === "payee"
                    ? "border-accent bg-accent-soft"
                    : "border-bad bg-bad-soft"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-[var(--text-xs)] font-medium text-bad">
                    <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Proven contradiction: Payee IBAN</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => setActiveField("payee")}
                    className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
                  >
                    {activeField === "payee" ? "Linked" : "Link field"}
                  </button>
                </div>
                <p className="measured mt-1.5 break-all text-[var(--text-xs)] text-ink">
                  Document: DE89 3704 0044 0532 0130 00
                </p>
                <p className="measured mt-0.5 break-all text-[var(--text-xs)] text-muted">
                  Ledger vendor master: DE44 5001 0517 5407 3249 31
                </p>
              </div>

              <div
                className={`rounded-[var(--radius-pill)] border p-3 transition-colors duration-[var(--dur-micro)] ${
                  activeField === "amount"
                    ? "border-accent bg-accent-soft"
                    : "border-cool bg-cool-soft"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-[var(--text-xs)] font-medium text-cool">
                    <Check className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Verified match: Invoice amount</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => setActiveField("amount")}
                    className="btn min-h-[2rem] px-2.5 text-[var(--text-xs)] whitespace-nowrap"
                  >
                    {activeField === "amount" ? "Linked" : "Link field"}
                  </button>
                </div>
                <p className="measured mt-1.5 text-[var(--text-xs)] text-ink">
                  Document and ledger: $4,214.16
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Four data states */}
      <section className="space-y-3" aria-labelledby="ds-states-heading">
        <h2 id="ds-states-heading">Four required data region states</h2>
        <div className="console-seam-grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
          <div className="p-4">
            <p className="text-[var(--text-xs)] font-medium text-muted">Loading</p>
            <div className="mt-3 space-y-2">
              <div className="skeleton-block h-4 w-3/4" />
              <div className="skeleton-block h-4 w-1/2" />
            </div>
          </div>
          <div className="p-4">
            <p className="text-[var(--text-xs)] font-medium text-muted">Empty</p>
            <p className="mt-2 text-[var(--text-xs)] text-ink-2">
              No engine findings connected yet.
            </p>
            <button type="button" className="btn mt-2 min-h-[1.875rem] text-[var(--text-xs)]">
              <Database className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Load fixture</span>
            </button>
          </div>
          <div className="p-4">
            <p className="text-[var(--text-xs)] font-medium text-bad">Error</p>
            <p className="mt-2 text-[var(--text-xs)] text-ink-2">
              Engine unreachable on port 8000.
            </p>
            <button type="button" className="btn mt-2 min-h-[1.875rem] text-[var(--text-xs)]">
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Retry</span>
            </button>
          </div>
          <div className="p-4">
            <p className="text-[var(--text-xs)] font-medium text-ok">Full</p>
            <p className="measured mt-2 text-[var(--text-lg)] text-ink">45,165</p>
            <p className="mt-0.5 text-[var(--text-xs)] text-muted">
              Real practice entries loaded
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
