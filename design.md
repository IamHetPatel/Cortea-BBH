# Design: Cortea — Audit Clue

The locked design system for the Audit Clue forensic investigation workspace. Every Hallmark run and every screen in `web/` reads this file first and shares it. Change it on purpose; this file is the rule.

## System

- **Genre**: `modern-minimal`
- **Scope**: `app` (multi-screen investigation workspace, `--scope app`)
- **Theme**: **Console** (`console`, dealt `2/3`, seed `cortea-audit-clue-forensic-f7ff·29b7448d·2026-11-28·r0`)
- **Colourways**: `paper` (default light on first load) + `graphite` (dark mode, parity re-derivation via `[data-mode="dark"]` and `prefers-color-scheme`)
- **Axes**: `dark/grotesk-sans/chromatic-amber` · **Posture**: `restrained`
- **Signature**: The **Evidence Chain** — an unbroken, clickable hairline spine linking conclusion → signal → ledger entry (`GJ-2025-#######`) → source document (`doc_id`, SHA-256), with neighbouring cleared colleagues explained beside it.

## Decisions Taken

1. **Why Console (2/3) over Dusk (1/3) and Dose (3/3)**:
   - Hallmark dealt **Dusk** (reconciliation/ledger), **Console** (audit trail/records), and **Dose** (morning paper/care register).
   - Dusk relies on sunset photography, smoked glass (`backdrop-filter: blur(22px)`), pill buttons, and forbids both monospace IDs and contradiction red — well suited to a marketing page, poor fit for a dense 1M-line forensic ledger and split document viewer.
   - **Console** is purpose-built for audit trails, versioned records, and side-by-side diffs: 1px hairline panels cut from a calm graphite ground, zero drop shadows or glass, a built-in `paper` light colourway, **Host Grotesk + Atkinson Hyperlegible Mono** (slashed zeros and tailed ones for entry IDs, person IDs, hashes, and currency), and semantic colour roles that map 1-to-1 to Audit Clue.
2. **Semantic colour mapping (strict, never swapped)**:
   - **Amber (`--color-accent`)** = **Person / Human action** (suspect focus, primary action, human sign-off, active step).
   - **Cool blue (`--color-cool`)** = **System record / Instrument** (ledger entry, PBC document, cached trace, API telemetry).
   - **Green (`--color-ok`)** = **Cleared / Verified** (innocent colleague, gate condition met, practice correct).
   - **Red (`--color-bad`)** = **Proven contradiction / Destructive action only** (document-vs-ledger mismatch, Final accusation withdrawal, error). Never decorative.
   - Colour is never the sole indicator; every status pairs colour with an explicit icon and plain text label.
3. **App-scope chrome**:
   - Compact top bar (mode switch `Fixture · Practice-live · Final-live`, metered units counter, standing accusations count, rate-limit chip `60/min · 4 in flight`, light/dark toggle) + collapsible navigation rail (6 destinations, collapses to a drawer below `60rem`).
   - Live modes (`Practice-live`, `Final-live`) render a persistent high-contrast mode strip at the top of the shell; `Final-live` requires typed confirmation before activation.
   - Placeholder/recorded data is always visibly tagged `Sample fixture` — never presented as live findings.

## Tokens

`web/src/styles/tokens.css` is the CSS source of truth (generated from Hallmark `theme.mjs scaffold console --scope app`). No literal hex/rgb/oklch colours or `font-family` declarations are allowed outside the token block.

```css
/* Default: Console graphite (dark) */
:root {
  color-scheme: dark light;

  /* Surfaces (three lightness steps, zero drop shadows) */
  --color-paper: oklch(17% 0.008 250);
  --color-paper-2: oklch(21% 0.009 250);
  --color-paper-3: oklch(13.5% 0.007 250);

  /* Ink & hairline rules */
  --color-ink: oklch(95% 0.005 250);
  --color-ink-2: oklch(83% 0.008 250);
  --color-muted: oklch(71% 0.01 250);
  --color-rule: oklch(31% 0.01 250);
  --color-rule-2: oklch(42% 0.012 250);

  /* Semantic signals: amber = person/action, cool = record/doc, ok = cleared/pass, bad = contradiction */
  --color-accent: oklch(82% 0.15 80);
  --color-accent-ink: oklch(18% 0.04 75);
  --color-accent-soft: oklch(24% 0.05 80);
  --color-focus: oklch(82% 0.15 80);

  --color-cool: oklch(77% 0.12 245);
  --color-cool-soft: oklch(29% 0.05 245);

  --color-ok: oklch(76% 0.15 150);
  --color-ok-soft: oklch(24.5% 0.03 150);
  --color-bad: oklch(70% 0.17 25);
  --color-bad-soft: oklch(24.5% 0.035 25);

  --color-error: var(--color-bad);
  --color-success: var(--color-ok);

  /* Typography */
  --font-display: "Host Grotesk", ui-sans-serif, system-ui, sans-serif;
  --font-body: var(--font-display);
  --font-outlier: "Atkinson Hyperlegible Mono", ui-monospace, monospace;
  --font-mono: var(--font-outlier);
  --tracking-display: -0.03em;
  --display-weight: 500;

  /* Fixed app type scale (1.2 minor third) */
  --text-xs: 0.75rem;      /* 12px — secondary metadata, mono chips */
  --text-sm: 0.875rem;     /* 14px — table cells, labels, controls */
  --text-md: 1rem;         /* 16px — body copy, reasoning memos */
  --text-lg: 1.2rem;       /* 19.2px — panel/section titles */
  --text-xl: 1.44rem;      /* 23px — page headings */
  --text-2xl: 1.728rem;    /* 27.6px — primary statement figures */
  --text-3xl: 2.074rem;    /* 33.2px — presentation mode / scoreboard lead */

  /* Spacing scale (4px grid) */
  --space-3xs: 2px;
  --space-2xs: 4px;
  --space-xs: 8px;
  --space-sm: 12px;
  --space-md: 16px;
  --space-lg: 24px;
  --space-xl: 40px;
  --space-2xl: 64px;

  /* Geometry & elevation */
  --radius-card: 10px;
  --radius-pill: 6px;
  --radius-chip: 4px;
  --rule-hair: 1px;
  --shadow-card: none;
  --container: 1440px;
  --gutter: 24px;

  /* Motion */
  --ease-out: cubic-bezier(0.16, 1, 0.3, 1);
  --ease-in-out: cubic-bezier(0.65, 0, 0.35, 1);
  --dur-micro: 120ms;
  --dur-short: 220ms;
}

/* Light mode: Console paper colourway (parity re-derivation, never filter:invert) */
[data-mode="light"] {
  --color-paper: oklch(98% 0.006 85);
  --color-paper-2: oklch(95.5% 0.007 85);
  --color-paper-3: oklch(92.5% 0.008 85);

  --color-ink: oklch(19% 0.010 60);
  --color-ink-2: oklch(32% 0.010 60);
  --color-muted: oklch(46% 0.010 60);
  --color-rule: oklch(86% 0.009 85);
  --color-rule-2: oklch(72% 0.011 85);

  --color-accent: oklch(45% 0.14 70);
  --color-accent-ink: oklch(98.5% 0.005 85);
  --color-accent-soft: oklch(94.5% 0.03 75);
  --color-focus: oklch(45% 0.14 70);

  --color-cool: oklch(45% 0.14 250);
  --color-cool-soft: oklch(94% 0.025 250);

  --color-ok: oklch(44% 0.13 150);
  --color-ok-soft: oklch(94% 0.025 150);
  --color-bad: oklch(48% 0.17 25);
  --color-bad-soft: oklch(94% 0.03 25);
}
```

## Typography Rules

- **Two families only**: `Host Grotesk` (weights 400, 500) for all headings, prose, labels, table headers, tabs, and buttons; `Atkinson Hyperlegible Mono` (weights 400, 500, referenced via `--font-mono` / `--font-outlier`) strictly for measured system artifacts (`GJ-2025-#######`, `p-#####`, `doc_id`, SHA-256 digests, currency amounts, timestamps, rate-limit ratios).
- **Self-hosted only**: Both families are self-hosted as `.woff2` files in `web/public/fonts/` with `@font-face` declarations using `font-display: swap`. Zero runtime Google Fonts or external CDN font requests.
- **Never mono on labels, headings, or buttons.**
- **Never eyebrows above headings** and **never tracked-capital or small-cap micro-labels**: table headers, tags, and nav items are `Host Grotesk 500`, `--text-xs` or `--text-sm`, sentence case, `letter-spacing: 0`.
- **Tabular numerals everywhere**: `.num` sets `font-variant-numeric: tabular-nums slashed-zero` for amounts, counts, and IDs.
- **No single coloured or italic word inside a roman heading.**

## Status and Severity

- **Person statuses** (every status pairs a Lucide icon, plain-text label, and semantic token rule; colour is never the sole indicator):
  - `unproven` — icon: `CircleDashed` · label: `Unproven` · surface `--color-paper-3`, border `--color-rule-2`, text `--color-ink-2` (neutral; suspicion is a lead, never red).
  - `ready` — icon: `FileCheck2` · label: `Ready to accuse` · surface `--color-accent-soft`, border `--color-accent`, text `--color-accent` (amber: human review / sign-off ready).
  - `accused` — icon: `Gavel` · label: `Accused` · surface `--color-cool-soft`, border `--color-cool`, text `--color-cool` (cool blue: formal standing record).
  - `cleared` — icon: `ShieldCheck` · label: `Cleared` · surface `--color-ok-soft`, border `--color-ok`, text `--color-ok` (green: exonerated / explained anomaly).
- **Severity (`low` / `medium` / `high`) — encoded without colour**:
  - Rendered as a **3-segment bar** (`1`, `2`, or `3` filled segments in `--color-ink-2`, unfilled segments in `--color-rule`) paired with the plain word (`Low`, `Medium`, `High`).
  - **Strict red discipline**: `--color-bad` / `--color-bad-soft` is reserved exclusively for **proven contradictions** (document field contradicts ledger field) and **destructive actions** (Withdraw Final accusation, error states). Never use red for severity or for a merely suspected person.

## Evidence Viewer and Evidence Chain Nodes

- **Evidence viewer** (split document + ledger inspection, reusing existing tokens only):
  - Extracted facts highlighted directly on the document (HTML/CSV/PDF overlay or side rail) link bidirectionally to their corresponding ledger field.
  - **Verified match**: `--color-cool-soft` highlight fill with `1px solid var(--color-cool)` underline/border and `Check` icon.
  - **Proven contradiction**: `--color-bad-soft` highlight fill with `1px solid var(--color-bad)` border and `AlertTriangle` icon; both the document excerpt and the conflicting ledger cell highlight together.
  - **Active / hovered link**: `--color-accent-soft` fill with `1px solid var(--color-accent)` outline so the auditor can trace which document line backs which ledger column on hover or keyboard focus.
  - **Raw extraction / model output** sits inside a collapsible `--color-paper-3` well in `--font-mono`.
- **Evidence chain nodes** (`person → signal → ledger entry → document`):
  - Laid out along a continuous `1px` `--color-rule-2` vertical spine (or horizontal stepped chain on wide panes) with zero drop shadows.
  - **Person node**: `--color-paper-2` panel with `2px` left edge in `--color-accent` (amber = person), person name in `Host Grotesk 500`, `p-#####` ID in `--font-mono`, status badge.
  - **Signal node**: `--color-paper-2` panel with `1px solid var(--color-rule)`, signal label + plain-text explanation + weight/posterior in `--font-mono`.
  - **Ledger entry node**: clickable citation row on `--color-paper-3`, `1px solid var(--color-rule)`, `GJ-2025-#######` + posting date + debit/credit amount in `--font-mono` (`--color-cool` accent).
  - **Document node**: clickable citation row on `--color-paper-3`, `1px solid var(--color-rule)`, `doc_id` + kind (`PDF`/`HTML`/`CSV`/`IMG`) + truncated `SHA-256` in `--font-mono`, tagged with match (`--color-cool`) or contradiction (`--color-bad`) badge.

## Presentation Mode

- Triggered via `[data-presentation="true"]` on `<html>` (accessible from the top bar toggle or keyboard shortcut).
- Scales root `font-size` from `100%` (`16px`) to `125%` (`20px`). All typography, padding, gaps, and control hit targets use `rem` units so spacing and touch/click targets scale proportionally without clipping or overlap.
- Verified at **`1920×1080`** in both `graphite` (dark) and `paper` (light) colourways; **`paper` is the tested stage default** for projector / bright-room demos.

## Surfaces & Layout

- **Hairline panels**: Adjacent panels are cut from one surface separated by `1px solid var(--color-rule)` seams (`border-radius: 10px` on outer frames, `6px` on controls, `4px` on status/citation chips). Selected rows and active evidence-chain spines step up to `--color-rule-2`.
- **Three surface steps**: `--color-paper` (app canvas), `--color-paper-2` (panels, drawers, table headers), `--color-paper-3` (inputs, recessed ledger wells, raw document/JSON output, code).
- **Zero shadows, zero glassmorphism, zero gradients, zero card-inside-card nesting.**
- **Container & responsive**: Max width `1440px`, centred (`overflow-x: clip` on `html` and `body`, never `100vw`).
  - Desktop (`≥1024px`): split panes and dense data tables.
  - Tablet (`768px–1023px`): collapsible nav drawer, stacked secondary panes.
  - Phone (`<768px`): dense tables (People, Request Queue, Ledger) degrade to structured stacked rows/cards or explicitly labelled horizontal-scroll containers with sticky primary ID column; zero horizontal page overflow.

## Component Rules

- **Controls**: Height `36px` (compact `32px` inside dense toolbars with `44px` hit target on touch).
  - **Primary**: `--color-accent` fill, `--color-accent-ink` text, `6px` radius, `Host Grotesk 500`. Reserved for the single primary action per view (e.g., Request Batch, Sign Off Accusation).
  - **Secondary**: `1px solid var(--color-rule-2)` outline on `--color-paper-2`, `--color-ink` text, `6px` radius.
  - **Destructive**: `--color-bad-soft` fill with `1px solid var(--color-bad)` and `--color-bad` text (used for Withdraw Accusation).
- **Eight states on every interactive control**: default, hover, `:focus-visible` (instant `2px solid var(--color-focus)`, `2px` offset), active, disabled, loading, error, success.
- **Four data states on every data region**: loading (shaped skeleton), empty (plain explanation + single next action), error (what failed + retry/recovery), full.
- **Citation chip**: Inline clickable button (`--color-cool-soft`, `1px solid var(--color-rule)`, `4px` radius, `Atkinson Hyperlegible Mono` `--text-xs`) displaying `GJ-2025-#######` or `doc_id`. Every finding, metric, or claim carries at least one clickable citation chip.
- **Cost-preview & Accusation sign-off**:
  - PBC request actions always show an inline cost breakdown (`Spends N units · M already cached, free`), disable cached IDs, and enforce the team cap of max 3 IDs per batch.
  - Accusation sign-off uses an explicit checklist (person identified, ≥1 entry, ≥1 held document, reasoning 50–4000 chars, innocent explanations considered) and displays mode-accurate confirmation text (`Fixture mode — nothing sent` vs `Final-live — stands until withdrawn`).
- **No dead controls**: Every button and link invokes a real handler or typed adapter method.

## Motion

- **Character**: `calm-purposeful` — motion explains cause and effect (one hero moment per view, never decorative filler).
- **Durations**: `--dur-micro` (`120ms`), `--dur-short` (`220ms`), `--dur-medium` (`360ms`), `--dur-hero` (`900ms`, line draw `1000ms`), with CSS `linear()` spring easing in `web/src/styles/motion.css`.
- **Permitted properties (waived on the record)**: `transform`, `opacity`, `clip-path`, `stroke-dashoffset`, registered `@property` integer counters, and `grid-template-rows: 0fr → 1fr` disclosure expands. Never `transition: all`; never animate `width`, `height`, `top`, or `left`.
- **View Transitions & Scroll Timelines**: Feature-detected `document.startViewTransition` (row-to-sidebar morph and circular `clip-path` theme toggle) and `animation-timeline: scroll()` with graceful instant/fade fallbacks.
- **Reduced motion**: `@media (prefers-reduced-motion: reduce)` replaces all draws, springs, and staggers with instant or 1-frame fades.

## Hallmark Gates & Waivers

- Every screen is verified with `sloplint.mjs <target> --scope app --genre modern-minimal --render` at phone (`390px`), tablet (`768px`), desktop (`1440px`), and stage (`1920×1080`) in both light (`paper`, default on first load) and dark (`graphite`) modes.
- **Floor gates**: 0 failures permitted (non-waivable).
- **Scoped waivers (on the record)**:
  - **Editorial serif display (`--font-serif: "Newsreader"`)**: self-hosted OFL `.woff2` used exclusively for the `"Audit Clue"` wordmark, `"Where the investigation stands"` page headline, and modal titles (`Evidence / ...`, `Accusation: ...`). All UI chrome, body copy, labels, and tables remain `Host Grotesk`; IDs, amounts, timestamps, and units counter use `Atkinson Hyperlegible Mono`.
  - **Faint SVG dot-grid tile**: 4% opacity inline SVG pattern on `.audit-canvas` (zero CSS gradients).
  - **Overlay shadow (`--shadow-overlay`)**: soft elevation shadow exclusively on floating overlays (dialogs, drawers, command palette, popovers, bottom request tray).
  - **Primary ink buttons + red final accusation confirm**: primary actions (`Request documents`, `Cite in dossier`, `Prepare accusation`) use near-black `--color-ink` fill; deep red (`--color-bad-fill`) is reserved solely for the final consequential `"File accusation"` confirm button (press-and-hold in live modes) and proven discrepancies. Never use red for mere suspicion.
  - **Dev-only `/design` route**: `/design` is registered only in `import.meta.env.DEV` and excluded from production navigation.

## Exports

- CSS tokens: `web/src/styles/tokens.css` + `web/src/styles/base.css` (generated from Hallmark Console app-scope scaffold + `paper` light mode block)
- Tailwind CSS v4 `@theme` mapping in `web/src/styles/index.css` referencing `var(--color-*)`, `var(--font-*)`, `var(--radius-*)`, `var(--space-*)`
- Living token & component showcase route: `/design`
