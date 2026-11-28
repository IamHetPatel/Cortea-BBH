# Decision log and mentor answers

Append only. Newest at the bottom. Format: `YYYY-MM-DD HH:MM` CET, who, what, source.

## Decisions

- **2026-11-28 ~13:00, team.** Track = Cortea. Reonic is the fallback only if the Cortea API or data is unusable; Distil Labs dropped. Reasoning in `../BBH_Cortea_context.md` section 7 and the comparison table in the chat.
- **2026-11-28 ~13:00, Het.** Four partner techs: Gemini (document reading + dossier), ClickHouse (ledger analytics), Aikido (security scan, side prize), Vonage (2FA sign-off before an accusation is sent, side prize). Tavily not used: vendors are fictional, web presence proves nothing.
- **2026-11-28 ~13:00, Het.** Engine freeze moves to Saturday night. Sunday morning = live scored run on the new dataset, then video. (Superseded 14:45: feature freeze Sun 08:30, because the Final runs 09:00 to 14:00.)
- **2026-11-28 ~13:00, Het.** Accusation gate requires two independent evidence types: a ledger pattern plus a document contradiction. Severity = proven amount in the chain. (Superseded 14:45: severity dropped; the gate accepts an identity link or a contradiction, see `32_evidence_and_accusations.md` §2.)

- **2026-11-28 ~14:45, Het.** Official portal found (https://audit-clue.exe.xyz). Decisions from it:
  - Severity dropped from the accusation gate; kept only as optional context in the reasoning.
  - Practice is our free lab: learn the document map per entry Source, calibrate the gate with instant feedback. Still cache and never repeat an ID.
  - Every POST carries an Idempotency-Key; every response and file is cached by document_id and sha256.
  - HTML and CSV documents are parsed without an LLM; Gemini only for PDFs, images and the reasoning text.
  - The dossier must show "why the people around them are not to blame" (practice brief requirement).
  - Sunday plan rebuilt around the 09:00 to 14:00 Final window; video recorded on practice before 08:30.
  - Practice data profile and the API contract live in `15_portal_and_data.md`.

## Facts learned from Cortea (fill in as answered)

| When | Question | Answer | Source |
|---|---|---|---|
| 28 Nov opening talk | Is there a new dataset for scoring? | "Tomorrow there will be a new data set where you will do the run and prove that you can do it." | Cortea speaker on stage |
| 28 Nov opening talk | Are there innocent outliers? | "Not everything that looks off is actually a fraud. It might be just an outlier. Someone was just doing their job." | Cortea speaker on stage |
| 28 Nov opening talk | Are requests monitored? | "You cannot just download the whole documents... you need to request it mindfully and we will be monitoring it... solve it with the least requests possible." | Cortea speaker on stage |
| 28 Nov opening talk | Is evidence checked? | "You need to provide the evidence like in the real audit. And we will check if your evidence is correct. It's not only the answer." | Cortea speaker on stage |
| 28 Nov portal | When does the main case drop? | Final released **Sun 09:00**, closes **14:00**. ~1M lines, 20 people, "a different problem". | audit-clue.exe.xyz |
| 28 Nov portal | Do practice-case requests count? | No. "Practice does not count." Judges use Final accusations, Final metered units and the live demo. | audit-clue.exe.xyz |
| 28 Nov portal | What comes back per transaction ID? | The entry's own paperwork **plus records of the people and companies involved**. PDF, image, HTML or CSV. ≤50 docs per response. | /datasets, /openapi.json |
| 28 Nov portal | Request cap or formula? | No cap. metered_units = 1 per ID per request, repeats charged again, public leaderboard. 60 req/min, 4 concurrent. Idempotency-Key replays are free. | /api |
| 28 Nov portal | Can accusations be retracted? | Final: yes, DELETE, up to 200 standing. Practice: no, but unlimited with instant correct/false. | /openapi.json |
| 28 Nov portal | Severity format? | Not required. "You do not have to name the scheme or say how much it cost." | audit-clue.exe.xyz |

Full question list with priorities: `60_mentor_questions.md`.

## Research notes, 28 Nov ~14:00 (web agent; superseded 14:45: the official portal exists, see `15_portal_and_data.md`)

- **No public portal, API docs, schema or worked examples exist for the BBH Cortea case** as of 28 Nov. Everything must come from the Discord #cortea channel (https://discord.gg/brSqTjJVdh) or the on-site team. Do not build against a guessed API; `cortea_client` stays the only module that knows it.
- **Cortea ran a similar case at the {Tech:Europe} x Almedia Summer Lock-In (Berlin, 2026).** Company "Muster Verpackungen GmbH FY2025", GoBD/GDPdU exports, DE/EN documents, ~20k ledger rows, ~35 documents, no request API. Participant write-ups:
  - https://github.com/starboy-3/follow-the-money (best write-up)
  - https://github.com/jaemil/tech-europe-hackathon-cortea , https://github.com/Lordcreos/hackathon-cortea , https://github.com/muhammadsamir11/cortea-hackathon , https://github.com/theRealProHacker/audit-hack
  - Planted schemes there: **fake vendor (self-approved, no goods receipt)**, **capitalised repairs**, **cut-off (December service, January invoice, no accrual)**, **threshold splitting (same-day payments just under the approval limit)**. Plus **7 legitimate decoys**.
  - Their stated rules: "every claim links to the exact document, page and verbatim passage"; "flagging clean items counts against you, optimise for precision, not recall"; judging on a separate final dossier.
  - [Inference] Expect the same authoring style at BBH, scaled up: the same four scheme families, German-style documents (GoBD exports, DE invoices), decoys that mirror each scheme, and evidence checked at document level. Playbook rows A1, A3, C2, D2 are the first detectors to build. Assign someone 20 minutes to read starboy-3's README before the design review.
- The Notion hackathon manual (https://techeurope.notion.site/bigberlinhack) still shows the April tracks; the Nov manual is unindexed. The live dashboard (login) is the source of truth.

- **2026-11-28 afternoon, Het.** Team registered on the portal; token stored in `.env` as `CORTEA_TOKEN` (gitignored, never committed). Verified with the free `GET /api/practice/usage`: HTTP 200, 0 metered units. Token expires 48 hours after signup, which covers the Sunday afternoon demo. Store a copy in the team password manager; it was shown once.
