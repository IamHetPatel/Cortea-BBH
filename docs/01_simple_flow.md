# The whole plan on one page

For the team. Plain words. Details live in the other docs; this is the map.

## Words we use

- **Ledger:** one CSV with every booking the company made. Free.
- **Line:** one row. **Entry:** all rows sharing one Entry number, e.g. `GJ-2025-0008079` (usually a debit line and a credit line). Practice: 107,930 lines, 45,165 entries.
- **Entry number:** the ID we pay with to get documents, and the ID we cite when we accuse.
- **Records zip:** the company's own files: staff, suppliers, customers, approval limits, who can do what, declared interests, policies. Free.
- **PBC request:** asking the company for the documents behind an entry ("prepared by client"). **1 unit per entry, every time**, even a repeat. Fewer units score better.
- **Unit:** a counter on a public leaderboard, not money. Requesting every practice entry would cost about 45,000.

## The game

A made-up company has people cooking its books. We must name them, cite the entries and documents that prove it, and never name an innocent person. Saturday is **practice**: 6 culprits, every accusation answered right or wrong at once, nothing counts. Sunday 09:00 to 14:00 is the **Final**: a bigger company (about 1M lines), 20 culprits, no feedback until after the event, scored on accusations, units and a live demo.

**Our example all the way through:** supplier Torwick's invoice INV-926068 (18,369.73) was entered on 4 Feb, entered again as INV-926068-A on 17 Feb, and both were paid (6 Mar and 20 Mar). No refund appears in the ledger. That is a lead, not proof of who.

## Part A: build it on practice (Saturday, until Sun 08:30)

**1. Load (Luca).** Ledger and records zip go into tables, plus a graph: people, suppliers, entries and invoices as nodes; "prepared", "approved", "paid to", "invoice paid by" as links. Names and employee numbers come out of the memo text. *Out:* the whole company, linked, in seconds. *Example:* the two Torwick invoices and their two payments are linked by invoice number.

**2. Find leads for free (Het).** Plain rules, no AI: invoice paid twice (same supplier and amount, ref with a suffix like `-A`), paid far faster than usual, split just under an approval limit, approver above their limit. Drop anything the books already explain, such as a "Void duplicate entry" reversal. *Out:* a list of leads, each pointing at entries and the people or suppliers involved. *Example:* Torwick flagged; practice has 36 such double-paid invoices.

**3. Pick which entries to request (Het's planner, a human clicks Approve).** For each open question, the graph lists the linked entries; keep the one whose documents answer it, and that brings in suppliers or people we know nothing about yet. *Out:* a short queue with a reason per line. *Example:* request only the copy invoice (`GJ-2025-0004550`): one invoice entry returns its whole chain, including the payment's documents. 1 unit, not 4.

**4. Request and cache (Dev).** Send at most 3 entries per call. Save every answer; never ask for the same entry twice. *Out:* documents on disk (invoices, purchase orders, goods receipts, supplier records, registry extracts showing owners, correspondence).

**5. Read the documents (Dev).** HTML and CSV parsed by code; PDFs and scans read by Gemini. Each fact becomes evidence, and new links join the graph: who requested the order, who signed for the goods, who owns the supplier. *Example:* if the second payment went to an account that is not Torwick's, request the "-A" invoice next to see who created the copy.

**6. Prove one person, clear everyone else (Het).** Accuse only with a ledger pattern **plus** a document that ties the person to it, a confidence of 0.95 or more, and one line for every other person on those entries saying why they are not to blame. The clerk who typed an invoice was usually just doing the job. *Out:* a case file, or "suspicious, unproven" with the one request that would settle it.

**7. Accuse (Dev, after a phone-code sign-off).** Send name, employee ID, entries, document IDs and a written reasoning. *Out:* right or wrong, instantly, on practice.

**8. Show it (Dominik).** Board, case file, request queue, document viewer: a judge clicks from a name back to the source.

**23:00 Saturday:** full practice run, target 6 of 6 found and 0 wrong. **Sun 07:00 to 08:30:** record the video on practice. **08:30:** feature freeze.

## Part B: run it on the Final (Sunday 09:00 to 14:00)

Same code, new company, new graph.
- **09:00** download the Final ledger and zip (free) and run the loader. It prints anything it could not read; fix the config and re-run.
- **09:20** run the leads; a human looks at the top people before spending a unit.
- **09:30 to 12:30** repeat steps 3 to 7. Accuse as each case passes the gate; withdraw if new evidence weakens it.
- **12:30** stop accusing. **13:15** submit. **Afternoon:** live demo.

## What carries over from Saturday to Sunday

| Carries over | Does not carry over |
|---|---|
| All the code: loader, leads, planner, gate, screens | The practice graph, names, suppliers, numbers |
| The kind of links (prepared, approved, paid to) | Anything tuned to Anron's specific amounts |
| The document map (which entry type returns which documents), checked with the first few Final requests | Practice culprits or patterns: the Final is "a different problem" |

The Final graph is built **from scratch** from the Final ledger. It does not merge with practice, and the ledger never says who is guilty: "20" is only how many to find.

## Golden rules

1. Free data first. Each entry requested costs 1 unit, even a repeat.
2. The person typing a line is often innocent; the culprit can be someone not on the line at all.
3. Every claim cites an entry number or a document ID.
4. No document request or accusation without the `--live` flag and a human click.
