# Directions and options, ranked

What we could build beyond the baseline, with a verdict for each. "Baseline" = detectors + planner + gate + board + evidence viewer (never cut).

## Tier 1: do these, they score directly

| Option | Why it scores | Cost | Verdict |
|---|---|---|---|
| **Hypothesis-driven request planner with visible expected gain** (`31_request_policy.md`) | Efficiency criterion, and it is the story | 4 h | core |
| **Exoneration check before every accusation** (`32_...md` §3) | "Accusing innocent people costs points"; Cortea said outliers are planted; judges will ask "how do you avoid false accusations" | 2 h | core |
| **Document map learned on practice** (which document kinds each entry Source returns) | Lets the planner know what an entry can prove before spending a Final unit | 1 h + ~20 practice units | core |
| **People-around-them panel** | Required by the practice brief; it is the trap in Cortea's worked example | 1.5 h | core |
| **Entity links from requested documents** (registry extract, supplier master, disclosures, correspondence) | Free data has no banks, addresses or owners; this is where identity proof lives | 2 h | core |
| **Free-data detectors that point at suppliers and people worth one request** (fast payment vs terms, authority breaches, splits under the matrix limit, duplicates, role conflicts from access rights) | Cheap leads, no units | 2 h | core |
| **Cache + Idempotency-Key on every request** | Repeats are charged; this is pure efficiency score | 0.5 h | core |
| **People-found-vs-units curve vs three baselines** | One chart that proves efficiency in the demo and README | 1 h | core |

## Tier 2: strong, do after Tier 1 works end to end

| Option | Why | Cost | Verdict |
|---|---|---|---|
| **Gemini Decision 1 for calibrated document checks on PDFs and scans** (tampering, signature, generic template) | Near-free, fast, confidence numbers as evidence weights; many documents are HTML or CSV and need no model | 1 h | yes |
| **Audit memo per accusation in partner-sign-off format** | Speaks Cortea's customers' language; "would we use it on Monday" | 1.5 h (template from the auditor) | yes |
| **Counter-request: spend one request to test the innocent explanation when it would flip the decision** | Original; directly trades one request for avoiding a wrong accusation | 1 h on top of planner | yes if planner is solid |
| **Vonage 2FA sign-off** | Fourth partner tech, side prize, fits audit practice | 1 h | yes |
| **Replay mode from fixtures** | Backup demo, offline eval, video without API risk | 0.5 h | yes, build it into the client from the start |

## Tier 3: nice, only with time left Saturday night

| Option | Why | Cost | Verdict |
|---|---|---|---|
| Timeline replay of a scheme (money leaving month by month) | Visual wow | 2 h | maybe |
| Synthetic fraud injector used live on stage ("audience plants a fraud") | Wow, but the scored data is fixed and the injector cannot create documents | 2 h + rehearsal | keep injector as eval tool; stage moment only if everything else is done |
| Skip-reason learning in the planner | Shows adaptivity | 1 h | maybe |
| Money-flow Sankey per vendor | Pretty | 1 h | no unless Dominik is idle |

## Tier 4: no

- Gradium voice interface. No auditor talks to a ledger.
- Tavily web lookups on fictional vendors. Proves nothing. Only as a fallback partner tech.
- Fine-tuning anything. No time, no data.
- LangGraph or any multi-agent framework in the hot path. Plain functions and SQL. An "agent" that writes the dossier is a single call.
- Generic chat-with-your-data. Judges have seen it; it does not score any criterion.

## Research directions worth 20 minutes each (assign to Luca or Dev)

1. **Cortea's worked example on https://audit-clue.exe.xyz/docs**: open all eight documents and note their format and fields. That tells the parser what to expect. This is the single best use of 20 minutes.
2. **ISA 240 journal-entry testing criteria** (the standard auditors use): confirms the D1 detector list and gives vocabulary for the memo.
3. **ACFE Report to the Nations 2024** median loss and frequency by scheme: one slide line ("billing schemes are the most common asset misappropriation"), and priors for the hypothesis table.
4. **Monetary unit sampling**: the classic way auditors pick samples; mention it as what we improve on.
5. **Benford's law pitfalls**: minimum sample size, when it does not apply (fixed-price items). Keeps us from a false positive on stage.
