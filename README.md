# Vouch

[![CI](https://github.com/IamHetPatel/Cortea-BBH/actions/workflows/ci.yml/badge.svg)](https://github.com/IamHetPatel/Cortea-BBH/actions/workflows/ci.yml)

**A forensic audit workbench that finds who committed fraud in a company's books, proves it from the source
documents, and pays for as few documents as possible.**

Built at Big Berlin Hack 2026 for Cortea's challenge *Audit Clue: Who Cooked the Books?* Each team got a company's
full general ledger and free company records. The documents behind each ledger entry (invoices, approvals, bank
details, personnel files) had to be requested through a metered API, one billed unit per entry. Teams were scored on
culprits found, wrong accusations and units spent.

**[Watch the demo video](https://drive.google.com/file/d/12ipMDtBmUPgNSpOWZhM0lf3oaE8-8IGQ/view?usp=sharing)**

![Leads: 460,795 journal entries screened into 576 leads at zero cost; the co-pilot proposes the next step and holds back a case that is one proof short](docs/images/leads.png)

## Results

| Company | Ledger | Result |
|---|---|---|
| Practice (Anron Manufacturing, 6 culprits) | 107,930 lines | **6 of 6** found, all confirmed by the API, in 11 document requests |
| Final, scored (Bnron Manufacturing, 20 culprits) | 1,077,766 lines | **9 found, 0 wrong**, 103 requests ([leaderboard](https://audit-clue.exe.xyz/leaderboard)) |

On the scored company, 6 of the 13 teams filed at least one wrong accusation. Vouch filed none, because nothing can
be filed until documents prove the act, the benefit and a contradiction, and innocent explanations have been ruled
out. The post-mortem below covers what that strictness cost.

## How it works

```mermaid
flowchart LR
    R["Ledger + company records<br/>(free download)"] --> S["Ledger scanner<br/>20 DuckDB detectors"]
    R --> F["Free-data detectors<br/>person × act × party hypotheses"]
    S --> Q["Ranked leads"]
    F --> P
    Q --> P["Request planner<br/>closes open cases first"]
    P -- "1 unit per entry" --> A[("Audit Clue API<br/>metered documents")]
    A --> D["Document rules<br/>+ grounded transcription of scans"]
    D --> E["Five proof slots<br/>+ vetoes"]
    E --> G{"Server-side<br/>accusation gate"}
    G -- "all five slots, no veto" --> X["Accusation<br/>(a person clicks to file)"]
```

1. **Screen for free.** 36 detectors read the whole ledger and the free records: 20 SQL detectors in DuckDB (about
   3 seconds for a million lines) and 16 in the proof engine. They look for split purchases under approval limits,
   duplicate invoices with tweaked numbers, ghost-employee pay patterns, wires to payees on no supplier list, costs
   moved into fixed assets, and year-end sales reversed in January.
2. **Turn suspicion into hypotheses.** The proof engine (`engine/`, Python standard library only) records each
   suspicion as *person × act × counterparty*. A supplier or employee record with no known person behind it is a
   placeholder and can never be accused.
3. **Request the document that settles the most.** The planner picks one entry at a time. When a case already shows
   the act and a contradiction but not that the money reached the person, it requests that person's own payroll
   entry: it returns their personnel file (home address, payroll account, household) to compare with the account,
   address or owner the money went to. On the scored company that step closed two ghost-payroll rings, each paying
   its fake employees at the home address of the payroll administrator who had created their records.
4. **Prove it in five slots.** Documents fill S1 the person acted, S2 the money or a bonus reached them, S3 a
   contradiction or bypassed control, S4 every innocent explanation tested, S5 entry and document cited. Vetoes
   (a declared interest, a covering delegation, a real invoice paid once into the supplier's own account) block a
   case outright. The score only orders the queue; the slots decide.
5. **Gate every accusation on the server.** The API re-checks the proof on the cited entries before anything is
   filed. A human can override only with a written reason, which is logged.

![Inspect: the proof engine's complete case for a sales cut-off scheme, with the change-history line where the person released a billing hold "awaiting shipment"](docs/images/inspect-sales.png)

## How AI is used, and where it is not

- **No model decides guilt.** Detection, proof slots, vetoes and the gate are deterministic and replayable: every
  number on screen can be traced to an evidence row that cites a ledger entry and a document field.
- **Gemini reads scanned documents.** Receipts and payslips arrive as PDFs and images. Gemini transcribes them
  twice, a field is kept only when both readings agree, and every extracted value must match a verbatim quote from
  the page or it is discarded.
- **An agent loop with a human at the end.** The autopilot can run on its own: it proposes the next request with
  its reasons, fetches documents, clears look-alikes, and pauses when a case is complete. It never files an
  accusation; that stays a click by a person.
- **Built to resist overfitting.** No practice name, supplier, amount or id may appear in `engine/` (a unit test
  enforces it), and every rule ships with an innocent twin in `eval/planted_innocents.py` that must stay clear.

## Try it

To see it without installing anything, watch the [demo video](https://drive.google.com/file/d/12ipMDtBmUPgNSpOWZhM0lf3oaE8-8IGQ/view?usp=sharing).

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
git clone https://github.com/IamHetPatel/Cortea-BBH.git && cd Cortea-BBH
make install          # Python and frontend dependencies
make run              # builds the UI and serves everything on http://127.0.0.1:8000
```

Open http://127.0.0.1:8000, pick **Practice** or **Final** and click **Sync** to download that company's ledger and
records. That download is free and needs no account. Without a token you can explore the ranked leads, the ledger
explorer, statistics, company records and the proof engine's free-data cases. Requesting documents and filing
accusations need a team token from the challenge (`AUDIT_CLUE_TOKEN` in `.env`, see `.env.example`).

Offline, with no download at all:

```bash
make demo             # the proof engine on planted fraud cases and innocent look-alikes, slot by slot
make test             # 522 tests; those that need the private practice documents skip on a fresh clone
make eval             # overfitting and false-accusation checks
```

## Repository

| Path | What it is |
|---|---|
| [`engine/`](engine/) | Proof engine: loader, free-data and document rules, evidence replay, knowledge graph, request planner |
| [`backend/`](backend/) | FastAPI service: [`main.py`](backend/main.py) assembles the app, [`api/`](backend/api/) has one router per area, plus the ledger scanner, the metered document client and auth |
| [`frontend/`](frontend/) | React + TypeScript workbench: Leads → Request → Inspect → Dossiers, every state in the URL |
| [`eval/`](eval/) | Planted innocents, label-rewording robustness, the practice scoreboard |
| [`tests/`](tests/) | Unit and integration tests, run in CI with ruff and the frontend build |
| [`docs/`](docs/) | [How it works](docs/how-it-works.md), [proof contract](docs/engine.md), [confidence model](docs/engine-confidence.md), [fraud patterns](docs/forensic-playbook.md), [decision log](docs/decisions.md), [security](SECURITY.md) |

**Stack:** Python, FastAPI, DuckDB, SQLite, React 19, TypeScript, Vite, Tailwind. Partner technologies from the
event: Google Gemini (document transcription), ClickHouse via chDB (ledger analytics and telemetry), Vonage Verify
(one-time-code sign-in), Aikido (runtime firewall and code scanning).

![Dossiers: every filed accusation with its cited ledger entries and the source documents behind it](docs/images/dossiers.png)

## Post-mortem

The answer key was published after scoring, which allows an honest look at what the design got right and wrong.

- **Right: precision.** None of the 9 accusations was wrong. The people Vouch refused to accuse turned out to be
  innocent: self-approved wires paid to real suppliers, a clerk overriding a duplicate check for a supplier's
  reissued invoice, wires to unlisted payees that could not be tied to the preparer.
- **Fixed during the event:** the automatic loader at first took only first looks at new leads, so cases sat at four
  of five slots; it now closes the cheapest open case first. A rarity rule was measured on the documents we had
  chosen to request, so collecting evidence made the evidence look ordinary; that baseline is now fixed. Details
  and reasons are in the [decision log](docs/decisions.md).
- **Missed: financial-statement fraud.** Costs moved into fixed assets and overstated stock counts have no personal
  payment to trace, so the benefit slot stayed empty and four culprits were never filed. Dropping that slot for
  those schemes is not the answer: on the same data it would have added one culprit and five innocent people.
  The open problem is a signal that separates reporting fraud from honest misclassification.

## Credits

A team project from Big Berlin Hack 2026; see the [contributors](https://github.com/IamHetPatel/Cortea-BBH/graphs/contributors).
The challenge, datasets and scoring API are by [Cortea](https://audit-clue.exe.xyz).
