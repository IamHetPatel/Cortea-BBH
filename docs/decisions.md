# Decision log

Decisions someone might later want to undo, with the reason they were made. Newest last.

## Detection and proof

**Two engines with separate jobs (28 Nov).** The ledger scanner (`backend/forensic_engine.py`) may be suspicious and
only ranks what to look at. The proof engine (`engine/`) decides when a case is proven. *Why:* a fast, free ranking
and a strict, slow proof standard pull in opposite directions; one component doing both either misses culprits or
accuses look-alikes.

**Five proof slots and vetoes instead of a score threshold (28 Nov).** A case is accusable only when documents show the
act (S1), the benefit (S2), a contradiction (S3), that innocent explanations were tested (S4), and citations (S5). The
priority score only orders the queue. *Why:* a score can be pushed over a threshold by many weak signals; slots force
each element of a fraud case to be shown separately, which is also how an auditor argues it.

**Rules describe mechanisms, never names (29 Nov).** Renaming every person, supplier and id in practice left all 84
leads in the same order. A unit test fails if a practice name appears in `engine/`. *Why:* the scored company was
unseen and ten times larger, with a different fraud mix.

**Server-side accusation gate (29 Nov).** The server re-checks the proof on the cited entries before any filing, and
a human override needs a written reason. *Why:* the UI and the autopilot are clients; safety cannot depend on them.

**The autopilot never files (29 Nov).** It may request documents and clear look-alikes, then stops for a person.
*Why:* a wrong accusation costs more than a slower right one.

**Benefit check before new leads (29 Nov).** When a case has the act and the contradiction but no proof that the
money reached the person, the next request is that person's own payroll entry: it returns their home address,
payroll account and household, to compare with where the money went. *Why:* on the Final the loader kept taking first
looks at new leads, so 73 units produced cases stuck at four of five slots. This step closed two ghost-payroll
rings, each paying its fake employees at the home address of the administrator who created their records.

**"Unusual" is judged on a fixed baseline (29 Nov).** A document field once judged rare (usually blank, names a person
here) stays rare unless it turns routine. *Why:* the documents we hold are the ones we chose to request, so they
over-represent suspicious entries; twelve ghost payrolls pushed "Changed by" over the rare limit and later ghosts lost
their evidence.

**Theft outranks rule-breaking (29 Nov).** One person preparing every wire to a payee in no supplier list counts as
strong when real payees almost never have a single preparer (measured on the ledger each run), keying a payee's bank
details and preparing its payment is a separation-of-duties breach, and a manual wire that pays a real invoice once
into the supplier's own account is vetoed. *Why:* two self-approved wires to a real supplier had outscored 55 wires to
an unlisted payee whose account the preparer keyed himself.

**Reversals after a bonus are not corrections (29 Nov).** A sale reversed in a later period, after the person's bonus
counted it, no longer clears the case; a goods invoice with no shipment that is later reversed is a contradiction.
*Why:* fake year-end sales credited in January had been cleared as honest corrections.

## Requests and safety

**One entry per request, stable idempotency keys, a per-dataset lock (29 Nov).** *Why:* every request is billed and a
retry must never pay twice.

**Persistent kill switch (29 Nov).** "Block All API Requests" survives restarts and is honoured by both API clients.
*Why:* testing against the scored company must never spend units or file by accident.

**Practice clean slate on restart (29 Nov).** Each server start forgets what was fetched for practice. *Why:* to count,
from zero, how many requests a fresh run needs to find all six practice culprits.

## Interface

**Calm, URL-routed workbench (28 Nov).** Four stages (Leads, Request, Inspect, Dossiers), every state in the URL, power
tools behind one `⋮` menu. *Why:* a judge or auditor has to follow a conclusion back to its source document without
getting lost.

**"Confirmed" means the API said so (28 Nov).** Local checks say "Fraud indicated" or "Evidence ready"; ungraded
filings say "Filed". *Why:* the interface must never claim more certainty than it has.

**File search lives in the command palette and never calls an LLM (29 Nov).** *Why:* search is free and instant, and a
search hit must not look like evidence or send a document to a third party.

## Engineering

**One router per area (6 Dec).** `backend/main.py` had grown to 2,400 lines; it now only assembles the app and each
area (`backend/api/`) owns its routes. *Why:* reviewable modules, and the accusation gate and autopilot can be read
and tested in isolation. The route table was checked to be identical before and after.

**pytest as the single runner; private data never required (6 Dec).** Tests that read the practice company skip with
a reason when it is absent, so a fresh clone and CI run everything else. *Why:* the practice data needs a team token
and cannot ship with the repository.

**The proof engine's verdict wins on screen (6 Dec).** An entry with a complete five-slot case is never shown as
"likely not fraud", and the co-pilot never proposes a case the engine vetoed. *Why:* the older document heuristics
look at one entry's own papers and called a proven ghost-payroll case clean.

**One engine snapshot build at a time (6 Dec).** *Why:* concurrent requests each rebuilt it, and the leads list asked
for it once per lead, so the leads page on the 1.08M-line company never finished loading.

## Outcome

On the scored company (20 culprits, 1.08 million ledger lines) we filed 9 accusations with about 103 document
requests: 9 correct, 0 wrong. The answer key showed what the five-slot rule missed: for financial-statement fraud
(costs moved into fixed assets, overstated stock counts) the act and the contradiction are the proof, and requiring a
personal benefit link held back four correct accusations. Simply dropping the benefit slot for those acts is not the
fix: among the capitalisation cases waiting at four of five slots, it would have added one culprit and five innocent
people. The open
problem is a signal that separates reporting fraud from honest misclassification, for example who changed the counted
quantities or whether a capital request exists for the asset.
