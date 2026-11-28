# Big Berlin Hack (Nov 2026): Team Context File

Context for teammates and AI coding agents. Labels: **[Fact]** = from the official brief/rules or a cited source. **[Inference]** = reasoning, may be wrong. **[Decision]** = what we agreed or plan.

---

## 1. Event basics [Fact]

- **Event:** BIG BERLIN HACK, organised by {Tech: Europe}, co-hosted by Google DeepMind. ~350 participants. €10k cash main prize.
- **Venue:** The Delta Campus, Berlin (with CODE University).
- **Window:** Sat 28 Nov 2026, 09:30 to Sun 29 Nov 2026, 19:00 CET.
- **Schedule:**
  - Sat 10:00 doors and networking, 10:45 opening and matchmaking, 13:00 lunch, 19:00 dinner/pizza.
  - Sun 14:00 project submission deadline and lunch, 15:30 finalist pitches, 16:30 award ceremony.
- **Deadline:** the dashboard now says **"Submit your project by SUN 14:00"**. Confirmed. (Updated 28 Nov 13:00; the earlier 19:00 text is gone.)

### Rules [Fact]
- Max team size 5.
- **Use at least 4 partner technologies** (listed under Resources). Updated 28 Nov: the dashboard says "min. 4", the earlier brief said 1. Our four: Gemini, ClickHouse, Aikido, Vonage. See `docs/80_partner_tech.md`.
- The project must be created newly at the hackathon. Boilerplates are allowed.
- **Submission:**
  - A 2-minute video demo (Loom or similar) explaining the solution and walking through the key features live.
  - A public GitHub repo with full source code, a README with setup steps, documentation of all APIs/frameworks/tools used, and enough technical docs for the jury.

### Competition mode [Fact]
- **Stage 1 (pre-selection):** **8 finalists advance: 7 Track winners + 1 Open Innovation winner** (updated 28 Nov from the dashboard; the earlier text said 4 Open Innovation + 1 Track). Judged on creativity and technical complexity, with a bonus for partner tech.
- **Stage 2 (finals):** 5-minute live pitch per team before jury and audience. The jury selects the winner. 1st place: €10,000.
- **Implication [Inference]:** winning the Cortea track puts us on the finals stage for the €10k. The track winner slot is the whole game.

### Partners [Fact]
- **Co-host:** Google DeepMind (Gemini).
- **Technology partners** (free credits at the event):
  - Aikido (security)
  - ClickHouse (analytics DB)
  - Gradium (real-time voice AI)
  - Tavily (web search for agents)
  - Vonage (voice/messaging APIs)
- **Track partners:** Almedia, Arbio, Cortea, Distil Labs, F13, Qontext, Reonic.

---

## 2. Our track: Cortea, "Audit Clue: Who Cooked the Books?" [Fact, from the brief]

**Prize:** a fancy dinner with Cortea's founders and engineers for the winning team.

**One-liner (live dashboard, 28 Nov):** "Find the people behind the fraud, prove it, and use as few document requests as you can."

**Official portal: https://audit-clue.exe.xyz** (brief, datasets, docs, API, OpenAPI spec). Full facts in `docs/15_portal_and_data.md`, which overrides this section where they differ. Key points: practice company Anron Manufacturing with **6** culprits, instant feedback, does not count; Final Sun **09:00 to 14:00** with **20** culprits, ~1M lines, results after the event; 1 metered unit per transaction ID per request; accusations need name, employee ID, entries, received document IDs and written reasoning; **scheme and amount are not required**.

**Live brief details (28 Nov, supersede the older "Planned" list):**
- Practice case: a small made-up company, to learn the API. **Its solution is published during the event.**
- Main case: a made-up manufacturer with **about a million ledger lines (portal figure)**. Staff, supplier, customer and company records are **free downloads**.
- Document requests ("PBC requests", prepared by client): **send transaction IDs to the API, get back the documents behind them** (invoices, receipts, bank statements, scans, photos). **Every ID you send counts toward your total on the public leaderboard.**
- Accusations: send a **person's name and employee number (or the ledger person ID)**, and **cite the documents** that prove it.
- Docs: worked examples of common frauds, and the API reference. Cortea auditors and engineers on site all weekend. Contact: Vlad Tabakov, Founding Engineer, Discord #cortea.
- From the opening talk: "tomorrow there will be a new data set where you will do the run" and "not everything that looks off is fraud, it might be just an outlier". See `docs/10_decision_log.md`.

**The problem:**
- Fraud starts with people: a reason to cheat, an opportunity, and a way to justify it (the fraud triangle).
- Some cases are a few fake expenses, others are much bigger schemes.
- AI can flag suspicious numbers, but an auditor needs to know who is responsible and what the evidence actually proves.
- Accusing the wrong person is a serious mistake.

**The goal:** build an interactive investigation tool an auditor can use to:
1. **Identify the people involved:** who is committing fraud, who isn't, and how severe each case is.
2. **Investigate and prove it:** search records, follow leads, and inspect the evidence behind each accusation. Suspicion is not proof, and unsupported accusations count against you.
3. **Find more with fewer requests:** choose which samples to request next instead of asking for everything.
4. **Show a working tool** judges can explore, not just a list of answers. Any stack is fine.

**Why it's hard:**
- Connecting people to transactions and messy documents.
- Separating fraud from innocent anomalies.
- Choosing which lead is worth another sample request.

**What Cortea provides (marked "Planned" in the brief):**
- Synthetic transaction data and company records.
- Supporting documents through a **sample-request API**.
- Documentation, plus audit and engineering support on site.

**Judging criteria (live dashboard, 28 Nov; the percentages from the earlier brief are gone):**
| Criterion | What it says |
|---|---|
| Detection and evidence | How many of the people responsible you find, how well you judge how serious each case is, whether your evidence holds up. Accusing innocent people costs points. |
| Efficiency | How much you find for how many document requests. |
| Tool and demo | A working tool an auditor could use to investigate and check sources, shown clearly in the live demo. |
| Creativity | An original approach that makes the investigation better. |

Earlier draft weights were 40 / 25 / 20 / 15 in that order. **Assume the same ordering of importance** [Inference]: the engine (detection + efficiency) decides the track, the tool and demo decide the finals.

### About Cortea [Fact, from press coverage]
- A Berlin AI startup that builds "Audit Quality Agents". These check audit reports, financial statements and supporting documents before sign-off, cross-check figures, flag discrepancies and find missing information. Human auditors stay in control.
- Raised a **€12M seed in June 2026**, led by Dawn Capital, with Cherry Ventures and Mosaic Ventures. Angels include Larry Bradley (former Global Head of Audit at KPMG).
- Its product reviewed 4,000+ audit reports in the most recent audit season.
- Sources:
  - https://www.invest-in.berlin/n/ai-agents-for-auditors-cortea-lands-eur12m-seed-round/
  - https://bebeez.eu/2026/06/16/berlin-based-cortea-raises-e12-million-seed-round-to-build-ai-quality-layer-for-audit-firms/

**Pitch angle [Inference]:** Cortea's customers are audit firms. Speak their language: evidence, materiality, and "an auditor could defend this in front of a partner". Avoid "AI catches criminals".

---

## 3. Our idea: "Red String" investigation engine + live stage moment [Superseded draft]

> Superseded on 28 Nov by `docs/01_simple_flow.md`, `docs/30`, `docs/31`, `docs/32` and `docs/05`. Kept for history. The old percentages, LangGraph, bank and address matching from free data, and after-hours detection no longer apply.

### Core engine (scores the 65%)
1. **Ingest:** load transactions, people, vendors, approvals and documents into a graph. ClickHouse (partner tech) holds transaction analytics.
2. **Pattern detectors (rule-based):**
   - invoices split just under approval limits
   - self-approval, or approver = requester
   - a vendor's bank account or address matching an employee's
   - duplicate invoices or numbers
   - round amounts, weekend or after-hours postings
   - Benford deviations
   - new vendors with sudden high volume
3. **A suspicion score per person,** combining the signals above with the fraud triangle the brief mentions:
   - **opportunity:** approval rights, control over a vendor
   - **pressure / rationalization:** found in messages or documents, if the data has them
4. **Next-best-sample policy:**
   - Request the document that most reduces uncertainty about *who* is guilty (expected information gain), not simply the most suspicious-looking item.
   - Stop requesting once a person's case is decisive.
   - This directly targets the 25% sampling criterion.
5. **Evidence reading:** Gemini (DeepMind, partner tech) reads requested documents and attaches each finding to the evidence chain.
6. **Accusation gate:**
   - Accuse someone only when a full evidence chain meets a confidence threshold. Everyone else is labelled "suspicious, unproven".
   - Wrong accusations cost points, so precision beats recall.
   - Each accusation gets a severity rating.

### Agents [Decision]
- **Detector agent:** runs the engine, proposes leads and sample requests.
- **Explainer agent:** writes the per-person dossier with citations to source documents.
- **LangGraph** orchestration, if it doesn't slow us down.

### Interactive tool (scores the 20%)
- **Detective cork board:** people as cards, red strings as relationships or money flows, every string clickable down to its source document.
- A **"Why?" panel** per person: a dossier with cited evidence and a severity rating.
- A **timeline replay** of the scheme: money moving through fake vendors.

### Live stage moment (scores the 15% wow)
- Stage idea from an earlier teammate: the audience tries to cheat the app live. Someone sneaks a fake invoice or expense into the dataset, the engine flags it within seconds, and the explainer agent shows why.
- **Live eval scoreboard:** culprits found, innocent people wrongly accused (target 0), sample requests used vs. a naive baseline (request everything).

### Non-negotiables
- Don't build the engine before seeing Cortea's real data and API.
- The engine and evals come first. Stage polish comes after the engine works end to end.

---

## 4. Team and roles [Decision, updated 28 Nov ~14:30]

Team **32BitSavvy**, 4 of 5 members, all checked in. Het is captain. Invite code on the dashboard. Earlier roster (Matteo, Denis, Dhruv) did not materialise; the doc owners below replace them.

Backgrounds: Dominik, Luca and Dev studied mechanical engineering and now work as developers. Strength: structured, numbers-first thinking, which is what the detector and eval work needs. Unknown until the design review: who has shipped React, who wants to talk on stage. **Confirm the lanes in the first 10 minutes of the review; swap freely.**

| Person | Lane | Owns |
|---|---|---|
| **Het Patel** (captain) | Engine | Architecture, detectors, scoring, request planner, accusation gate. Final call on scope. Posts in Discord as the one team voice. |
| **Dominik Helfenstein** | Tool and demo | `web/`: board, dossier, request queue, evidence viewer, sign-off dialog. Drives the demo, records the video. |
| **Luca Deuschel** | Data and eval | Ingest, ClickHouse, data profiling, entity-resolution graph, `eval/scoreboard.py`, synthetic fraud injector, main-case run log. |
| **Dev Savaliya** | Documents and integrations | Cortea API client with the `--live` guard and fixture recorder, Gemini document reader and Decision-1 checks, dossier template, Vonage sign-off, Aikido scan, README. Mentor liaison at the Cortea table. |
| **Slot 5** | Open | Only with a concrete job: pitch narration and write-up, or a second pair of hands on detectors. |

Pitch and finals narration: decide at the review. Default is Dominik (drives the demo) with Het on the engine questions. Everyone writes their own section of the README as they go.

## 5. Timeline [Decision, updated 28 Nov ~14:45]

The Final runs **Sun 09:00 to 14:00**, the same hours as the submission deadline. Engine, tool, video and README draft must be done before 09:00 Sunday; the video is recorded on the practice case. Feature freeze Sun 08:30. Full hour-by-hour plan: `docs/70_plan_next_steps.md`.

---

## 6. Lessons from earlier hackathons [Fact, Het's experience]
- **April BBH:** a 2-person team kept fixing bugs to the last minute and recorded the demo video in 5 to 7 minutes in one take. It lost the track to a team with a human-like voice agent, great design and a strong pitch. Fix: a team of 4, a feature freeze, and an owner for design and pitch.
- **CeTI robotics hackathon (Oct 2026):** the live demo hardware failed after multiple successful tests. Fix: always have a **recorded backup demo**.
- **Partner tech:** use the 4 required ones so they carry the product (Gemini, ClickHouse, Aikido, Vonage), not box-ticking. Tavily only as a fallback.

---

## 7. Other tracks (for reference) [Fact from briefs; company notes from press]
- **Almedia, "Run Freecash for a Night":** a decision service that picks offers and rewards for each player within 50 ms, in a live simulated marketplace with delayed feedback and live market events. 60% profit on the leaderboard, 25% reliability over 20 hours, 15% write-up. Prize Ray-Ban Meta glasses (may change). Almedia says it has a $1B run rate and 170+ staff.
- **Arbio, "From Guest Problem to Fixed":** solve guest problems in short-term rentals with voice or chat, a copilot for human agents, and self-updating tickets. UX counts as much as function. PS5 per member. Arbio raised a $36M Series A and manages 1,000+ units in DACH.
- **Distil Labs, "Going Offline":** fine-tune a small model with distil labs, run it locally, and show it beats the base model on held-out examples. €2,500. One training run takes about 2 to 4 hours (from the docs, unverified).
- **Qontext, "Brand as Software":** a brand and design system as a living platform that agents can use (e.g. via MCP). 2g gold per member + dinner.
- **F13** (AI for vector graphics) and **Reonic** (software for renewable-energy installers): €2,500 each. Briefs weren't released at the time of writing.
- **Open Innovation:** free choice of idea, 1 finalist slot (dashboard, 28 Nov).

**Why we chose Cortea [Inference/Opinion]:**
- Most of the score is objective, which favours engineering over a pitch lottery.
- Likely fewer prize-hunting teams, because the prize is a dinner.
- The prize itself is direct access to the founders.
- High technical ceiling for the single track-finalist slot.
- **Risks:** their data quality is unknown ("Planned"), audit is new to the team, and there's no cash prize.

---

## 8. Open questions
Most are answered by the portal; see `docs/15_portal_and_data.md` and `docs/10_decision_log.md`. Remaining ones are in `docs/60_mentor_questions.md` Batch 1.
