# How Vouch works, in plain words

**What it does:** it reads a company's books, points at the few people who most likely cooked them, asks for as few supporting documents as possible, and accuses someone only when those documents prove it.

**The game it plays (Cortea "Audit Clue"):**

| Goal | What scores | What costs |
|---|---|---|
| Find the people | each real culprit named | naming an innocent person loses points |
| Prove it | every claim points to a ledger entry and a document | — |
| Ask for less | — | every document request costs 1 unit, on a public leaderboard |

---

## The four screens = the four steps

| # | Screen | What you do | What the computer does | Costs units? |
|---|---|---|---|---|
| 1 | **Leads** | Pick the next suspect to look at | Scans every line of the books with 20+ checks and ranks who looks most suspicious | No |
| 2 | **Request** | Approve one document request | Picks the single entry whose documents would settle the most questions | **Yes, 1 per entry** |
| 3 | **Inspect** | Read the documents next to the books | Compares documents with the books field by field and ticks the proof boxes | No |
| 4 | **Dossiers** | File the accusation | Re-checks all five proof boxes, writes the reasoning from the evidence, sends it | No units, but a wrong name loses points |

The **⋮ menu** (top right) holds the expert tools: ledger explorer, company records, statistics, the pipeline inspector, and the **Block All API Requests** switch.

---

## Two engines, two jobs

1. **The scanner** (`backend/forensic_engine.py`): reads the books only. It is fast and free, and it is allowed to be suspicious: its job is to rank who to look at, never to decide guilt.
2. **The proof checker** (`engine/`): reads the books *and* the documents. It decides when a case is proven. It never guesses: a person becomes accusable only when all five boxes below are ticked and nothing excuses them.

A lead from the scanner is a **question**. A ticked proof checker case is an **answer**.

**How the next document request is chosen** (the auto-loader and the "next document" proposal):
1. **Close a case first.** If a case already shows the act (S1) and a contradiction (S3) but not that the money
   reached the person (S2), request that person's own payroll entry. It returns their personnel file (home address,
   payroll account, household), which is compared with the account, address or owner the money went to. A match
   completes the case; no match leaves it open, and that person is not checked again.
2. **Otherwise open a new lead**, one entry per suspect, strongest first.
3. The loop pauses when a request completes a case, so a person reviews it and files.

---

## The five proof boxes

| Box | Question | Example of a tick |
|---|---|---|
| **S1 Acted** | Did this person do the suspicious act themselves? | Their name is in "Approved by" on the wire |
| **S2 Benefited** | Did the money reach them, or did they control where it went? | The paid bank account is their payroll account |
| **S3 Contradiction** | Does a document disagree with the books? | The receipt says 395.63, the claim says 499.20 |
| **S4 Innocence tested** | Did we check the innocent explanations? | No declared conflict of interest, no valid delegation, no later refund |
| **S5 Citable** | Does every claim point to a real document we hold? | Each claim cites a document id |

A **veto** (for example "the approver was never shown the red flag") blocks the case even if the five boxes are ticked. Look-alikes, meaning innocent people who did similar things as part of their job, are stopped here.

---

## What costs what

| Action | Units | Points |
|---|---|---|
| Scanning the books, ranking leads, reading held documents | 0 | 0 |
| Requesting documents for 1 entry | 1 (asking again for the same entry costs again) | 0 |
| Accusing a real culprit | 0 | gain |
| Accusing an innocent person | 0 | **loss** |

Safety switches, from strongest to weakest:
1. **Block All API Requests** (⋮ menu, or `BLOCK_API_REQUESTS=true` in `.env`): nothing leaves the app.
2. **Five proof boxes plus the veto check**: the accusation gate in the proof checker.
3. **Preflight**: a second check before filing, which flags keyer-only clerks and innocent look-alikes.

---

## Investigating a new company, step by step

About 15 minutes in total. Nothing below spends a unit until step 7. The steps use the Final company; practice works the same way.

1. **Check the code is sound** (1 minute): `make eval`. Expect `ALL CHECKS PASSED`.
2. **Download the Final** (free, no token needed):
   ```bash
   mkdir -p data/final/raw
   curl -fsS -o data/final/raw/ledger.csv.gz https://audit-clue.exe.xyz/api/final/downloads/ledger
   curl -fsS -o data/final/raw/records.zip   https://audit-clue.exe.xyz/api/final/downloads/records
   file data/final/raw/*        # expect "gzip compressed" and "Zip archive"
   ```
3. **Unpack for the proof checker**:
   ```bash
   gunzip -c data/final/raw/ledger.csv.gz > data/final/ledger.csv
   unzip -q data/final/raw/records.zip -d data/final/records
   ls data/final/records/index.csv   # must exist
   ```
4. **Start the app**:
   ```bash
   make run      # builds frontend/dist, then serves API and UI on :8000
   ```
   Open http://127.0.0.1:8000 and switch to **Final**. Without Vonage keys in `.env`, a browser on this machine is signed in automatically as "Local Auditor"; anyone reaching the app over the network still has to sign in.
5. **Build everything** (about 70 s for 1 million lines): press Sync, or run `POST /api/datasets/final/sync`. Then check:
   - the ⋮ → Pipeline Inspector shows no detector with an error;
   - the line count matches the ledger (`wc -l data/final/ledger.csv` minus 1);
   - the staff and supplier counts are above 0;
   - the engine summary says `ready`.
6. **See what is new** (0 units, 5 seconds): `.venv/bin/python -m engine.whats_new final`. It lists record types, entry types and (after the first fetches) document kinds and fields that practice never had. Anything listed there is a scheme our rules may not know yet: look at it first, and run it again after the first few requests.
7. **Investigate**: request one entry at a time, starting from the top of the plan. File an accusation only when the server gate accepts it. An override needs a written reason, and a wrong accusation counts against the team until it is withdrawn.

Things that would break, and how they show up:
- the folder must be named `final`;
- a renamed ledger column stops the proof checker's loader with a clear error;
- dates in day-first format, or amounts written like `1,234.56`, show up as empty dates or zero amounts on the Leads screen.

---

## Words you will see

| Word | Meaning |
|---|---|
| **Ledger / books** | Every accounting line the company booked (about 100,000 on practice, about 1,000,000 on the final) |
| **Entry** | One booking, made of several ledger lines; documents are requested per entry |
| **PBC document** | "Provided by client": the invoice, receipt, approval record or bank letter behind an entry |
| **Unit** | The price of one document request |
| **Lead** | A suspicious pattern the scanner found; not an accusation |
| **Hypothesis / case** | "Person X did scheme Y with party Z", which the proof checker tries to prove |
| **Culprit** | Someone who knowingly committed fraud |
| **Look-alike** | An innocent employee whose work looks like fraud at first sight |
| **Confirmed** | Only when the game's API said the accusation was correct |
| **Filed / Standing** | Sent, but not yet graded (the final dataset is graded at the end) |

---

## Where things live in the code

| Folder or file | What it is |
|---|---|
| `frontend/` | The four-screen web app (React) |
| `backend/main.py`, `backend/api/` | The web server: `main.py` assembles the app, `api/` holds one router per area (leads, documents, accusations, autopilot, ...) |
| `backend/forensic_engine.py` | The scanner: 20 checks on the books |
| `backend/het_engine.py` | The bridge from the web server to the proof checker |
| `engine/` | The proof checker: loads data, reads documents, ticks boxes, plans requests |
| `engine/llm.py` | Gemini reads PDFs and images twice; a field is kept only if both readings agree on every digit |
| `eval/` | Checks that we did not just memorise the practice answers (run `python3 eval/run_all.py`) |
| `data/<dataset>/` | Downloaded books, records and documents (never committed) |
