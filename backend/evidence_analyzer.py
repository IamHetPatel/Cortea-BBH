"""Cross-document Evidence Analyzer, Entity Link Graph Builder, and Guilty-vs-Innocent Evaluator."""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Any

from backend.dataset_loader import DatasetStore
from backend.pbc_client import AuditClueClient

RE_ACCT = re.compile(r"\bACCT-\d{6,16}\b")
RE_PID = re.compile(r"\bp-\d{4,6}\b")
RE_GJ = re.compile(r"\bGJ-\d{4}-\d{6,8}\b")

STREET_ABBREV = {
    "st": "street",
    "str": "street",
    "rd": "road",
    "ave": "avenue",
    "av": "avenue",
    "ln": "lane",
    "dr": "drive",
    "ct": "court",
    "pl": "place",
    "blvd": "boulevard",
    "ter": "terrace",
    "sq": "square",
    "pkwy": "parkway",
}


def _normalize_address(addr: str) -> str:
    tokens = re.sub(r"[^a-z0-9]+", " ", (addr or "").lower()).split()
    expanded = [STREET_ABBREV.get(t, t) for t in tokens]
    return " ".join(expanded).strip()


def extract_address_components(addr: str) -> dict[str, str]:
    """Parse street number, normalized street name, and city/postal key (survives OCR & formatting noise)."""
    raw = (addr or "").strip()
    parts = [p.strip() for p in re.split(r"[;,]", raw) if p.strip()]
    street_part = parts[0] if parts else raw
    city_part = parts[-1] if len(parts) >= 2 else ""

    m_num = re.match(r"^\s*(\d+[a-z]?)\b\s*(.*)$", street_part, re.I)
    street_num = m_num.group(1).lower() if m_num else ""
    street_name = _normalize_address(m_num.group(2) if m_num else street_part)
    city_norm = _normalize_address(city_part)
    postal_m = re.search(r"\b\d{4,6}\b", city_part)
    postal = postal_m.group(0) if postal_m else ""
    return {
        "raw": raw,
        "norm": _normalize_address(raw),
        "street_num": street_num,
        "street_name": street_name,
        "city": city_norm,
        "postal": postal,
    }


def score_address_match(addr_a: str, addr_b: str) -> dict[str, Any]:
    """Fellegi-Sunter-style weighted address comparison with per-field transparent match weights."""
    ca = extract_address_components(addr_a)
    cb = extract_address_components(addr_b)
    if not ca["norm"] or not cb["norm"]:
        return {"is_match": False, "weight": 0.0, "components": {}}

    weights: dict[str, float] = {}
    # Exact normalized match shortcut
    if ca["norm"] == cb["norm"]:
        return {
            "is_match": True,
            "weight": 11.5,
            "components": {"street_number": 5.0, "city_or_postal": 3.5, "street_name": 3.0},
        }

    # Field 1: Street number (strongest discriminator; survives OCR street-name typos)
    if ca["street_num"] and cb["street_num"]:
        weights["street_number"] = 5.0 if ca["street_num"] == cb["street_num"] else -4.0
    else:
        weights["street_number"] = 0.0

    # Field 2: City / postal code
    if ca["postal"] and cb["postal"]:
        weights["city_or_postal"] = 3.5 if ca["postal"] == cb["postal"] else -2.5
    elif ca["city"] and cb["city"]:
        city_sim = SequenceMatcher(None, ca["city"], cb["city"]).ratio()
        weights["city_or_postal"] = round(3.5 if city_sim >= 0.85 else (-2.0 if city_sim < 0.5 else 0.0), 2)
    else:
        weights["city_or_postal"] = 0.0

    # Field 3: Street name fuzzy similarity (handles "Stat1on St" vs "Station Street")
    if ca["street_name"] and cb["street_name"]:
        st_sim = SequenceMatcher(None, ca["street_name"], cb["street_name"]).ratio()
        weights["street_name"] = round(3.0 * st_sim if st_sim >= 0.72 else -1.5, 2)
    else:
        weights["street_name"] = 0.0

    total = round(sum(weights.values()), 2)
    # Require positive total >= 7.0 (e.g. matching street_num + city OR matching street_num + fuzzy street_name)
    return {"is_match": total >= 7.0, "weight": total, "components": weights}

RED_FLAG_RULES = [
    (
        "bank_notice",
        re.compile(
            r"\bbank_notice\b|supplier notified new bank details|\b202\d-\d{2}-\d{2},ACCT-\d+",
            re.I,
        ),
        "Supplier/payroll bank account changed via notice",
    ),
    (
        "duplicate_override",
        re.compile(r"\bdup_check,flagged,overridden\b|duplicate\s+check\s+result\s*[\n:]\s*overridden", re.I),
        "Duplicate check overridden (check if bank diverted!)",
    ),
    (
        "outside_workflow",
        re.compile(r"\bapproval\s+route,override\b|approved\s+as\s+p-\d+|outside\s+(?:the\s+)?workflow", re.I),
        "Approval outside workflow / override",
    ),
    (
        "manual_beneficiary_override",
        re.compile(r"Beneficiary account keyed manually by\s*[\n:]\s*(?!None\b)[^\n]+", re.I),
        "Beneficiary bank account keyed manually on payment run",
    ),
    (
        "release_hold",
        re.compile(r"\brelease_hold,awaiting shipment,released\b|billing\s+release\s+overridden\s+by\s*[\n:]\s*(?!None\b)", re.I),
        "Billing hold released without shipment",
    ),
    (
        "record_created",
        re.compile(r"\bpeople,record,-,created\b", re.I),
        "New employee record created in HR",
    ),
    (
        "no_stores_log",
        re.compile(r"goods\s*\n[^\n]+\nStores log entry[\s\S]{0,80}None recorded", re.I),
        "Goods receipt signed with NO stores log entry",
    ),
    (
        "rush_pressure",
        re.compile(r"Please prioritise|pay\s+today|quick\s+payment|delivered direct to the line", re.I),
        "Pressure to expedite payment / bypass stores",
    ),
    (
        "expired_contract",
        re.compile(r"TERM END\s*[\n|]\s*202[0-4]-", re.I),
        "Expired customer/supplier contract",
    ),
]


class EvidenceAnalyzer:
    """Builds cross-document links, automated smoking-gun cross-checks, per-person attribution, and entity graphs."""

    def __init__(self, store: DatasetStore, client: AuditClueClient):
        self.store = store
        self.client = client
        rows = self.store.fetchall(
            "SELECT person_id, employee_no, name, title, department, site FROM staff"
        )
        self._staff_by_pid = {
            r[0]: {
                "person_id": r[0],
                "employee_no": r[1],
                "name": r[2],
                "title": r[3],
                "department": r[4],
                "site": r[5],
            }
            for r in rows
        }
        self._staff_by_empno = {v["employee_no"]: v for v in self._staff_by_pid.values() if v["employee_no"]}
        self._rights_by_title: dict[str, set[str]] = defaultdict(set)
        for r in self.store.fetchall("SELECT title, right_name FROM access_rights"):
            if r[0] and r[1]:
                self._rights_by_title[r[0].lower()].add(r[1])
        self._disclosures_by_supplier: dict[str, list[dict[str, str]]] = defaultdict(list)
        self._disclosures_by_person: dict[str, list[dict[str, str]]] = defaultdict(list)
        for r in self.store.fetchall(
            "SELECT filed_on, employee_raw, person_id, supplier_name, supplier_id, nature FROM disclosures"
        ):
            rec = {
                "filed_on": r[0],
                "employee_raw": r[1],
                "person_id": r[2],
                "supplier": r[3],
                "supplier_id": r[4],
                "nature": r[5],
            }
            if r[3] and r[3] != "-":
                self._disclosures_by_supplier[r[3].lower()].append(rec)
            if r[2]:
                self._disclosures_by_person[r[2]].append(rec)

    def _extract_personnel_home_addresses(self, all_docs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Index normalized home addresses from all cached personnel_file-* documents."""
        addr_map: dict[str, dict[str, Any]] = {}
        for d in all_docs:
            fn = d["filename"]
            if not fn.startswith("personnel_file-"):
                continue
            txt = (d.get("parsed") or {}).get("text", "")
            m_addr = re.search(r"Home address\s*(?:\|\s*|\n\s*)([^\n|]+)", txt)
            m_pid = re.search(r"Person ID\s*(?:\|\s*|\n\s*)(p-\d+)", txt)
            if m_addr and m_pid:
                norm = _normalize_address(m_addr.group(1))
                pid = m_pid.group(1)
                staff = self._staff_by_pid.get(pid)
                if norm and staff:
                    addr_map[norm] = {**staff, "home_address": m_addr.group(1).strip(), "source_doc": d["document_id"]}
        return addr_map

    def _check_payee_setup_payroll_link(self, text: str) -> list[dict[str, Any]]:
        """Smoking gun #1: Check if payee_setup 'First payment: GJ-...' is another employee's Payroll entry!"""
        findings = []
        m_acct = re.search(r"Account\s*\n\s*(ACCT-\d+)", text)
        m_payee = re.search(r"Payee name as keyed\s*\n\s*([^\n]+)", text)
        m_first = re.search(r"First payment\s*\n\s*(GJ-\d{4}-\d+)", text)
        if m_acct and m_first:
            acct = m_acct.group(1)
            payee = m_payee.group(1).strip() if m_payee else ""
            first_tx = m_first.group(1)
            row = self.store.fetchone(
                "SELECT entry_id, posting_date::VARCHAR, source, doc_num, memo, ROUND(total_debit, 2) FROM entries WHERE entry_id = ?",
                [first_tx],
            )
            if row and row[2] == "Payroll":
                emp_m = re.search(r"employee\s+(\d+)", row[4] or "")
                emp = self._staff_by_empno.get(emp_m.group(1)) if emp_m else None
                if emp and emp["name"].lower() != payee.lower():
                    findings.append(
                        {
                            "code": "payroll_account_match",
                            "severity": "smoking_gun",
                            "label": f"BANK ACCOUNT MATCHES EMPLOYEE PAYROLL: {acct} -> {emp['name']} ({emp['person_id']}, #{emp['employee_no']})",
                            "detail": (
                                f"Payee setup for '{payee}' ({acct}) cites First payment {first_tx} ({row[1]}), "
                                f"which in the general ledger is {emp['name']}'s Payroll entry ({row[3]})!"
                            ),
                            "linked_person": emp,
                            "linked_tx": first_tx,
                        }
                    )
        return findings

    def _check_expense_receipt_delta(self, tx_id: str, docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Smoking gun #2: Compare claim_form Total claimed (net of no-receipt allowances) vs expense_receipt Totals!"""
        claim_total = None
        no_receipt_allowance = 0.0
        receipt_files = 0
        receipt_totals = []
        claimant = ""
        claimant_pid = ""
        for d in docs:
            fn = d["filename"]
            txt = (d.get("parsed") or {}).get("text", "")
            if fn.startswith("claim_form-"):
                mc = re.search(r"Total claimed\s*\|\s*USD\s*([\d,]+\.\d{2})", txt)
                if mc:
                    claim_total = float(mc.group(1).replace(",", ""))
                mp = re.search(r"Claimant\s*\|\s*([^\n|]+)", txt)
                if mp:
                    claimant = mp.group(1).strip()
                mpid = re.search(r"Person ID\s*\|\s*(p-\d+)", txt)
                if mpid:
                    claimant_pid = mpid.group(1).strip()
                # Subtract documented per-diem allowances that explicitly require no receipt
                for m_all in re.finditer(r"\|\s*([\d,]+\.\d{2})\s*\|\s*[^|\n]*no receipt required", txt, re.I):
                    no_receipt_allowance += float(m_all.group(1).replace(",", ""))
            elif fn.startswith("expense_receipt-"):
                receipt_files += 1
                vis = (d.get("parsed") or {}).get("vision_extraction") or {}
                if isinstance(vis, dict) and vis.get("total") is not None:
                    try:
                        receipt_totals.append(float(vis["total"]))
                        continue
                    except (TypeError, ValueError):
                        pass
                mr = re.findall(r"(?:Total|TOTAL|Amount\s+Due)\s*(?:\||:)?\s*(?:USD|\$)?\s*([\d,]+\.\d{2})", txt)
                if mr:
                    receipt_totals.append(float(mr[-1].replace(",", "")))

        if claim_total is None or receipt_files == 0:
            return []

        rcpt_sum = round(sum(receipt_totals), 2)
        expected_receipted = round(claim_total - no_receipt_allowance, 2)
        diff = round(expected_receipted - rcpt_sum, 2)

        # Avoid false positives when an OCR-only JPG receipt failed to extract a numeric total
        if len(receipt_totals) < receipt_files:
            if diff > 1.0:
                return [
                    {
                        "code": "receipt_needs_visual_review",
                        "severity": "medium",
                        "label": f"Visual receipt check needed: {len(receipt_totals)}/{receipt_files} receipts OCR-parsed (claimed ${claim_total:,.2f})",
                        "detail": (
                            f"Claimant {claimant} ({claimant_pid}) on {tx_id} has {receipt_files} receipt file(s), "
                            f"but {receipt_files - len(receipt_totals)} image receipt(s) did not OCR a 'Total' line. Inspect image directly before concluding."
                        ),
                    }
                ]
            return []

        if diff > 1.0:
            linked_person = self._staff_by_pid.get(claimant_pid) if claimant_pid else None
            return [
                {
                    "code": "receipt_overstatement",
                    "severity": "smoking_gun",
                    "label": f"INFLATED EXPENSE CLAIM: Claimed ${claim_total:,.2f} vs Receipt(s) ${rcpt_sum:,.2f} (+${diff:,.2f})",
                    "detail": (
                        f"Claimant {claimant} ({claimant_pid}) on {tx_id} claimed ${diff:,.2f} more than the "
                        f"supporting receipt total (${rcpt_sum:,.2f}; no-receipt allowance ${no_receipt_allowance:,.2f})."
                    ),
                    "linked_person": linked_person,
                }
            ]
        return []

    def _check_registry_staff_match(self, text: str) -> list[dict[str, Any]]:
        """Smoking gun #3: Check if company registry shareholder/member/director is a company employee!"""
        findings = []
        for s in self._staff_by_pid.values():
            if s["name"] and s["name"] in text:
                findings.append(
                    {
                        "code": "employee_owns_entity",
                        "severity": "smoking_gun",
                        "label": f"EMPLOYEE NAMED IN REGISTRY EXTRACT: {s['name']} ({s['person_id']}, {s['title']})",
                        "detail": f"Employee {s['name']} ({s['person_id']}) appears directly in the company registry extract!",
                        "linked_person": s,
                    }
                )
        return findings

    def _check_payee_address_mismatch(
        self,
        tx_id: str,
        docs: list[dict[str, Any]],
        home_addr_index: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Smoking gun #4: Detect supplier bank account address != corporate registered address or == employee home address!"""
        findings = []
        reg_entity = ""
        reg_addr = ""
        payee_records: list[dict[str, str]] = []

        for d in docs:
            fn = d["filename"]
            txt = (d.get("parsed") or {}).get("text", "")
            if fn.startswith("registry_extract-"):
                me = re.search(r"Entity\s*\n\s*([^\n]+)", txt)
                ma = re.search(r"Registered address\s*\n\s*([^\n]+)", txt)
                if me:
                    reg_entity = me.group(1).strip()
                if ma:
                    reg_addr = ma.group(1).strip()
            elif fn.startswith("payee_setup-") or fn.startswith("account_holder-"):
                ma_acct = re.search(r"Account\s*\n\s*(ACCT-\d+)", txt)
                ma_name = re.search(r"(?:Payee name as keyed|Account holder)\s*\n\s*([^\n]+)", txt)
                ma_addr = re.search(r"(?:Address as keyed|Holder address)\s*\n\s*([^\n]+)", txt)
                ma_src = re.search(r"Set up from\s*\n\s*([^\n]+)", txt)
                if ma_acct and ma_addr:
                    payee_records.append(
                        {
                            "doc_id": d["document_id"],
                            "filename": fn,
                            "acct": ma_acct.group(1).strip(),
                            "name": ma_name.group(1).strip() if ma_name else "",
                            "addr": ma_addr.group(1).strip(),
                            "setup_from": ma_src.group(1).strip() if ma_src else "",
                        }
                    )

        seen_keys: set[tuple[str, str]] = set()
        reg_norm = _normalize_address(reg_addr)

        for pr in payee_records:
            addr_norm = _normalize_address(pr["addr"])
            if not addr_norm or addr_norm == "none recorded":
                continue

            # 4a. Weighted Fellegi-Sunter match against all cached employee home addresses (survives OCR & St/Street!)
            matched_emp = None
            best_match_info: dict[str, Any] = {"is_match": False, "weight": 0.0, "components": {}}
            if addr_norm in home_addr_index:
                matched_emp = home_addr_index[addr_norm]
                best_match_info = {"is_match": True, "weight": 11.5, "components": {"street_number": 5.0, "city_or_postal": 3.5, "street_name": 3.0}}
            else:
                for emp_rec in home_addr_index.values():
                    sc = score_address_match(pr["addr"], emp_rec.get("home_address", ""))
                    if sc["is_match"] and sc["weight"] > best_match_info["weight"]:
                        best_match_info = sc
                        matched_emp = emp_rec

            if matched_emp and matched_emp["name"].lower() not in pr["name"].lower():
                entry_row = self.store.fetchone("SELECT source FROM entries WHERE entry_id = ?", [tx_id])
                src = entry_row[0] if entry_row else ""
                if src not in ("Payroll", "Expense Claims") or reg_addr:
                    key = ("home_match", pr["acct"])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        findings.append(
                            {
                                "code": "employee_home_address_match",
                                "severity": "smoking_gun",
                                "label": f"PAYEE BANK ADDRESS MATCHES EMPLOYEE HOME: {pr['acct']} -> {matched_emp['name']} ({matched_emp['person_id']}, match weight {best_match_info['weight']})",
                                "detail": (
                                    f"Account {pr['acct']} ('{pr['name']}', setup from '{pr['setup_from'] or 'file'}') uses address "
                                    f"'{pr['addr']}', matching {matched_emp['name']}'s personal home address ('{matched_emp.get('home_address', '')}') "
                                    f"in personnel_file-{matched_emp['person_id']} (weighted score {best_match_info['weight']}: {best_match_info['components']})."
                                ),
                                "linked_person": matched_emp,
                                "match_weight": best_match_info["weight"],
                                "match_components": best_match_info["components"],
                                "document_id": pr["doc_id"],
                                "filename": pr["filename"],
                            }
                        )

            # 4b. Check if AP supplier bank account address disagrees with its corporate registry_extract address!
            if reg_norm and not score_address_match(pr["addr"], reg_addr)["is_match"]:
                key = ("addr_mismatch", pr["acct"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    findings.append(
                        {
                            "code": "payee_address_mismatch",
                            "severity": "smoking_gun",
                            "label": f"HIJACKED/MISMATCHED PAYEE ADDRESS: {pr['acct']} ({pr['addr']}) != {reg_entity} registry ({reg_addr})",
                            "detail": (
                                f"Remittance account {pr['acct']} (keyed as '{pr['name']}', set up from '{pr['setup_from'] or 'unknown'}') "
                                f"lists address '{pr['addr']}', which disagrees with '{reg_entity}' registered address '{reg_addr}'."
                            ),
                            "document_id": pr["doc_id"],
                            "filename": pr["filename"],
                        }
                    )
        return findings

    def _check_manual_payment_account_override(self, text: str) -> list[dict[str, Any]]:
        """Smoking gun #5: Detect manually keyed beneficiary account on a payment run instruction!"""
        m = re.search(r"Beneficiary account keyed manually by\s*\n\s*([^\n]+)", text)
        if m and "none recorded" not in m.group(1).lower():
            who = m.group(1).strip()
            mpid = re.search(r"p-\d+", who)
            linked = self._staff_by_pid.get(mpid.group(0)) if mpid else None
            return [
                {
                    "code": "manual_payment_account_override",
                    "severity": "smoking_gun",
                    "label": f"BENEFICIARY ACCOUNT KEYED MANUALLY BY {who}",
                    "detail": f"Payment instruction shows beneficiary bank account was manually overridden by {who} instead of using supplier master.",
                    "linked_person": linked,
                }
            ]
        return []

    def analyze_document(self, doc: dict[str, Any]) -> dict[str, Any]:
        parsed = doc.get("parsed") or {}
        text = parsed.get("text", "")
        fn = doc["filename"]
        flags = []
        for code, pat, label in RED_FLAG_RULES:
            matches = pat.findall(text)
            if matches:
                flags.append(
                    {
                        "code": code,
                        "severity": "high",
                        "label": label,
                        "matches": list(dict.fromkeys(str(m) for m in matches))[:5],
                    }
                )

        if fn.startswith("payee_setup-"):
            flags.extend(self._check_payee_setup_payroll_link(text))
        if fn.startswith("registry_extract-"):
            flags.extend(self._check_registry_staff_match(text))
        if fn.startswith("payment_instruction-"):
            flags.extend(self._check_manual_payment_account_override(text))

        accts = sorted(set(RE_ACCT.findall(text)))
        pids = sorted(set(RE_PID.findall(text)))
        gjs = sorted(set(RE_GJ.findall(text)))
        return {
            "document_id": doc["document_id"],
            "filename": fn,
            "content_type": doc["content_type"],
            "transaction_ids": doc.get("transaction_ids", []),
            "accounts": accts,
            "person_ids": pids,
            "entry_ids": gjs,
            "red_flags": flags,
            "text_preview": text[:600],
        }

    def evaluate_transaction_traps(self, tx_id: str, tx_docs: list[dict[str, Any]]) -> list[dict[str, str]]:
        """Guilty-vs-Innocent Look-Alike Trap Analyzer: flags mitigating evidence to prevent false accusations!"""
        traps: list[dict[str, str]] = []
        detail = self.store.get_entry_detail(tx_id)
        if not detail:
            return traps
        entry = detail["entry"]
        doa = detail["doa_check"]

        if detail["disclosures"]:
            d = detail["disclosures"][0]
            traps.append(
                {
                    "type": "lookalike_warning",
                    "code": "disclosed_related_party",
                    "label": f"Disclosed related party ({d['employee']} -> {d['supplier']})",
                    "detail": f"Conflict of interest was formally disclosed on {d['filed_on']} ({d['nature']}). Verify whether pricing/delivery is actually fraudulent before accusing.",
                }
            )
        if doa["self_approved"] and doa["active_delegations"]:
            dl = doa["active_delegations"][0]
            traps.append(
                {
                    "type": "lookalike_warning",
                    "code": "valid_delegation_active",
                    "label": f"Covered by active written delegation ({dl['valid_from']} to {dl['valid_to']})",
                    "detail": f"Approver held written delegation from {dl['from']} ({dl['scope']}). Self-approval alone is NOT proof of fraud without personal financial gain!",
                }
            )

        for d in tx_docs:
            fn = d["filename"]
            txt = (d.get("parsed") or {}).get("text", "")
            if fn.startswith("personnel_file-") and any(k in txt.lower() for k in ("severance", "rehire", "leave of absence")):
                traps.append(
                    {
                        "type": "lookalike_warning",
                        "code": "legit_hr_action",
                        "label": "Documented HR action on personnel file (severance / rehire)",
                        "detail": "Personnel file records an authorized HR severance or rehire event — check HR approval reference before suspecting ghost payroll.",
                    }
                )
            if fn.startswith("claim_form-") and "no receipt required" in txt.lower():
                traps.append(
                    {
                        "type": "lookalike_warning",
                        "code": "per_diem_allowance",
                        "label": "Contains travel per-diem allowance (no receipt required)",
                        "detail": "Round-dollar daily travel allowances do not require receipts under policy; compare receipts only against receipted lines.",
                    }
                )
        return traps

    def compute_person_attribution(
        self,
        entry_detail: dict[str, Any],
        docs: list[dict[str, Any]],
        smoking_guns: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Per-person forensic attribution separating Benefit + Knowledge + Opportunity vs. Keyer-Only clerks."""
        entry = entry_detail["entry"]
        doa = entry_detail["doa_check"]
        people: dict[str, dict[str, Any]] = {}

        def ensure_person(pid: str, ledger_role: str = "") -> dict[str, Any] | None:
            if not pid or pid not in self._staff_by_pid:
                return None
            if pid not in people:
                st = self._staff_by_pid[pid]
                people[pid] = {
                    "person_id": pid,
                    "employee_no": st["employee_no"],
                    "name": st["name"],
                    "title": st["title"],
                    "department": st["department"],
                    "ledger_roles": [],
                    "benefit": [],
                    "knowledge": [],
                    "opportunity": [],
                    "doc_types_implicating": set(),
                }
            if ledger_role and ledger_role not in people[pid]["ledger_roles"]:
                people[pid]["ledger_roles"].append(ledger_role)
            return people[pid]

        if entry.get("preparer_id"):
            p = ensure_person(entry["preparer_id"], "Preparer")
            if p and doa.get("self_approved") and not doa.get("active_delegations"):
                p["knowledge"].append("Prepared and self-approved entry outside any active written delegation")
                p["opportunity"].append("Bypassed workflow approval segregation")
                p["doc_types_implicating"].add("ledger_doa")
        if entry.get("approver_id"):
            p = ensure_person(entry["approver_id"], "Approver")
            if p and doa.get("over_limit") and not doa.get("active_delegations"):
                p["opportunity"].append("Approved amount exceeding role authority limit without delegation")

        # 1. Attribute smoking guns directly to Benefit
        for sg in smoking_guns:
            lp = sg.get("linked_person")
            if lp and lp.get("person_id"):
                p = ensure_person(lp["person_id"])
                if p:
                    p["benefit"].append(sg["label"])
                    p["doc_types_implicating"].add(sg.get("code", "smoking_gun"))

        # 2. Attribute document-level instigation/knowledge actions
        for d in docs:
            fn = d["filename"]
            txt = (d.get("parsed") or {}).get("text", "")
            doc_prefix = fn.split("-")[0]

            for pid in set(RE_PID.findall(txt)):
                ensure_person(pid)

            # Change history: bank_notice, record creation, approval override, vendor onboarding request
            if fn.startswith("entry_change_history-"):
                for m in re.finditer(r"[^\n]*\((p-\d+)\)[^\n]*(bank_notice|people,record,-,created|approval route,override|created at request of (p-\d+))", txt, re.I):
                    actor = m.group(3) or m.group(1)
                    action = m.group(2).lower()
                    p = ensure_person(actor)
                    if not p:
                        continue
                    if "bank_notice" in action:
                        p["knowledge"].append("Filed supplier bank detail change notice (bank_notice)")
                        p["benefit"].append("Redirected supplier remittance bank account")
                        p["doc_types_implicating"].add("change_history")
                    elif "people,record,-,created" in action:
                        p["knowledge"].append("Created new employee record in HR system")
                        p["doc_types_implicating"].add("change_history")
                    elif "approval route,override" in action:
                        p["knowledge"].append("Overrode journal approval route outside normal workflow")
                        p["doc_types_implicating"].add("change_history")
                    elif "created at request of" in action:
                        p["knowledge"].append("Requested onboarding of this supplier")
                        p["doc_types_implicating"].add("change_history")

            # Goods receipt signed with NO stores log entry
            if fn.startswith("goods_receipt-") and "Stores log entry" in txt and "None recorded" in txt:
                m_gr = re.search(r"\bgoods\s*\n\s*([^\n]+?)\s*\((p-\d+)\)", txt, re.I)
                if m_gr:
                    p = ensure_person(m_gr.group(2))
                    if p:
                        p["knowledge"].append("Personally signed goods receipt with no warehouse stores log entry")
                        p["doc_types_implicating"].add("goods_receipt")

            # Correspondence rush pressure or verbatim-grounded Gemini suspicious signals
            if fn.startswith("entry_correspondence-"):
                ai = (d.get("parsed") or {}).get("ai_analysis") or {}
                for sig in ai.get("suspicious_signals") or []:
                    for pid in sig.get("person_ids") or []:
                        p = ensure_person(pid)
                        if p:
                            p["knowledge"].append(f"{sig.get('label', 'Suspicious correspondence')}: “{sig.get('quote', '')[:90]}”")
                            p["doc_types_implicating"].add("correspondence")
                # Deterministic fallback if AI hasn't been run yet on this email
                if not ai:
                    for m_em in re.finditer(r"([A-Z][a-z]+ [A-Z]\. [A-Z][a-z]+)\s*\((p-\d+)\)\s*202\d-[^\n]+\n[^\n]+\n[^\n]+\n([^\n]+)", txt):
                        body = m_em.group(3)
                        if re.search(r"prioritise|pay today|quick payment|delivered direct to the line|signed the receipts myself", body, re.I):
                            p = ensure_person(m_em.group(2))
                            if p:
                                p["knowledge"].append(f"Sent email pressuring payment or bypassing stores: “{body[:90]}”")
                                p["doc_types_implicating"].add("correspondence")

            # Expense claimant
            if fn.startswith("claim_form-"):
                mpid = re.search(r"Person ID\s*\|\s*(p-\d+)", txt)
                if mpid and any(sg.get("code") == "receipt_overstatement" for sg in smoking_guns):
                    p = ensure_person(mpid.group(1))
                    if p:
                        p["knowledge"].append("Submitted expense claim exceeding supporting receipt total")
                        p["doc_types_implicating"].add("claim_form")

            # Populate Opportunity from ERP access rights
            for pid, prec in people.items():
                rights = self._rights_by_title.get(prec["title"].lower(), set())
                if rights and not prec["opportunity"]:
                    relevant = sorted(
                        rights.intersection(
                            {
                                "file supplier bank notice",
                                "create employee record",
                                "edit payroll bank details",
                                "set journal approval outside workflow",
                                "accept goods and services",
                                "request supplier onboarding",
                                "edit payment bank details",
                                "release billing hold",
                                "override duplicate check",
                            }
                        )
                    )
                    if relevant:
                        prec["opportunity"].append(f"Role holds system rights: {', '.join(relevant[:3])}")

        # 3. Compute final transparent attribution classification for every involved person
        CLERK_TITLES = ("accounts payable specialist", "accounts receivable specialist", "accounts payable supervisor")
        results = []
        for pid, p in people.items():
            has_benefit = len(p["benefit"]) > 0
            has_knowledge = len(p["knowledge"]) > 0
            indep_docs = len(p["doc_types_implicating"])
            is_clerk = any(ct in p["title"].lower() for ct in CLERK_TITLES)

            # Log-likelihood style transparent point breakdown
            score = (
                (50 if has_benefit else 0)
                + (35 if has_knowledge else 0)
                + min(15, indep_docs * 5)
            )
            if has_benefit and has_knowledge:
                classification = "strong_suspect"
                label = "Strong Suspect (Benefit + Knowledge)"
            elif has_benefit or (has_knowledge and indep_docs >= 2):
                classification = "suspect"
                label = "Suspect — Verify Supporting Documents"
            elif has_knowledge:
                classification = "investigate"
                label = "Investigate Further (No Proven Gain Yet)"
            elif is_clerk or p["ledger_roles"]:
                classification = "keyer_only"
                label = "Keyer Only — Likely Innocent"
            else:
                classification = "referenced"
                label = "Referenced in Records"

            results.append(
                {
                    "person_id": pid,
                    "employee_no": p["employee_no"],
                    "name": p["name"],
                    "title": p["title"],
                    "department": p["department"],
                    "ledger_roles": p["ledger_roles"],
                    "classification": classification,
                    "classification_label": label,
                    "attribution_score": score,
                    "independent_doc_types": indep_docs,
                    "benefit": list(dict.fromkeys(p["benefit"])),
                    "knowledge": list(dict.fromkeys(p["knowledge"])),
                    "opportunity": list(dict.fromkeys(p["opportunity"])),
                }
            )

        results.sort(key=lambda x: (-x["attribution_score"], x["name"]))
        return results

    def build_evidence_graph(self, tx_filter: list[str] | None = None) -> dict[str, Any]:
        """Build an interactive entity-link graph across all cached PBC docs + related ledger entries."""
        all_cached = self.client.get_all_cached_documents()
        home_addr_index = self._extract_personnel_home_addresses(all_cached)
        docs = self.client.get_documents_for_transactions(tx_filter) if tx_filter else all_cached

        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        edge_set: set[tuple[str, str, str]] = set()
        acct_to_entities: dict[str, set[str]] = defaultdict(set)
        doc_analyses = []
        smoking_guns: list[dict[str, Any]] = []
        docs_by_tx: dict[str, list[dict[str, Any]]] = defaultdict(list)

        def add_node(nid: str, ntype: str, label: str, meta: dict[str, Any] | None = None) -> None:
            if nid not in nodes:
                nodes[nid] = {"id": nid, "type": ntype, "label": label, "meta": meta or {}}

        def add_edge(src: str, dst: str, rel: str, risk: str = "normal") -> None:
            key = (src, dst, rel)
            if key not in edge_set and src != dst:
                edge_set.add(key)
                edges.append({"source": src, "target": dst, "relation": rel, "risk": risk})

        for doc in docs:
            for tx in doc.get("transaction_ids", []):
                docs_by_tx[tx].append(doc)
            info = self.analyze_document(doc)
            doc_analyses.append(info)
            doc_nid = f"doc:{doc['document_id']}"
            add_node(
                doc_nid,
                "document",
                doc["filename"],
                {
                    "document_id": doc["document_id"],
                    "content_type": doc["content_type"],
                    "red_flags": info["red_flags"],
                    "transaction_ids": doc.get("transaction_ids", []),
                },
            )
            for fl in info["red_flags"]:
                if fl.get("severity") == "smoking_gun":
                    smoking_guns.append(
                        {
                            "document_id": doc["document_id"],
                            "filename": doc["filename"],
                            "transaction_ids": doc.get("transaction_ids", []),
                            **fl,
                        }
                    )
                    if fl.get("linked_person"):
                        lp = fl["linked_person"]
                        p_nid = f"person:{lp['person_id']}"
                        add_node(
                            p_nid,
                            "person",
                            f"{lp['name']} ({lp['title']})",
                            {**lp, "disclosures": self._disclosures_by_person.get(lp["person_id"], [])},
                        )
                        add_edge(p_nid, doc_nid, fl["code"], risk="critical")

            for tx in doc.get("transaction_ids", []):
                tx_nid = f"tx:{tx}"
                if tx_nid not in nodes:
                    row = self.store.fetchone(
                        "SELECT posting_date::VARCHAR, source, doc_num, memo, ROUND(total_debit, 2), preparer, preparer_id, approver, approver_id FROM entries WHERE entry_id = ?",
                        [tx],
                    )
                    if row:
                        add_node(
                            tx_nid,
                            "transaction",
                            f"{tx} (${row[4]:,.2f})",
                            {
                                "entry_id": tx,
                                "date": row[0],
                                "source": row[1],
                                "doc_num": row[2],
                                "memo": row[3],
                                "amount": row[4],
                                "preparer": row[5],
                                "approver": row[7],
                            },
                        )
                        if row[6] and row[6] in self._staff_by_pid:
                            p_nid = f"person:{row[6]}"
                            s = self._staff_by_pid[row[6]]
                            add_node(
                                p_nid,
                                "person",
                                f"{s['name']} ({s['title']})",
                                {**s, "disclosures": self._disclosures_by_person.get(row[6], [])},
                            )
                            add_edge(p_nid, tx_nid, "prepared")
                        if row[8] and row[8] in self._staff_by_pid:
                            p_nid = f"person:{row[8]}"
                            s = self._staff_by_pid[row[8]]
                            add_node(
                                p_nid,
                                "person",
                                f"{s['name']} ({s['title']})",
                                {**s, "disclosures": self._disclosures_by_person.get(row[8], [])},
                            )
                            rel = "self_approved" if row[8] == row[6] else "approved"
                            add_edge(p_nid, tx_nid, rel, risk="high" if rel == "self_approved" else "normal")
                add_edge(tx_nid, doc_nid, "evidenced_by")

            for pid in info["person_ids"]:
                if pid in self._staff_by_pid:
                    p_nid = f"person:{pid}"
                    s = self._staff_by_pid[pid]
                    add_node(
                        p_nid,
                        "person",
                        f"{s['name']} ({s['title']})",
                        {**s, "disclosures": self._disclosures_by_person.get(pid, [])},
                    )
                    add_edge(p_nid, doc_nid, "named_in", risk="high" if info["red_flags"] else "normal")

            for acct in info["accounts"]:
                a_nid = f"bank:{acct}"
                add_node(a_nid, "bank_account", acct, {"account": acct})
                add_edge(doc_nid, a_nid, "references_account")
                for pid in info["person_ids"]:
                    acct_to_entities[acct].add(f"person:{pid}")

        # Run cross-doc tx-level checks (expense receipt delta + payee address / employee home address mismatch)
        for tx_id, tx_docs in docs_by_tx.items():
            for sg in self._check_expense_receipt_delta(tx_id, tx_docs):
                if sg.get("severity") == "smoking_gun":
                    smoking_guns.append({"transaction_ids": [tx_id], **sg})
            for sg in self._check_payee_address_mismatch(tx_id, tx_docs, home_addr_index):
                smoking_guns.append({"transaction_ids": [tx_id], **sg})
                if sg.get("linked_person") and sg.get("document_id"):
                    lp = sg["linked_person"]
                    p_nid = f"person:{lp['person_id']}"
                    add_node(
                        p_nid,
                        "person",
                        f"{lp['name']} ({lp['title']})",
                        {**lp, "disclosures": self._disclosures_by_person.get(lp["person_id"], [])},
                    )
                    add_edge(p_nid, f"doc:{sg['document_id']}", sg["code"], risk="critical")

        # Deduplicate smoking guns by (code, label)
        uniq_sgs = []
        seen_sg: set[tuple[str, str]] = set()
        for sg in smoking_guns:
            k = (sg.get("code", ""), sg.get("label", ""))
            if k not in seen_sg:
                seen_sg.add(k)
                uniq_sgs.append(sg)

        shared_accounts = []
        for acct, ent_set in acct_to_entities.items():
            if 2 <= len(ent_set) <= 6:
                nodes[f"bank:{acct}"]["meta"]["shared"] = True
                shared_accounts.append({"account": acct, "linked_entities": sorted(ent_set)})

        return {
            "nodes": list(nodes.values()),
            "edges": edges,
            "shared_accounts": shared_accounts,
            "smoking_guns": uniq_sgs,
            "document_analyses": doc_analyses,
        }

    def draft_accusation_reasoning(
        self,
        *,
        person_id: str,
        transaction_ids: list[str],
        document_ids: list[str],
    ) -> dict[str, Any]:
        """Auto-draft an evidence-backed, judge-ready accusation narrative from ledger entries and cached PBC smoking guns."""
        staff = self._staff_by_pid.get(person_id, {})
        name = staff.get("name", person_id)
        title = staff.get("title", "Employee")
        dept = staff.get("department", "")
        emp_no = staff.get("employee_no", "")

        tx_rows = []
        total_amt = 0.0
        if transaction_ids:
            placeholders = ",".join("?" for _ in transaction_ids)
            tx_rows = self.store.fetchall(
                f"SELECT entry_id, posting_date::VARCHAR, source, doc_num, memo, ROUND(total_debit, 2) FROM entries WHERE entry_id IN ({placeholders}) ORDER BY posting_date",
                transaction_ids,
            )
            total_amt = round(sum(r[5] for r in tx_rows), 2)

        graph = self.build_evidence_graph(tx_filter=transaction_ids) if transaction_ids else {"smoking_guns": [], "document_analyses": []}
        sgs = graph.get("smoking_guns", [])
        docs_by_id = {d["document_id"]: d for d in graph.get("document_analyses", [])}
        cited_docs = [docs_by_id[did] for did in document_ids if did in docs_by_id]

        parts = [
            f"{name} ({person_id}, #{emp_no}, {title}, {dept}) is implicated across {len(tx_rows)} cited ledger entry(ies) totaling ${total_amt:,.2f}."
        ]
        if sgs:
            parts.append("Key forensic smoking guns:")
            for sg in sgs[:5]:
                parts.append(f"- {sg['label']}: {sg['detail']}")
        else:
            flags = []
            for d in cited_docs:
                for f in d.get("red_flags", []):
                    flags.append(f"{d['filename']}: {f['label']}")
            if flags:
                parts.append("Key documentary red flags: " + "; ".join(list(dict.fromkeys(flags))[:5]) + ".")

        if tx_rows:
            sample = ", ".join(f"{r[0]} ({r[1]}, ${r[5]:,.2f})" for r in tx_rows[:5])
            parts.append(f"Sample cited entries: {sample}" + (f" (+{len(tx_rows) - 5} more)." if len(tx_rows) > 5 else "."))

        if cited_docs:
            doc_list = ", ".join(f"{d['filename']} ({d['document_id']})" for d in cited_docs[:6])
            parts.append(f"Supporting PBC records: {doc_list}.")

        return {
            "name": name,
            "employee_id": person_id,
            "total_amount": total_amt,
            "smoking_gun_count": len(sgs),
            "reasoning": "\n".join(parts),
        }
