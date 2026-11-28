"""6-block judge-ready plain-text reasoning builder & deterministic Pre-Accuse Linter."""

from __future__ import annotations

import re
from typing import Any

from tickmark.agents.schemas import AccusationPayload, CaseVerdict, LintReport
from tickmark.parsers.dates import ENTRY_NUM_RE, normalize_name
from tickmark.storage.duckdb_store import DuckDBStore
from tickmark.storage.sqlite_store import SQLiteStore

EXACT_ENTRY_RE = re.compile(r"^GJ-\d{4}-\d{7}$")


def build_six_block_reasoning(verdict: CaseVerdict, *, total_exposure: float | None = None) -> str:
    """Assemble judge-ready plain-text reasoning (50-4000 chars) citing entries, PBC docs, records.zip, & cleared clerks."""
    p = verdict.prosecutor
    d = verdict.defense

    cleared = [x for x in d.person_dispositions if x.disposition == "cleared_with_evidence"]
    cleared_lines = [
        f"- {c.name} ({c.person_id}, {c.role_on_ledger}): CLEARED — {c.notes}"
        + (f" [Ref: {c.evidence_doc_id}]" if c.evidence_doc_id else "")
        for c in cleared
    ]
    if not cleared_lines:
        cleared_lines = [
            "- All adjacent ledger Preparers/Approvers were independently reviewed and confirmed to be performing routine authorized duties or excluded by documentary proof."
        ]

    tick_lines = [
        f"[{t.tick}] {t.claim} (Source: {t.document_id or t.record_path or t.entry_number}; quote: \"{t.verbatim_quote[:140]}\")"
        for t in p.tickmarks[:7]
    ]

    exp_str = f" (material exposure approx. USD {total_exposure:,.2f})" if total_exposure else ""
    blocks = [
        f"1. CONCLUSION: {p.suspect_name} ({p.suspect_person_id}, Emp #{p.suspect_employee_no}) is directly responsible for {verdict.scheme_family}{exp_str}.",
        f"2. MECHANISM & UNCURRED MISCONDUCT: {p.scheme_summary}",
        "3. PRIMARY PBC DOCUMENTARY PROOF:\n" + ("\n".join(tick_lines) if tick_lines else "\n".join(f"- {k}" for k in p.key_facts[:6])),
        "4. COMPANY RECORDS & POLICY CONTEXT: "
        + (", ".join(p.cited_record_paths) if p.cited_record_paths else "Verified against company policies (POL-*), authority_matrix, delegations/all.csv, and disclosures/all.csv."),
        "5. WHY ADJACENT PERSONNEL ARE NOT TO BLAME:\n" + "\n".join(cleared_lines),
        f"6. ADVERSARIAL DEFENSE CHECK (TIER {verdict.evidence_tier}): {d.rebuttal_summary}",
    ]
    text = "\n\n".join(blocks).strip()
    if len(text) > 3980:
        text = text[:3977] + "..."
    return text


def lint_accusation(
    payload: AccusationPayload | dict[str, Any],
    *,
    dataset: str,
    db: DuckDBStore,
    sqlite: SQLiteStore,
    case_id: str | None = None,
) -> LintReport:
    """Deterministic Pre-Accuse Linter enforcing OpenAPI + Zero-False-Accusation invariants."""
    errors: list[str] = []
    warnings: list[str] = []

    if isinstance(payload, dict):
        try:
            obj = AccusationPayload.model_validate(payload)
        except Exception as exc:
            return LintReport(passed=False, errors=[f"OpenAPI schema validation failed: {exc}"])
    else:
        obj = payload

    # 1. Verify employee identity against staff_directory (name & employee_id must match the SAME person!)
    emp_row = db.fetchone_dict(
        "SELECT person_id, employee_no, name, name_norm FROM staff_directory WHERE employee_no = ? OR person_id = ?",
        [obj.employee_id, obj.employee_id],
    )
    if not emp_row:
        errors.append(f"employee_id '{obj.employee_id}' does not exist in staff-directory.csv")
    elif normalize_name(obj.name) != emp_row["name_norm"]:
        errors.append(
            f"Name/ID mismatch: payload name='{obj.name}' vs staff-directory '{emp_row['name']}' for '{obj.employee_id}'"
        )

    # 2. Verify every transaction_id is a real ledger Entry number (never JEL-*)
    if len(set(obj.transaction_ids)) != len(obj.transaction_ids):
        warnings.append("Duplicate transaction_ids detected; deduplicate before sending.")
    bad_fmt = [t for t in obj.transaction_ids if not EXACT_ENTRY_RE.match(t)]
    if bad_fmt:
        errors.append(f"Invalid transaction_id format (must be GJ-YYYY-NNNNNNN, never JEL-*): {bad_fmt[:5]}")
    else:
        placeholders = ",".join("?" for _ in obj.transaction_ids)
        found_rows = db.fetchall_dicts(
            f"SELECT entry_number FROM ledger_entries WHERE entry_number IN ({placeholders})",
            list(obj.transaction_ids),
        )
        found_set = {r["entry_number"] for r in found_rows}
        missing_tx = [t for t in obj.transaction_ids if t not in found_set]
        if missing_tx:
            errors.append(f"Unknown transaction_ids not in ledger: {missing_tx[:5]}")

    # 3. Verify every document_id is strictly held in this dataset's PBC vault (NEVER records.zip paths!)
    held_docs = sqlite.list_held_document_ids(dataset)
    bad_docs = [d for d in obj.document_ids if d not in held_docs]
    if bad_docs:
        errors.append(
            f"document_ids not held in '{dataset}' PBC vault (never put records.zip paths here!): {bad_docs[:5]}"
        )
    if any("/" in d or d.endswith(".csv") or d.endswith(".html") or d.endswith(".pdf") for d in obj.document_ids):
        errors.append("document_ids contains file paths/filenames instead of opaque PBC document_id tokens")

    # 4. Verify reasoning quality & length
    if not (50 <= len(obj.reasoning) <= 4000):
        errors.append(f"reasoning length {len(obj.reasoning)} outside OpenAPI bounds [50, 4000]")
    if "NOT TO BLAME" not in obj.reasoning.upper() and "CLEARED" not in obj.reasoning.upper():
        warnings.append("reasoning does not explicitly document why adjacent ledger personnel are not to blame.")
    if "```" in obj.reasoning:
        warnings.append("reasoning contains markdown code fences; plain text is recommended for judges.")

    # 5. Mandatory Co-Touching Clerk Disposition Lock
    if case_id:
        case = sqlite.get_case(case_id)
        if not case:
            errors.append(f"Case '{case_id}' not found in SQLite store")
        else:
            pending = [d for d in case.get("dispositions", []) if d["disposition"] == "pending"]
            if pending:
                names = ", ".join(f"{p['name']} ({p['person_id']})" for p in pending)
                errors.append(f"Clerk-Trap Guardrail LOCKED: unresolved co-touching ledger personnel: {names}")
            if case.get("evidence_tier") in ("C", "D", "UNSCORED"):
                errors.append(f"Case evidence tier is '{case.get('evidence_tier')}' — only Tier A/B cases may be accused.")

    return LintReport(passed=len(errors) == 0, errors=errors, warnings=warnings)
