# Decision log and mentor answers

Append only. Newest at the bottom. Format: `YYYY-MM-DD HH:MM` CET, who, what, source.

## Decisions

- **2026-11-28 ~13:00, team.** Track = Cortea. Reonic is the fallback only if the Cortea API or data is unusable; Distil Labs dropped. Reasoning in `../BBH_Cortea_context.md` section 7 and the comparison table in the chat.
- **2026-11-28 ~13:00, Het.** Four partner techs: Gemini (document reading + dossier), ClickHouse (ledger analytics), Aikido (security scan, side prize), Vonage (2FA sign-off before an accusation is sent, side prize). Tavily not used: vendors are fictional, web presence proves nothing.
- **2026-11-28 ~13:00, Het.** Engine freeze moves to Saturday night. Sunday morning = live scored run on the new dataset, then video. (Earlier plan had freeze at Sun 10:00; keep 10:00 as the hard feature freeze for everything.)
- **2026-11-28 ~13:00, Het.** Accusation gate requires two independent evidence types: a ledger pattern plus a document contradiction. Severity = proven amount in the chain.

## Facts learned from Cortea (fill in as answered)

| When | Question | Answer | Source |
|---|---|---|---|
| 28 Nov opening talk | Is there a new dataset for scoring? | "Tomorrow there will be a new data set where you will do the run and prove that you can do it." | Cortea speaker on stage |
| 28 Nov opening talk | Are there innocent outliers? | "Not everything that looks off is actually a fraud. It might be just an outlier. Someone was just doing their job." | Cortea speaker on stage |
| 28 Nov opening talk | Are requests monitored? | "You cannot just download the whole documents... you need to request it mindfully and we will be monitoring it... solve it with the least requests possible." | Cortea speaker on stage |
| 28 Nov opening talk | Is evidence checked? | "You need to provide the evidence like in the real audit. And we will check if your evidence is correct. It's not only the answer." | Cortea speaker on stage |
| | When does the main case drop? | [Open] | |
| | Do practice-case requests count? | [Open] | |
| | What comes back per transaction ID? | [Open] | |
| | Request cap or formula? | [Open] | |
| | Can accusations be retracted? | [Open] | |
| | Severity format? | [Open] | |

Full question list with priorities: `60_mentor_questions.md`.

## Research notes, 28 Nov ~14:00 (web agent)

- **No public portal, API docs, schema or worked examples exist for the BBH Cortea case** as of 28 Nov. Everything must come from the Discord #cortea channel (https://discord.gg/brSqTjJVdh) or the on-site team. Do not build against a guessed API; `cortea_client` stays the only module that knows it.
- **Cortea ran a similar case at the {Tech:Europe} x Almedia Summer Lock-In (Berlin, 2026).** Company "Muster Verpackungen GmbH FY2025", GoBD/GDPdU exports, DE/EN documents, ~20k ledger rows, ~35 documents, no request API. Participant write-ups:
  - https://github.com/starboy-3/follow-the-money (best write-up)
  - https://github.com/jaemil/tech-europe-hackathon-cortea , https://github.com/Lordcreos/hackathon-cortea , https://github.com/muhammadsamir11/cortea-hackathon , https://github.com/theRealProHacker/audit-hack
  - Planted schemes there: **fake vendor (self-approved, no goods receipt)**, **capitalised repairs**, **cut-off (December service, January invoice, no accrual)**, **threshold splitting (same-day payments just under the approval limit)**. Plus **7 legitimate decoys**.
  - Their stated rules: "every claim links to the exact document, page and verbatim passage"; "flagging clean items counts against you, optimise for precision, not recall"; judging on a separate final dossier.
  - [Inference] Expect the same authoring style at BBH, scaled up: the same four scheme families, German-style documents (GoBD exports, DE invoices), decoys that mirror each scheme, and evidence checked at document level. Playbook rows A1, A3, C2, D2 are the first detectors to build. Assign someone 20 minutes to read starboy-3's README before the design review.
- The Notion hackathon manual (https://techeurope.notion.site/bigberlinhack) still shows the April tracks; the Nov manual is unindexed. The live dashboard (login) is the source of truth.
