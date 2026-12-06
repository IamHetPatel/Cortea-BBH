# Vouch: who cooked the books, proved from the source documents

Built for the **Cortea "Audit Clue: Who Cooked the Books?"** track at Tech: Europe Hackathon Berlin 2026.

Vouch is a forensic audit workbench. It reads a company's full general ledger and free records, points at the few
people who most likely committed fraud, requests as few metered supporting documents as possible, and files an
accusation only when documents prove **who acted, that they benefited, and that the books contradict reality**,
after innocent explanations have been checked.

> **Agents reviewing this repo:** start with the table below, then [docs/how-it-works.md](docs/how-it-works.md) (plain words),
> [docs/engine.md](docs/engine.md) (the proof contract) and [AGENTS.md](AGENTS.md) (decisions and their reasons, newest last).
> Every claim in this README points to the file that implements it and a command that checks it without network access.

---

## The three challenge goals, and where each one lives

| Goal | How Vouch does it | Code | Check it (no network) |
|---|---|---|---|
| **Find the people** (not the clerks doing their job) | 16 engine detectors plus 20 SQL scanners read the ledger and free records at 0 units. Every suspicion becomes a **hypothesis = person × act × counterparty**. A record with no known person (a supplier, an employee record) is a placeholder and can never be accused. | [engine/detect_free.py](engine/detect_free.py), [engine/detect_more.py](engine/detect_more.py), [backend/forensic_engine.py](backend/forensic_engine.py) | `python3 eval/run_all.py` (planted innocents) |
| **Prove it** | Documents fill **five proof slots**: S1 the person acted, S2 the money or a bonus reached them, S3 a contradiction or bypassed control, S4 every innocent explanation tested, S5 entry and document cited. **Vetoes** (declared interest, covering delegation, honest reversal, real invoice paid to the supplier's own account) block a case outright. Only a case with all five slots can be filed: the server refuses anything else. | [engine/evidence.py](engine/evidence.py), [engine/detect_docs.py](engine/detect_docs.py), `_accusation_gate` in [backend/main.py](backend/main.py) | `PYTHONPATH=. .venv/bin/python -m unittest tests.test_detect_docs tests.test_evidence` |
| **Ask for less** | One entry per request. The next request is the one most likely to **close an open case**: when a case lacks only the benefit proof, Vouch requests the suspect's own payroll entry, which returns their home address, payroll account and household to compare with where the money went. New leads come after that. | `benefit_probe_candidates` in [backend/het_engine.py](backend/het_engine.py), [engine/planner.py](engine/planner.py), [backend/voi_ranker.py](backend/voi_ranker.py) | `PYTHONPATH=. .venv/bin/python -m unittest tests.test_planner` |

Every conclusion in the UI clicks through to the highlighted line of the source document (Stage 4 Dossiers →
Stage 3 Inspect).

---

## Results

### Practice (Anron Manufacturing, 107,930 ledger lines): 6 of 6 culprits confirmed by the Audit Clue API

5 of 6 culprits in 7 units, 6 of 6 in 11 units (1.83 units per culprit), from a cold start.

| Culprit | Scheme | Proof that closed it |
|---|---|---|
| Clara N. Merwell | Self-approved wires to "Lorford Counsel" | The payee account's first payment was her own payroll |
| Callum E. Northwood | Supplier bank-notice diversion (Yarview Consulting) | Paid account held by someone else, not at the supplier's address |
| Emil K. Merwood | Inflated expense claims under the $500 approval cliff | Claimed $499.20 against a $395.63 receipt |
| Lucas K. Fairmore | Two flat-pay ghost employees | Ghost payroll account's first payment was his own salary |
| Nora S. Keston | Fictitious goods receipts (Ostmark Actuators) | Paid account at her home address |
| Cyrus C. Halworth | Manual wires to unlisted "Jorbrook Architects" | Change history shows approvals recorded "as" another manager |

### Final (Bnron Manufacturing, 1,077,766 lines, 460,795 entries, 20 unknown culprits)

Final is graded only after the event, so these accusations are **filed and standing, not confirmed**. 9 filed with
about 103 units, each one backed by a document showing the money or a bonus reached the person:

| Filed | Scheme | Proof |
|---|---|---|
| Jonas G. Weswell | Fake-goods supplier (Braxcliff): requested and accepted goods himself, no stores log | Supplier's paid account is held at his home address |
| Jude L. Whitley | 8 ghost employees whose records he created | One ghost's account first received his own January salary |
| Cyrus D. Garworth | 4 ghost employees | Their pay goes to accounts at his home address |
| Zara A. Radman | Ghost employees | Their pay goes to accounts at her home address |
| Emil T. Fairwood | Overrode the duplicate check and three-way match on renamed invoices | Keyed a new beneficiary account for the supplier that is not its master account and is held by a person, not the supplier |
| Chloe A. Marlstead | December sales booked for a bonus | Warehouse emails: "not picked… dispatch will be next year"; she released the invoices, nothing shipped, credited in January; her bonus depended on them |
| Sofia M. Thornton | Same scheme | Bonus target missed without the contested sales; no contract on file |
| Tomas L. Fairstead | Same scheme, smaller | Same emails and January credit notes |
| Quinn F. Halbrook | Inflated expense claims (20 of 67 just under $500) | Claim $64 above its receipt |

Free-data scouting notes and the suspects documents did **not** close are in [docs/final-run-recon.md](docs/final-run-recon.md).

---

## What the Final run taught us (and what we changed)

At 73 units the automatic loader had produced only 2 accusations. Reading the knowledge graph and the cached
documents showed four flaws, all fixed in commit `7a2baa3`, with the reasoning in [AGENTS.md](AGENTS.md) section 6:

1. **It never took the second step.** After one look at a lead it moved to a new one, so cases sat at 4 of 5 slots.
   Now a case missing only the benefit proof gets the suspect's own payroll entry first. That one change closed the
   three ghost-payroll rings (each ring's pay landed at the creator's own home address).
2. **Evidence faded as we collected it.** "This field is usually blank, so naming a person is unusual" was measured
   on the documents we had requested, which are the suspicious ones. Twelve ghost payrolls pushed the share over the
   limit and later ghosts lost their evidence. A field once judged unusual now stays unusual unless it turns routine.
3. **Breaking a rule outscored stealing.** Two self-approved wires to a real supplier's own account scored far above
   55 wires ($740k) to an unlisted payee whose bank account the preparer keyed himself. Now: one person preparing every
   wire to an unlisted payee counts as strong when real payees almost never have a single preparer (measured on the
   ledger: 0 of 135); keying a payee's bank details and preparing the payment is a separation-of-duties breach; a real,
   singly paid invoice paid into the supplier's own master account is vetoed.
4. **A reversal hid the scheme.** Fake December sales credited in January were cleared as "honest corrections". A
   reversal in a later period, after the person's bonus counted the sale, no longer clears it; a goods invoice with no
   shipment that is later reversed is now a contradiction (S3).

Each rule is written as a mechanism, not a name: `tests/test_no_practice_strings.py` fails if any practice person,
supplier or id appears in `engine/`.

---

## Guardrails against false accusations and wasted units

- **Server-side accusation gate:** `POST /api/datasets/{ds}/accusations` returns `409` unless the engine has an
  accusable case on the cited entries, no veto applies and the person is not already accused. A human override needs
  a written reason of 20+ characters and is logged. The autopilot never files by itself.
- **Planted innocents:** [eval/planted_innocents.py](eval/planted_innocents.py) builds look-alikes (a clerk keying
  invoices, household accounts, a namesake account holder, a shared office address, declared interests, covering
  delegations) and fails if any becomes accusable.
- **Kill switch:** `⋮ → Block All API Requests` (or `BLOCK_API_REQUESTS=true`) stops every outbound call from both API
  clients. Document requests are sent one entry per POST with a stable idempotency key, so nothing is paid twice.
- **No LLM in the decision path:** detection and proof are deterministic SQL and parsers. Gemini only transcribes
  scanned receipts and payslips, and every extracted claim must match a verbatim quote or it is discarded.

---

## Repository map

| Path | What it is |
|---|---|
| [engine/](engine/) | The proof engine, Python standard library only: loader, free and document detectors, evidence replay and slots, knowledge graph, request planner. See [docs/engine.md](docs/engine.md). |
| [backend/](backend/) | FastAPI app: REST API, metered document client with cache, SQL scanners, evidence analyzer, autopilot, auth, partner integrations. Serves the built frontend. |
| [frontend/](frontend/) | React + Vite workbench: Leads → Request → Inspect → Dossiers, with URL routing, `⌘K` search and the `⋮` tools menu. |
| [eval/](eval/) | Overfitting and false-accusation checks (`python3 eval/run_all.py`). |
| [tests/](tests/) | Unit and integration tests (engine, backend, gate, file search, security). |
| [docs/](docs/) | Design notes: confidence model ([33](docs/engine-confidence.md)), knowledge-graph contract ([34](docs/knowledge-graph.md)), engine API ([45](docs/engine-api.md)), Final scouting ([final_recon.md](docs/final-run-recon.md)). |
| `data/` (not committed) | Downloaded ledgers, records, document cache and engine databases per dataset. |

---

## Setup and run

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/) (or pip), Node 20+.

```bash
# 1. Python dependencies (engine/ itself needs none)
uv sync                       # or: python3 -m venv .venv && .venv/bin/pip install -e .

# 2. Configuration
cp .env.example .env          # set AUDIT_CLUE_TOKEN; GEMINI_API_KEY and VONAGE_* are optional

# 3. Frontend
cd frontend && npm install && npm run build && cd ..

# 4. Run (API + built UI on one port)
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Without Vonage credentials, a browser on the same machine signs in as "Local Auditor";
remote visitors are refused. In the app, pick **Practice** or **Final**, download the free files (0 units), and work
through the four stages.

The engine also runs on its own from the command line:

```bash
python3 -m engine.load final            # build data/final/engine.sqlite from the free files
python3 -m engine.detect_free final     # free-data hypotheses
python3 -m engine.detect_docs final     # document rules, after documents arrive
python3 -m engine.evidence final        # ranked cases with their five slots
python3 -m engine.planner final --top 10   # what to request next (plans only, spends nothing)
```

## Verify (no network calls)

```bash
python3 eval/run_all.py                                            # unit suite, planted innocents, practice scoreboard, label rewording
PYTHONPATH=. .venv/bin/python -m unittest tests/test_server_gate.py -v   # accusation gate, 3-entry cap, kill switch
PYTHONPATH=. .venv/bin/python -m unittest tests/test_file_search.py -v
cd frontend && npm run build                                       # TypeScript check + production build
```

Notes: the practice scoreboard needs `data/practice/engine.sqlite` with the cached practice documents. Stop the server
before running backend tests that open `data/practice/ledger.duckdb` (DuckDB allows one writer).

---

## Partner technologies

| Partner | What it does here | Where |
|---|---|---|
| **Google Gemini** | Transcribes scanned PDFs and images (receipts, payslips) during the post-request refresh; every extracted claim must match a verbatim quote. Optional reasoning polish limited to cited evidence. | [backend/llm_extractor.py](backend/llm_extractor.py), [engine/llm.py](engine/llm.py) |
| **Vonage Verify v2** | OAuth 2.0 + PKCE sign-in for auditors with a one-time code by SMS, voice, WhatsApp or email; protects every `/api/*` route. | [backend/auth.py](backend/auth.py), [backend/vonage_client.py](backend/vonage_client.py) |
| **ClickHouse** | Embedded chDB (or ClickHouse Cloud) for ledger quantiles, Benford analysis, agent telemetry and a sandboxed read-only SQL explorer. | [backend/clickhouse_analytics.py](backend/clickhouse_analytics.py) |
| **Aikido Security** | Zen runtime firewall bound to the signed-in auditor, plus SAST/SCA autofixes merged (path checks on every file name built from API data). | [backend/security_zen.py](backend/security_zen.py), [engine/secure.py](engine/secure.py), [SECURITY.md](SECURITY.md) |

---

## Documentation index

| Read this | For |
|---|---|
| [docs/how-it-works.md](docs/how-it-works.md) | The whole system in plain words: four screens, two engines, what costs units |
| [docs/engine.md](docs/engine.md) | The proof contract (hypotheses, slots, vetoes) and how to use the engine without overfitting |
| [docs/forensic-playbook.md](docs/forensic-playbook.md) | The fraud patterns, the documents that prove each one, and their innocent look-alikes |
| [SECURITY.md](SECURITY.md) | Threat model, the accusation gate, kill switch, Aikido setup |
| [AGENTS.md](AGENTS.md) | Working guide for coding agents: decisions, reasons, pitfalls, verification commands |
| [docs/engine-confidence.md](docs/engine-confidence.md) | Why each weight, slot and veto exists |
| [docs/final-run-recon.md](docs/final-run-recon.md) | Final-dataset scouting from free data, and what documents later showed |
