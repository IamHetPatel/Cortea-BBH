"""Adversarial Prosecutor / Defense Attorney forensic investigator + 4-Gate Culpability engine."""

from __future__ import annotations

import json
import math
from typing import Any

from tickmark.agents.llm_client import GeminiStructuredClient
from tickmark.agents.reasoning_builder import build_six_block_reasoning
from tickmark.agents.schemas import (
    CaseVerdict,
    DefenseRebuttal,
    PersonDispositionModel,
    ProsecutorBrief,
)
from tickmark.analytics.detectors.registry import load_company_baseline
from tickmark.analytics.graph import detect_graph_collisions
from tickmark.analytics.stats import sprt_step
from tickmark.config import DatasetName
from tickmark.storage.duckdb_store import DuckDBStore
from tickmark.storage.sqlite_store import SQLiteStore

PROSECUTOR_SYSTEM_PROMPT = """You are a Principal Forensic Auditor (CFE) acting as the PROSECUTOR in a financial fraud investigation.
STRICT RULES:
1. Base EVERY claim strictly on held PBC documents, ledger entries, and company records provided below. NEVER invent document_ids, transaction_ids, employee_ids, or quotes.
2. NEVER accuse an operational clerk (AP/AR/GL/Treasury/Payroll staff) merely because their name appears as ledger `Preparer` or `Approver`. Those clerks routinely key approved or marked-received transactions. Follow the PBC evidence backwards to the person who initiated, fabricated, hijacked, bypassed controls, or concealed the misconduct.
3. For every forensic claim in `tickmarks` ([T1]..[T7]), copy a SHORT EXACT VERBATIM substring from the source document into `verbatim_quote` so our UI highlighter can highlight it directly in the original HTML/PDF/CSV record.
4. Put ONLY held PBC `document_id` tokens (e.g. `d-...`) in `cited_pbc_document_ids`. Put `records.zip` paths in `cited_record_paths`.
5. Only set gate1/gate2/gate3 = true if uncured misconduct, direct causal attribution in held PBC docs, and knowing involvement (scienter) are all concretely proven."""

DEFENSE_SYSTEM_PROMPT = """You are an independent Forensic Defense Attorney tasked with PREVENTING FALSE ACCUSATIONS (Zero False Accusations is Priority #1).
Given the Prosecutor's brief, all held PBC documents, company policies (POL-*), authority_matrix, delegations, disclosures, and co-touching ledger personnel:
1. Aggressively test every innocent alternative:
   - Clerk Trap: Was the accused just a routine AP/AR/GL/Treasury clerk entering approved/marked-received items?
   - Timely Disclosure: Was a related-party conflict properly disclosed in `disclosures/all.csv` BEFORE the transactions?
   - Valid Delegation: Was a manual journal approved under a valid date-scoped written delegation in `delegations/all.csv`?
   - Honest Mistake / Cured: Was the issue voided, corrected, refunded, or repaid?
   - Valid Commercial Justification: Does a signed contract, bill-and-hold agreement, or physical stores receipt exist?
2. Assign an explicit disposition (`accused` | `cleared_with_evidence` | `escalated` | `pending`) for EVERY co-touching ledger person AND the Prosecutor's suspect.
3. Map the case strictly onto the 4-Tier Forensic Evidence Ladder:
   - Tier A: Rock-solid documentary smoking gun + direct actor attribution + knowing intent + all innocent defenses refuted.
   - Tier B: Strong corroborated control override + direct attribution, no benign cure.
   - Tier C: Incomplete/circumstantial (e.g. missing originals, ambiguous attribution) -> DO NOT ACCUSE yet.
   - Tier D: Exonerated / innocent look-alike / clerk trap -> CLEAR IMMEDIATELY."""


def collect_co_touching_personnel(db: DuckDBStore, entry_numbers: list[str]) -> list[dict[str, Any]]:
    """Enumerate every human Preparer and Approver touching the cluster's ledger entries."""
    if not entry_numbers:
        return []
    ph = ",".join("?" for _ in entry_numbers)
    rows = db.fetchall_dicts(
        f"""
        WITH touched AS (
          SELECT preparer_id AS pid, 'Preparer (' || source || ')' AS role_desc, entry_number
          FROM ledger_entries WHERE entry_number IN ({ph}) AND preparer_id IS NOT NULL
          UNION ALL
          SELECT approver_id AS pid, 'Approver (' || source || ')' AS role_desc, entry_number
          FROM ledger_entries WHERE entry_number IN ({ph}) AND approver_id IS NOT NULL
        )
        SELECT
          t.pid AS person_id,
          COALESCE(s.name, t.pid) AS name,
          COALESCE(s.title, '') AS title,
          COALESCE(s.role, '') AS sys_role,
          string_agg(DISTINCT t.role_desc, ', ') AS role_on_ledger,
          COUNT(DISTINCT t.entry_number)::INTEGER AS entry_count
        FROM touched t
        LEFT JOIN staff_directory s ON s.person_id = t.pid
        GROUP BY t.pid, s.name, s.title, s.role
        ORDER BY entry_count DESC, t.pid
        """,
        entry_numbers + entry_numbers,
    )
    return rows


def build_case_evidence_bundle(
    *,
    dataset: DatasetName,
    lead_id: str,
    db: DuckDBStore,
    sqlite: SQLiteStore,
) -> dict[str, Any]:
    """Assemble the complete 100% grounded evidence package for a lead (ledger + records + held PBC docs + graph)."""
    lead = db.fetchone_dict("SELECT * FROM lead_clusters WHERE lead_id = ?", [lead_id])
    if not lead:
        raise ValueError(f"Lead '{lead_id}' not found in analytics.duckdb")

    top_entries: list[str] = json.loads(lead["top_entries_json"] or "[]")
    # Find all PBC requests tied to this lead OR touching any of top_entries
    pbc_reqs = [
        r
        for r in sqlite.list_pbc_requests(dataset)
        if r.get("lead_id") == lead_id or r["transaction_id"] in top_entries
    ]
    probed_txs = [r["transaction_id"] for r in pbc_reqs if r["state"] == "ready"]

    # Gather all held PBC documents for those probed transactions
    docs_by_id: dict[str, dict[str, Any]] = {}
    unavailable_all: list[dict[str, Any]] = []
    for r in pbc_reqs:
        for u in json.loads(r.get("unavailable_json") or "[]"):
            unavailable_all.append({**u, "transaction_id": r["transaction_id"]})
        for d in sqlite.list_documents_for_tx(dataset, r["transaction_id"]):
            docs_by_id[d["document_id"]] = {
                "document_id": d["document_id"],
                "filename": d["filename"],
                "content_type": d["content_type"],
                "doc_type_class": d["doc_type_class"],
                "sha256": d["sha256"],
                "plain_text": (d.get("plain_text") or "")[:12000],
            }

    # Gather detailed ledger entries for top_entries + probed_txs
    all_tx = list(dict.fromkeys(probed_txs + top_entries[:20]))
    entries_detail = []
    if all_tx:
        ph = ",".join("?" for _ in all_tx)
        entries_detail = db.fetchall_dicts(
            f"""
            SELECT entry_number, CAST(posting_date AS VARCHAR) AS posting_date, source, document_number,
                   memo, counterparty_id, counterparty_name, CAST(gross_amount AS DOUBLE) AS gross_amount,
                   preparer, preparer_id, approver, approver_id, dr_accounts, cr_accounts
            FROM ledger_entries
            WHERE entry_number IN ({ph})
            ORDER BY posting_date DESC
            """,
            all_tx,
        )

    co_touching = collect_co_touching_personnel(db, all_tx)
    collisions = detect_graph_collisions(db)
    baseline = load_company_baseline(db)

    # Pull entity-specific disclosures & delegations context
    discs = db.fetchall_dicts(
        "SELECT CAST(filed_on AS VARCHAR) AS filed_on, person_id, employee_raw, supplier_id, supplier_name, nature FROM disclosures WHERE supplier_id = ? OR person_id = ?",
        [lead["entity_id"], lead["entity_id"]],
    )

    return {
        "dataset": dataset,
        "lead": {
            "lead_id": lead["lead_id"],
            "scheme_family": lead["scheme_family"],
            "entity_type": lead["entity_type"],
            "entity_id": lead["entity_id"],
            "entity_label": lead["entity_label"],
            "cct_p": lead["cct_p"],
            "bh_q": lead["bh_q"],
            "dollar_exposure": float(lead["dollar_exposure"]),
            "first_probe_tx": lead["first_probe_tx"],
            "summaries": json.loads(lead["summaries_json"] or "[]"),
            "top_entries": top_entries,
        },
        "probed_transactions": probed_txs,
        "units_spent": sum(int(r["metered_units"]) for r in pbc_reqs if r["state"] == "ready"),
        "ledger_entries": entries_detail,
        "co_touching_personnel": co_touching,
        "pbc_documents": list(docs_by_id.values()),
        "unavailable_records": unavailable_all,
        "graph_collisions": collisions,
        "entity_disclosures": discs,
        "policy_summary": {
            "expense_second_approval_from": baseline.expense_second_approval_from,
            "expense_receipt_required_from": baseline.expense_receipt_required_from,
            "payment_run_weekdays": baseline.payment_run_weekdays,
            "policy_rules": [r.model_dump() for r in baseline.policy_rules],
        },
    }


def apply_case_verdict(
    *,
    dataset: DatasetName,
    lead_id: str,
    prosecutor: ProsecutorBrief,
    defense: DefenseRebuttal,
    db: DuckDBStore,
    sqlite: SQLiteStore,
    max_units_per_lead: int = 3,
) -> CaseVerdict:
    """Persist Prosecutor + Defense adjudication, compute SPRT posterior, and lock clerk dispositions."""
    bundle = build_case_evidence_bundle(dataset=dataset, lead_id=lead_id, db=db, sqlite=sqlite)
    lead = bundle["lead"]
    case_id = f"case-{dataset}-{lead_id}"

    # Calibrate capped prior pi_0 <= 0.35 from cluster CCT
    cct = max(float(lead["cct_p"]), 1e-12)
    pi0 = min(0.35, max(0.05, 0.05 + 0.03 * (-math.log10(cct))))
    prior_logit = math.log(pi0 / (1.0 - pi0))
    units_spent = int(bundle["units_spent"])

    # Enforce 4-Gate Culpability: if any of Gates 1-3 fail, cap tier at C/D
    eff_tier = defense.evidence_tier
    if not (
        prosecutor.gate1_uncured_misconduct
        and prosecutor.gate2_direct_causal_attribution
        and prosecutor.gate3_knowing_scienter
    ):
        if eff_tier in ("A", "B"):
            eff_tier = "C"
    if (
        defense.clerk_trap_detected
        or defense.disclosure_defense_valid
        or defense.policy_or_delegation_defense_valid
        or defense.honest_mistake_or_cured_defense_valid
    ):
        eff_tier = "D"

    post_p, post_llr, sprt_action = sprt_step(prior_logit, eff_tier, units_spent, max_units=max_units_per_lead)

    # Merge co-touching ledger personnel with Defense dispositions so NONE are ever silently dropped
    disp_map: dict[str, PersonDispositionModel] = {d.person_id: d for d in defense.person_dispositions}
    for ct in bundle["co_touching_personnel"]:
        pid = ct["person_id"]
        if pid not in disp_map:
            disp_map[pid] = PersonDispositionModel(
                person_id=pid,
                name=ct["name"],
                role_on_ledger=f"{ct['role_on_ledger']} ({ct['entry_count']} entries)",
                disposition="accused" if pid == prosecutor.suspect_person_id and eff_tier in ("A", "B") else "pending",
                notes="Pending explicit auditor clearance review",
            )
    merged_disps = list(disp_map.values())
    defense_updated = defense.model_copy(update={"person_dispositions": merged_disps, "evidence_tier": eff_tier})

    verdict = CaseVerdict(
        case_id=case_id,
        lead_id=lead_id,
        scheme_family=lead["scheme_family"],
        evidence_tier=eff_tier,
        posterior_prob=round(post_p, 4),
        sprt_action=sprt_action,
        prosecutor=prosecutor,
        defense=defense_updated,
    )
    reasoning_draft = build_six_block_reasoning(verdict, total_exposure=lead["dollar_exposure"])

    status = (
        "cleared"
        if sprt_action == "STOP_CLEAR"
        else ("ready_for_review" if sprt_action == "STOP_ACCUSE_READY" else "probing")
    )
    sqlite.upsert_case(
        {
            "case_id": case_id,
            "dataset": dataset,
            "lead_id": lead_id,
            "scheme_family": lead["scheme_family"],
            "primary_entity_id": lead["entity_id"],
            "status": status,
            "evidence_tier": eff_tier,
            "posterior_prob": round(post_p, 4),
            "sprt_llr": round(post_llr, 4),
            "units_spent": units_spent,
            "suspect_person_id": prosecutor.suspect_person_id,
            "suspect_name": prosecutor.suspect_name,
            "suspect_employee_no": prosecutor.suspect_employee_no,
            "prosecutor": prosecutor.model_dump(),
            "defense": defense_updated.model_dump(),
            "tickmarks": [t.model_dump() for t in prosecutor.tickmarks],
            "reasoning_draft": reasoning_draft,
        }
    )
    sqlite.upsert_person_dispositions(case_id, [d.model_dump() for d in merged_disps])
    return verdict


def investigate_lead_with_gemini(
    *,
    dataset: DatasetName,
    lead_id: str,
    db: DuckDBStore,
    sqlite: SQLiteStore,
    llm: GeminiStructuredClient | None = None,
) -> CaseVerdict:
    """Run independent Prosecutor -> Defense Attorney LLM passes via google-genai."""
    llm = llm or GeminiStructuredClient()
    bundle = build_case_evidence_bundle(dataset=dataset, lead_id=lead_id, db=db, sqlite=sqlite)
    if not bundle["pbc_documents"]:
        raise RuntimeError(
            f"Lead '{lead_id}' has 0 held PBC documents. Probe at least 1 transaction_id (b=1) first!"
        )

    bundle_json = json.dumps(bundle, indent=2)
    prosecutor = llm.generate_structured(
        system_prompt=PROSECUTOR_SYSTEM_PROMPT,
        user_prompt=f"Analyze this forensic evidence bundle and produce a ProsecutorBrief:\n\n{bundle_json}",
        response_model=ProsecutorBrief,
    )

    defense_input = json.dumps(
        {"prosecutor_brief": prosecutor.model_dump(), "evidence_bundle": bundle},
        indent=2,
    )
    defense = llm.generate_structured(
        system_prompt=DEFENSE_SYSTEM_PROMPT,
        user_prompt=(
            "Challenge the ProsecutorBrief, test every innocent/clerk-trap/delegation/disclosure defense, "
            "assign a disposition to every co-touching person, and classify onto Tier A/B/C/D:\n\n"
            + defense_input
        ),
        response_model=DefenseRebuttal,
    )
    return apply_case_verdict(
        dataset=dataset,
        lead_id=lead_id,
        prosecutor=prosecutor,
        defense=defense,
        db=db,
        sqlite=sqlite,
    )
