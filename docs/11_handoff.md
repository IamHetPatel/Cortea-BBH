# Handoff: where the engine stands

Read this first in a fresh session, then `docs/33_engine_confidence.md` (§5a lists the gate guards added tonight). Updated 28 Nov, 21:00.

## Rules that always apply
- Commits are authored by IamHetPatel only. **Never add a Claude co-author line.** Branch: `work-by-Het`.
- Never call the Cortea document or accusation API without the user's go-ahead. `engine/cortea_client.py` caches every response; never request an entry twice.
- **Run everything with Python 3.11+** (e.g. `/opt/homebrew/bin/python3.12`). The shell's `python3` may be a 3.9 virtualenv; `engine/__init__.py` now refuses to import there with a clear message.
- Subagents run on Opus. Workflows only for big tasks (see `CLAUDE.md`).
- Final: Sun 09:00 to 14:00. Feature freeze Sun 08:30.

## Team
- **Het:** the engine in `engine/`.
- **Dominik:** the knowledge graph (`docs/34_kg_contract.md`). Do not reuse his branch's lead generation, parsing or fetching.
- **Dev:** the UI, over the JSON API (`docs/45_engine_api.md`). **Hypothesis ids are not stable**; look them up through `/hypotheses`. After tonight's rebuild Mercombe × Lormont is 34 and Hartson × Torwick is 14.

## Pipeline (all idempotent, no network unless stated)
```
python3 -m engine.load practice          # ledger + records
python3 -m engine.docparse practice      # cached HTML/CSV documents -> doc_field
python3 -m engine.llm practice --extract # PDFs/images via Gemini, cached in data/<ds>/llm_cache (network only for new files)
python3 -m engine.detect_free practice   # free-data leads
python3 -m engine.detect_docs practice   # document rules, slots, vetoes, role records
python3 -m engine.evidence practice      # ranked table; --explain ID for one case
python3 -m engine.planner practice --top 15   # next requests; --execute N --live spends units
python3 -m engine.api practice --port 8800    # JSON API for the UI
```
After any rule change: `python3 -m engine.evidence <ds> --reset`, then `detect_free` and `detect_docs` again. Evidence is append-only during a run, so rows written by the old rules stay until you reset. Documents, the request log and human marks are kept.

Tests: `python3 -m unittest discover -s tests` → **340 passing**.

## Done this session (28 Nov evening)
1. **End-to-end check:** all steps pass.
   - Idempotent at 130 evidence rows, 87 hypotheses and 65 role records.
   - Case A (1475): Mercombe S1+ S2− S3+ S4+ S5+, open; the planner's first request is his own payslip GJ-2025-0002095.
   - Case B (4550): S1 on Hartson via "Duplicate check overridden by", S2 empty.
   - Nobody is accusable.
   - Every API endpoint returns valid JSON.
   - No practice strings in `engine/`.
2. **API fixes.**
   - Reasoning for a non-accusable case returned 500; it now returns 409, and `?draft=1` gives a text marked DRAFT.
   - An unknown `status` filter now returns 400.
3. **False-accusation review (Opus, read-only).**
   - It found 4 ways an innocent became accusable (household S2, namesake account holder, register spelling, shared office address) and 6 wrong S4/S2 fills.
   - All are fixed, with regression tests. The reviewer's synthetic harness now yields zero accusable innocents.
   - Details in doc 33 §5a.
4. **Overfitting / units / scale review (Opus, read-only), with fixes:**
   - **Routine-role threshold:** now relative, min(20%, 1/(2·n_eff)), so a 10x company with many clerks keeps the clerk cap.
   - **Expense claims:** no longer fall back to the clerk who keyed them.
   - **Blank values:** a wider set of wordings now counts as blank ("—", "nil", "not logged", …).
   - **Machine preparers:** more names count as non-persons ("auto", "batch", …).
   - **Delegation:** open-ended dates now cover.
   - **Planner:**
     - No placeholder hypotheses.
     - No re-request of a person's own documents.
     - 6-unit cap per person.
     - `request_found_nothing` decay (`--record-misses`).
     - Cold start explores from lead entries.
     - Build 13 s → 1.9 s at 10x (451k entries).

## Open: decide or check before the Final
1. **[Open, Het's call] Expense and sales schemes can never become accusable.** Two S2 rules are missing:
   - No rule writes S2 for self-benefit (a claimant reimbursed to their own account for a claim whose receipt contradicts it).
   - No rule writes `incentive_payout_link` for sales reps.

   A rule is about one hour each. The risk is a false S2 for every honest claimant, so it would need S3 on the same entry.
2. **[Open] S1 for acts that are the person's job.** A clerk who keys every beneficiary manually gets S1 each time. Payroll admins get S1 for bank edits within their rights. Not accusable without S2, but it ranks them.
3. **Sunday 09:00 checks on the Final data**, before any request:
   - Read the loader's "memo shapes that matched no pattern" and party-resolution tables.
   - Read the `docparse` count of fields with a person id.
   - Read `detect_docs`' "could not evaluate" list.

   The rules are keyed on labels; a silent miss shows up only there.

   Also check:
   - The Final dataset folder must be named `final`: the prior uses 20 culprits only for that name.
   - If the Final has no delegation register, approvers can never get S4. This is by design, but know it.
4. **Planner judgment.** In the current practice plan, rows 6 to 10 are five Hartson S1 requests on other suppliers. Her S1 is already on file and her blocker is S2, so a human should skip them. The planner always asks for the first empty slot; it does not yet aim at S2 when the person's S1 is established on a sibling hypothesis.
5. Not handled: a supplier refund net of a fee does not trigger the reversal veto.

## Practice state
- Practice units used: 29 (20 entries requested by Het, 9 by teammates). 161 documents cached in `data/practice/pbc/`. No accusations sent.
- Pre-fix database backup (session scratch, may be cleared): `practice_before_fix.sqlite`.

## Next steps
1. Decide item 1 above; if yes, build it with tests and re-run the harness. Freeze at 08:30.
2. Write the one-page diagrams: objects, sequence, one worked case.
3. Predict first, then accuse on practice: freeze the engine, write down its accusable list, then send. Use practice feedback to fix causes, never to add case-specific rules.
4. Agree the KG tables with Dominik; tell Dev about the 409/`draft` change and unstable ids.
