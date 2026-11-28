# Mentor questions: what to ask, who asks, how

Updated 28 Nov ~14:45 after reading the official portal. Most mechanics questions are answered in `15_portal_and_data.md`. **Do not ask anything the portal already answers**; it wastes mentor goodwill.

## How we communicate [Decision]

- **Het posts in Discord #cortea** as captain, one numbered message, so they can reply inline. **Dev is the in-person liaison** at the Cortea table for domain questions.
- **Discord, in public:** only rules and mechanics. Answers help everyone, and asking costs us nothing.
- **In person:** strategy and domain. These reveal our approach, so never post them.
- **Log every answer** in `10_decision_log.md` within 10 minutes, with who said it.
- Ask the founding engineer (Vlad Tabakov) about the API; ask whoever is the auditor at the table about evidence.

## Answered by the portal (do not ask)

When the Final opens (Sun 09:00 to 14:00). Whether practice counts (no). What a request returns (the entry's paperwork plus records of the people and companies involved). Cap and metering (1 unit per ID per request, repeats charged, no cap). Withdrawals (Final yes, practice no, max 200 standing). Severity (not required). Citations (1 to 20 received document IDs plus 1 to 100 Entry numbers; zip files named in the reasoning). Rate limits (60/min, 4 concurrent). Collusion (practice culprits "did not all act together").

## Batch 1: remaining rules questions (Discord, now)

Paste as is:

> Hi Cortea team, thanks for the portal, it's very clear. A few things we couldn't find:
> 1. In the Sunday afternoon live demo we make real requests on the Final. Do those units count toward our Final metered total, and does the Final dataset stay open for requests after 14:00?
> 2. Does a withdrawn Final accusation count as wrong, or only accusations still standing at 14:00?
> 3. In the Final, does it matter how many of the cited entries are on target (like entries_matched in practice), or only that at least one is?
> 4. How are the three parts weighted: accusations, metered units, and the demo?
> 5. If two people are each responsible for the same scheme, do we accuse both separately with the same documents?
> 6. Are document IDs stable, i.e. if two entries share a document (say a supplier master record), do both responses return the same document_id?
> 7. Wrong practice accusations are counted "test names included": are practice results used in judging at all?
> 8. The hackathon dashboard says judges consider "how well you judge how serious each case is", but the portal says amounts aren't needed. Should we state an amount in the reasoning?
> Thanks! Team 32BitSavvy

## Batch 2: domain (in person, Dev, before 16:00)

Ask the auditor, not the engineer:
1. In the worked example the culprit was the requester, not the AP clerk on the ledger lines. In your experience, which roles are usually the real actors behind each scheme type, and which roles are the usual innocent "names on the line"?
2. What would a partner need to see before signing off an accusation against an employee? What is the minimum evidence chain?
3. What innocent things most often look like fraud in a manufacturer? (Voided duplicates, late invoices, account typos, year-end accruals.)
4. When nobody takes money and the books are made to look better, how do you tie that to a person? Who usually benefits: a manager with a target, the CFO near a covenant?
5. What does a good written reasoning look like for you? Could we see one you'd accept?

## Batch 3: after the first practice accusations (Saturday evening)

- Report anything confusing in the practice API or data (goodwill, and sometimes a hint).
- Confirm the Final uses the same file layout (ledger columns, records zip structure, preamble format).
- Confirm the Sunday afternoon demo slot time.

## Rules for asking

- Never ask "what is the fraud" or anything that sounds like a shortcut.
- Ask about format and rules, not answers.
- Do not probe the service. It is explicitly not a security challenge.
- Thank them in the channel; be the team they want to have dinner with.
