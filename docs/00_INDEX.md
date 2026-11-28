# Docs index: Cortea track, Big Berlin Hack, 28-29 Nov 2026

Read in this order. Each file is one layer; lower layers depend on the ones above.

| Layer | File | What it holds | Owner |
|---|---|---|---|
| start | `11_handoff.md` | **Fresh session? Start here.** Current state, rules, next steps. | Het |
| start | `../ENGINE.md` | **Bringing the engine into another backend (e.g. Dominik's)?** What to take, the decision contract, library and sidecar use, the rules against overfitting. | Het |
| start | `../eval/README.md` | The checks to run before any engine commit: planted innocents, practice scoreboard, label rewording, no practice names in `engine/`. | Het |
| start | `../SECURITY.md` | Security controls with the file that enforces each; Aikido scan and Zen. | Het |
| start | `01_simple_flow.md` | **Read this first.** The whole plan in plain words, one page. | Het |
| start | `02_pipeline_diagram.md` | Mermaid diagram of the whole pipeline, plus one lead worked through. | Het |
| 0 | `../BBH_Cortea_context.md` | Event, rules, brief, team, partners. Source of truth for event rules and the team. For portal, API and data facts, `15_portal_and_data.md` wins. | Het |
| 1 | `10_decision_log.md` | Every decision and every mentor answer, dated. Append only. | whoever learns it |
| 0 | `15_portal_and_data.md` | **Official portal, API contract, practice data profile, Cortea's pattern list.** Overrides any guess in other docs. | Het |
| 1 | `05_directions_and_options.md` | Options ranked by score impact, research directions, what not to build. | Het |
| 2 | `20_fraud_playbook.md` | Domain: fraud schemes, their ledger fingerprints, what document proves each, innocent look-alikes. | Het + Dev (mentor input) |
| 3 | `30_system_design.md` | Architecture, data model, pipeline stages, module boundaries, tech choices. | Het |
| 3 | `31_request_policy.md` | The document-request planner. Our main differentiator. | Het |
| 3 | `33_engine_confidence.md` | **How confidence works:** priority score vs proof slots, storage, worked example, coverage map, build order. | Het |
| 3 | `34_kg_contract.md` | What the engine needs from the knowledge graph: tables, edge types, safety rules. | Het + Dominik |
| 3 | `32_evidence_and_accusations.md` | Evidence standard, accusation gate, exoneration, people around them. | Het + Dev |
| 4 | `40_ui_spec.md` | Screens, components, interactions, what the judges must see. | Dominik |
| 5 | `50_eval_plan.md` | Practice-case scoreboard, metrics, calibration, our own synthetic cases. | Luca |
| 6 | `60_mentor_questions.md` | Open questions, priority, who asks, how, and the Discord draft. | Dev (asks), Het (Discord) |
| 7 | `70_plan_next_steps.md` | Hour-by-hour plan from now to submission, owners, freeze times. | all |
| 8 | `80_partner_tech.md` | How each of the 4+ partner techs is used, setup snippets, gotchas. | Dev |
| 9 | `90_pitch_and_demo.md` | Story, 2-min video script, 5-min finals script, backup plan. | Dominik + Het |

Labels used everywhere: **[Fact]** from organisers or a cited source. **[Inference]** our reasoning. **[Decision]** agreed. **[Open]** unresolved, listed in `60_mentor_questions.md`.

Rule: when a mentor answers something, write it in `10_decision_log.md` first, then fix the doc it affects.
