# Handoff: where the engine stands

Read this first in a fresh session, then `docs/33_engine_confidence.md` (§5a gate guards, §5b recall rules, §5c robustness). Updated 29 Nov, ~01:00. Bringing the engine into Dominik's backend: read `ENGINE.md` first.

## Rules that always apply
- Commits are authored by IamHetPatel only. **Never add a Claude co-author line.** Branch: `work-by-Het`.
- Never call the Cortea document or accusation API without the user's go-ahead. `engine/cortea_client.py` caches every response; never request an entry twice. Team rule: at most 3 IDs per request.
- **Run everything with Python 3.11+** (e.g. `/opt/homebrew/bin/python3.12`). The shell's `python3` may be 3.9; `engine/__init__.py` refuses to import there.
- Subagents run on Opus. Workflows only for big tasks (see `CLAUDE.md`).
- Final: Sun 09:00 to 14:00. Feature freeze Sun 08:30.

## Team
- **Het:** the engine in `engine/`.
- **Dominik:** the knowledge graph. Ours (`engine/kg.py`, `kg_node`/`kg_edge`, `docs/34_kg_contract.md`) is a superset of his in-memory graph, with provenance on every edge. Served at `/api/kg` and `/api/kg/collisions`. Detectors do not read it yet; it feeds the UI and suggests leads.
- **Dev:** the UI in `web/`, wired to the engine through `/engine/{ds}/*` (`engine/ui_api.py`, `docs/45_engine_api.md`). **Hypothesis ids are not stable**; look them up through `/hypotheses`.

## Where it stands
- **Practice:** exactly the six known culprits are accusable. Hartson, Dunman and Mercombe (the two false accusations and the strongest decoy) are not.

  | Id | Person | Scheme | Score |
  |---|---|---|---|
  | 33 | Clara N. Merwell | wire to Lorford Counsel, payee account first used for her payroll | +21.4 dB |
  | 108 | Lucas K. Fairmore | ghost employee paid into his account | +15.4 |
  | 31 | Cyrus C. Halworth | wire to Jorbrook, approval recorded as Mercombe | +9.4 |
  | 72 | Emil K. Merwood | claim above receipts | +5.4 |
  | 97 | Nora S. Keston | payables, Ostmark: paid account keyed at Keston's home address; same person requested and accepted the goods | +4.4 |
  | 102 | Callum E. Northwood | Yarview bank account switched to another holder | +2.4 |

- **Robustness:**
  - The planted-innocent harness gives 0 accusable.
  - Labels reworded with synonyms: still 6/0. Before the canonical label layer this dropped to 0/6.
  - A held-out synonym set: 6/0.
- **Tests:** `python3 -m unittest discover -s tests` → **427 passing**. **Before any engine commit:** `python3 eval/run_all.py` must end with `ALL CHECKS PASSED`.
- **Practice units:** about 38 metered (29 in our `request_log`, 9 by teammates); they don't count. No accusation sent by us.

## Pipeline (all idempotent, no network unless stated)
```
python3 -m engine.load <ds>          # ledger + records
python3 -m engine.docparse <ds>      # cached HTML/CSV documents -> doc_field
python3 -m engine.llm <ds> --extract # PDFs/images via Gemini, cached (network only for new files)
python3 -m engine.detect_free <ds>   # free-data leads (15 detectors incl. engine/detect_more.py)
python3 -m engine.detect_docs <ds>   # document rules, slots, vetoes, role records
python3 -m engine.evidence <ds>      # ranked table; --explain ID for one case
python3 -m engine.planner <ds> --top 15        # next requests; --execute N --live spends units
python3 -m engine.api <ds> --port 8800 [--live] # JSON API + UI contract; --live allows pbc/accuse
npm --prefix web run dev             # UI on :5173, Session menu -> Practice
```
After any rule change: `python3 -m engine.evidence <ds> --reset`, then run `detect_free` and `detect_docs` again. Documents, the request log and human marks are kept.

## Done since the last handoff (28 Nov 21:00 → 29 Nov)
1. **Recall rules** (doc 33 §5b): first-payment payroll account, diverted supplier account, impersonated approval, claim above receipts, incentive payout, reused receipt. The planner now spends 1 unit on each of the best 5 no-person leads to find who acted; that is how Keston and Northwood surface.
2. **Canonical label layer** (§5c): rules read meaning, not wording; evidence keeps the original label.
3. **More document rules from Cortea's scheme list** (§5c): delivery to an employee's home, one account behind two counterparties, switched-and-restored, pay after leaving, onboarded-and-accepted, counted-and-approved.
4. **Free-data detectors for Final-only families** (`engine/detect_more.py`, §5c): splits, price drift, costs as assets, asset relief, round trips, purchase cut-off, reciprocal approvals, delegation scope. 0 leads on practice; each catches a planted scheme and leaves its decoy alone.
5. **Knowledge graph** (`engine/kg.py`) and **Dev's UI wired to the engine** (`engine/ui_api.py`, Practice-live mode, accuse only when the gate says accusable, every attempt logged).
6. **`eval/` suite** (`eval/README.md`): planted innocents, practice scoreboard with cold-start ranks, label rewording, and a unit test that fails if a practice name or id appears in `engine/` (it caught one id in a docparse comment).
7. **Planner discovery window** scales with the expected culprit count: 6 on practice, 20 on the Final (one unit per no-person lead; 3 of the 6 practice culprits were found this way).
8. **Aikido** (`SECURITY.md`, `docs/80_partner_tech.md` §3): `python3 -m engine.secure` runs the API under Zen. The engine has no third-party Python dependencies; `npm audit` is at 0. **Still to do, needs a GitHub sign-in:** connect the repo at app.aikido.dev, fix findings, screenshot the report.
9. **UI:** proof-slot verdict strip, people-on-case cards, gated accusation checklist, recommended request, entity graph, `/present` mode (demo: case 31, Halworth). `units spent` now counts held or requested entries (was 0 of 29).
10. **`ENGINE.md`** for Dominik's agent: what to take, the contract, library and sidecar use, overfitting rules, what is and is not validated.

## Sunday runbook
1. **08:30 freeze.** `git pull`, run `python3 eval/run_all.py`, then `python3 -m engine.api practice` and open the UI to check it renders.
2. **09:00: the Final dataset folder must be named `final`.** The prior uses 20 culprits only for that name.
3. Run `load`, `docparse`, `llm --extract`, `detect_free`, `detect_docs`, `evidence` on `final`. **Before any request**, read:
   - the loader's "memo shapes that matched no pattern" and party-resolution tables;
   - `docparse`'s count of fields with a person id (named people without an id break S1);
   - `detect_docs`' "could not evaluate" list, and labels that map to no canonical name.

   A silent miss shows up only there. If the labels are new, add aliases in `detect_docs.CONFIG['label_aliases']`, then reset.
4. Spend units through the planner only. Re-run detectors after every batch. Accuse only rows the gate marks accusable, after a human reads the evidence (`--explain ID`).
5. If the Final has no delegation register, approvers can never get S4. This is by design.

## Open
1. **Planner aims at the first empty slot.** When a person's S1 is already on a sibling hypothesis, a human should skip further S1 requests for them; the per-person cap (6 units) limits the waste.
2. **S1 for acts that are the person's job** (clerk keying beneficiaries, payroll admin bank edits): it ranks them but cannot make them accusable without S2.
3. A supplier refund net of a fee does not trigger the reversal veto.
4. Known free-data gaps: two-piece splits, no unit prices, cut-off only at year end, accruals per account (an honest accrued late invoice can still become a lead).
5. Optional: accuse the six on practice ourselves (predict first, then send) to show the end-to-end path in the demo. This needs the user's go-ahead.
