# UI spec: the investigation tool

Judged as "a working tool an auditor could use to investigate and check sources, shown clearly in the live demo". Every screen must answer: what do we know, why, and what would it cost to know more.

## Screens

### 1. Board (home)
- xyflow canvas. Nodes: people (cards with score ring, status chip: clear / suspicious / proven / accused), vendors, bank accounts. Edges: money flow (width = amount), identity links (red dashed), approval links (grey).
- Filter chips: scheme, status, min amount, department.
- Click a person → dossier drawer slides in from the right. Click an edge → the transactions behind it.
- Top bar: metered units (from `GET /usage`, big number), accusations standing, dataset switch (practice | final).

### 2. Dossier drawer
- Header: name, employee number, role, score, status.
- Hypotheses list, each with posterior bar and "what would settle it" line.
- Evidence chain: numbered rows, each with a citation chip (txn id or doc id). Clicking a chip opens the evidence viewer.
- **"People around them"** section: everyone else on the cited entries (preparer, approver, requester, receiver) with one line each on why they are not to blame and the record that shows it. Required by the practice brief.
- "Considered and rejected" section (alternative explanations).
- Buttons: "Request next document" (opens queue filtered to this person), "Draft accusation" (disabled until the gate passes; tooltip says what is missing).

### 3. Request queue
- Table of planner candidates: txn, amount, counterparty, person, hypothesis, expected gain, value at stake, reason sentence ("If the payee account is P's, A1 is proven; if it is the vendor's, A1 drops to 0.2").
- Approve / skip buttons. Approve shows a confirm with the running total ("This will be request #14").
- After return: inline status, link to the evidence viewer.

### 4. Evidence viewer
- Left: the document, rendered by type (HTML in a sandboxed iframe, CSV as a table, PDF, image). Right: extracted fields with confidence, and the ledger entry. Mismatches highlighted red. Decision-1 checks as a small list with confidence bars.
- Raw model output behind a toggle (judges love seeing this is not magic).

### 5. Accusation sign-off
- Draft memo preview (markdown). Checklist of gate conditions with ticks. "Send" opens Vonage code entry: "A verification code was sent to the engagement partner." Enter code → sent → response shown.

### 6. Scoreboard
- Proven value vs requests curve, our run vs baselines (from `50_eval_plan.md`).
- Practice case: found / missed / wrongly accused.
- Hypothesis funnel: open → confirmed → accused, refuted, exonerated.

## Interaction rules
- Nothing happens to the Cortea API without a click and a confirm.
- Every number shown links to its source.
- Empty states explain what to do next.
- Keyboard: `/` search person or vendor, `r` open queue, `esc` close drawer.

## Look
- Dark, calm, "case file" feel. Monospace for ids and amounts. Red only for proven contradictions. No gamified confetti.
- Two fonts max. Tailwind. No component library beyond headless primitives.

## Demo path (what Dominik drives)
On the Final case, with judges watching real requests [Open: whether the Final accepts requests after 14:00; fallback is replaying a request made before 13:15]. Board → click the highest-score person → dossier shows two hypotheses → open queue → approve one request → document returns → evidence viewer shows the contradiction → posterior jumps → gate turns green → sign-off with code → accusation sent → scoreboard updates. Under 90 seconds.
