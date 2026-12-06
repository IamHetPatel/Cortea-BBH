# ENGINE.md: using the engine from another backend, without overfitting

For anyone, human or coding agent, who brings `engine/` into another app (for example the FastAPI `backend/` on the `dominik` branch). Read this, then `docs/33_engine_confidence.md` for the reasoning behind each rule.

## What to take

| Take | Why |
|---|---|
| `engine/` | The whole engine. Python 3.11+, standard library only (no pip installs). |
| `tests/` | 427 unit tests, including the guard that fails when a practice name enters `engine/`. |
| `eval/` | The overfitting and false-accusation checks (`python3 eval/run_all.py`). |
| `ENGINE.md`, `SECURITY.md`, `docs/33_engine_confidence.md`, `docs/34_kg_contract.md`, `docs/45_engine_api.md` | How it decides, the knowledge-graph contract, the JSON API. |
| `pyproject.toml` | Declares "no dependencies", plus the optional Aikido Zen extra. |

`web/` is optional; nothing in `engine/` imports it.

## How the engine decides (the contract)

1. **Leads.** Free-data detectors (`detect_free`, `detect_more`) read the ledger and the free company records. They write evidence rows on **hypotheses** = person × act × counterparty. When no person is known yet (a counterparty or an employee record), the hypothesis is a **placeholder** (`party:<name>`, `party:employee record <id>`). A placeholder is never accusable; the planner spends one unit on it to find out who acted.
2. **Evidence.** Every row cites a ledger entry and/or a document id, field label and value. The table is append-only.
3. **Two numbers, replayed from the rows:**
   - **Priority score** (decibans): orders the queue, nothing else.
   - **Five proof slots:**
     - S1 the person acted;
     - S2 benefit or control (shared account, address, owner);
     - S3 a document contradiction;
     - S4 innocent explanations tested;
     - S5 citable.

   **Vetoes** (declared interest, reversed duplicate, covering delegation, flag not shown, documented bank change) block a hypothesis; they do not subtract.
4. **Accusable** = all five slots filled, no veto, a real staff member. This is the only status that may be sent to Cortea. A high score alone never is.
5. **Planner.** It asks for the cheapest entry whose documents fill the first empty slot. It refuses entries already held, more than 4 units per hypothesis and 6 per person, and placeholders beyond the discovery window (one per expected culprit, minimum 5). It stops for accusable or vetoed cases.
6. **Models.** No model in detection, scoring, planning or the gate. Gemini only transcribes PDFs and images (checked against a second reading) and can optionally polish the accusation text (rejected if it adds any number, id or name).

## Running it

```
python3 -m engine.load <ds>            # data/<ds>/ledger.csv + data/<ds>/records/  -> data/<ds>/engine.sqlite
python3 -m engine.docparse <ds>        # data/<ds>/pbc/docs/* (HTML, CSV) -> doc_field
python3 -m engine.llm <ds> --extract   # PDFs and images via Gemini (GEMINI_API_KEY), cached in data/<ds>/llm_cache
python3 -m engine.detect_free <ds>     # free-data leads
python3 -m engine.detect_docs <ds>     # document rules, slots, vetoes
python3 -m engine.evidence <ds>        # ranked table; --explain <hypothesis id>
python3 -m engine.planner <ds> --top 15
python3 -m engine.api <ds> --port 8800 [--live]   # JSON API (docs/45); python3 -m engine.secure ... adds Aikido Zen
```

- **Dataset name:** `<ds>` is the folder under `data/`. Name the Final folder exactly `final`, because the prior uses 20 expected culprits only for that name (`evidence.CONFIG["culprits_by_dataset"]`).
- **After a rule change:** run `python3 -m engine.evidence <ds> --reset`, then `detect_free` and `detect_docs` again.

**Document layout.** `engine.cortea_client.pbc(dataset, entry)` writes:
- the response to `data/<ds>/pbc/<entry>.json`;
- each file to `data/<ds>/pbc/docs/<document_id>__<filename>`.

If another client fetches documents, write the same two things. Then run `docparse`, `llm --extract` and `detect_docs`, or call `planner._refresh(con, dataset)`, which runs the parse and the detectors.

## Two ways to plug it into a FastAPI backend

**A. Sidecar (least code):** run `python3 -m engine.api final --port 8800` and call or proxy its JSON:
- `/api/hypotheses?status=accusable`
- `/api/hypotheses/{id}`: slots, evidence rows, citations
- `/api/plan`
- `/api/kg?hypothesis={id}`
- `POST /api/hypotheses/{id}/reasoning`

Everything is in `docs/45_engine_api.md`. Hypothesis ids change after `--reset`; look them up, don't store them.

**B. Library (one process):**

```python
from engine import db, evidence, planner, llm, kg

con = db.connect("final")                       # data/final/engine.sqlite
for r in evidence.rank(con):                    # list of evidence.Replay, best first
    r.hypothesis_id, r.person_id, r.act, r.party, r.score_db, r.status      # status: accusable | open | vetoed
    {s: r.slots[s].filled for s in evidence.SLOTS}                           # S1..S5
    r.breakdown                                                              # evidence rows behind the score
rows = planner.plan(con, 10)                    # PlanRow: entry_number, hypothesis_id, slot, reason, score
text = llm.write_reasoning(con, hypothesis_id)  # raises unless accusable; require_accusable=False gives a draft
g = kg.graph(con); kg.collisions(g, limit=10)   # knowledge graph in memory, with provenance (docs/34);
                                                # kg.build(con) also writes the kg_node / kg_edge tables
```

**Rules for the UI on top:**
- File an accusation only when `status == "accusable"`.
- Show the five slots and their cited fields.
- Say "Confirmed" only when Cortea returned `correct: true`.
- Never let an autopilot spend units or accuse without a person pressing the button. On the Final, units are scored on a public leaderboard and accusations get no feedback.

## Not overfitting: the rules

Practice has 6 known culprits; the Final has 20 unknown ones in about 10 times the data, with a different scheme mix. Every rule must hold for data we have not seen.

1. **Write rules as mechanisms, never cases.**
   - Good: "an account whose first payment was an employee's own payroll is theirs".
   - Bad: a practice person, supplier, account or amount.
   - `tests/test_no_practice_strings.py` fails when a practice name or id appears in `engine/`.
2. **Derive every limit from the data:** the authority matrix, policy amounts, each counterparty's own rates, the share of staff in a role. Practice dollar figures never go in code.
3. **Match labels by meaning.** Document wording may change. Rules read canonical labels (`detect_docs.CONFIG["label_aliases"]`, `["label_concepts"]`). A new wording is fixed by adding an alias, not by matching a practice label exactly.
4. **Every rule that can fill S2 or S3 gets an innocent twin.** Add a test it must leave clear, plus a case in `eval/planted_innocents.py`. Examples: a household sharing an account, a supplier's own bank change, allowance lines, a rep far above target.
5. **Weights order the queue; they never decide.** Do not tune slots or vetoes to make a practice answer come out.
6. **For schemes practice lacks,** plant one into a copy of practice and check the detector finds it and ignores its decoy (`tests/test_detect_more.py`).
7. **Run `python3 eval/run_all.py` before every commit** that touches detection, slots, vetoes or the planner. It must end with `ALL CHECKS PASSED`:
   - the unit tests;
   - planted innocents: 0 accusable;
   - practice: exactly the 6 culprits;
   - labels reworded with synonyms: verdicts unchanged.

## What has been validated, and what has not

| Validated | How |
|---|---|
| The 6 practice culprits accusable, Hartson, Dunman and Mercombe not | `eval/check_practice.py` |
| Verdicts independent of label wording | `eval/check_labels.py`: two synonym sets of 20 labels |
| No planted innocent accusable | `eval/planted_innocents.py`: 11 groups of cases |
| 8 Final-only scheme detectors (splits, price drift, capitalised costs, write-offs, round trips, cut-off, reciprocal approvals, delegation scope) | planted into a practice copy: all found, 5 decoys ignored; practice itself gives 0 leads |

| Not validated / known limits | Note |
|---|---|
| Documents that name people without an id | The "who acted" step needs `Name (p-xxxxx)`. Check `docparse`'s "with person id" count first thing. |
| Memo wording in a new ledger | The loader prints "memo shapes that matched no pattern"; read it before spending units. |
| Two-piece threshold splits, unit-price drift, cut-off other than year end | Chance pairs already occur in practice; no unit prices; no service dates in free data. |
| A culprit with only one weak free signal | Practice found Keston through one "paid faster than usual" signal and a 1-unit discovery request. On the Final, the discovery window grows with the culprit count; nothing can rank such a case high from free data alone. |

The Sunday runbook (checks before the first request, unit discipline) is in `docs/11_handoff.md`.
