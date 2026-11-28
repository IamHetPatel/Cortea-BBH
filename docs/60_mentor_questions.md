# Mentor questions: what to ask, who asks, how

## How we communicate [Decision]

- **One liaison:** Dev owns in-person contact with Cortea; Het posts in Discord as captain. Others pass questions to them. This avoids five people asking the same thing and lets Cortea see one organised team.
- **Two channels, split by type:**
  - **Discord #cortea, in public:** mechanics questions (API, formats, timing, scoring). Answers help everyone, and asking them publicly costs us nothing. Batch them into one message, numbered, so they can reply inline.
  - **In person at the Cortea table:** strategy and domain questions (what evidence holds up, how auditors sample, which schemes are common). These reveal our approach, so do not post them.
- **Log every answer** in `10_decision_log.md` within 10 minutes, with who said it. Verbal answers get lost.
- **Ask early, in one batch.** Mentors get swamped after 15:00. Second batch after we have touched the practice API (errors, surprises).
- **Ask for the person, not the channel:** Vlad Tabakov (Founding Engineer) for API questions; an auditor on their team for domain questions. Ask who the auditor is at the table.

## Batch 1: mechanics (Discord, now)

Draft message, paste as is:

> Hi Cortea team, a few mechanics questions so we plan our requests properly:
> 1. When does the main case (the manufacturer, ~1M entries) become available, and when does the scored run happen? Is Sunday's dataset a different company from the one we can download today?
> 2. Do document requests on the practice case count toward the leaderboard total, or only requests on the main case?
> 3. For one transaction ID, what comes back exactly: every document linked to it (invoice + receipt + bank statement), or one document? Is a bank statement a per-transaction excerpt or a full monthly statement that covers many transactions?
> 4. Is there a hard cap on requests, or only the leaderboard count? If there is a formula for efficiency, can you share it?
> 5. Accusations: can an accusation be withdrawn or updated with more evidence later? Does a withdrawn accusation still count against us? Can we accuse the same person once per scheme, or once in total?
> 6. What counts as a valid citation in an accusation: document IDs from requests only, or also ledger transaction IDs?
> 7. How do we express severity: an amount, a bucket, or a count of transactions?
> 8. Are the responsible people always employees (name + employee number), or can an outside supplier contact be the answer?
> 9. Can there be collusion, i.e. two or more people on one scheme? Do we accuse each separately with the same documents?
> 10. API: rate limits, one key per team, and is the leaderboard public in real time with team names?
> Thanks! Team [name]

## Batch 2: data shape (Discord, as soon as the downloads are open)

Ask only what the files do not answer themselves. Check first:
- Ledger: does it have `created_by`, `approved_by`, posting timestamp vs document date, GL account, cost centre, payment method, counterparty bank account at payment time, document reference number?
- Staff: role, department, approval limit, bank account, address, start and end date, manager?
- Supplier and customer: bank account, address, contact person, registration date, created_by?
- Company: fiscal year, approval policy, materiality thresholds?
- Documents: image or PDF? Are forgeries visually detectable (changed amounts, mismatched fonts)? Are some documents missing on purpose ("no document exists" is itself evidence)?

## Batch 3: domain (in person, Dev, before 15:00)

Ask the auditor, not the engineer:
1. What would a partner need to see before signing off an accusation against an employee? What is the minimum evidence chain?
2. Which schemes do you see most in manufacturing clients: shell vendors, kickbacks, expense fraud, payroll, inventory, revenue cut-off?
3. How do you decide what to sample in practice: materiality, risk scoring, monetary unit sampling? What do you do when a document request comes back and contradicts the ledger?
4. What innocent things most often look like fraud? (Year-end adjustments, bulk buys, shared surnames, legitimate round amounts.)
5. In the worked examples you published, which signals in the ledger would have pointed you at the person, before any document?
6. What does a good audit memo look like? Could we get a one-page example to copy the structure?
7. How would they judge "severity" of a case in their own work: amount, duration, intent, number of controls bypassed?

## Batch 4: after first practice run (Discord or table, Saturday evening)

- Report anything odd in the practice solution versus the data (gives us goodwill and sometimes a hint).
- Ask whether the main case uses the same document types and the same schema.
- Confirm the Sunday timetable for the scored run, and whether judges will look at the tool on the main case live.

## Rules for asking

- Never ask "what is the fraud" or anything that hints we want a shortcut.
- Ask about format and rules, not answers.
- Thank them in the channel; be the team they want to have dinner with.
