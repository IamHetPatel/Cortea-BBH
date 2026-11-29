"""Cross-document Evidence Analyzer, Entity Link Graph Builder, and Guilty-vs-Innocent Evaluator."""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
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

# Generic payment-pressure / first-person self-receipt language (no dataset-specific wording).
PRESSURE_OR_SELF_RECEIPT_RE = re.compile(
    r"\bpay(?:ment)?\s+(?:it\s+)?(?:today|now|immediately|urgently)\b"
    r"|\b(?:quick|urgent|immediate|rush(?:ed)?|same[- ]day)\s+payment\b"
    r"|\b(?:I|we)\s+(?:have\s+)?(?:personally\s+)?(?:signed|accepted|signed\s+off)\b[^\n]{0,40}\b(?:receipts?|goods|deliver\w*)\b"
    r"|\b(?:I|we)\s+(?:have\s+)?(?:received|took\s+delivery)\b[^\n]{0,40}\b(?:myself|personally)\b",
    re.I,
)
# Routine payment-run / status queries that an AI reader may over-flag as "pressure".
ROUTINE_PAYMENT_QUERY_RE = re.compile(r"\bprioriti[sz]e\b|\bnext\s+(?:payment\s+)?run\b|\bwhich\s+run\b|\bpayment\s+status\b", re.I)
# Generic staged / milestone billing language plus a completion statement (used only to raise a look-alike warning).
STAGE_BILLING_RE = re.compile(
    r"\b(?:stage|milestone|instal?ments?|phase|tranche)s?\b[^\n]{0,120}\b(?:bill|invoic|pay)\w*"
    r"|\b(?:bill|invoic|pay)\w*\b[^\n]{0,120}\b(?:stage|milestone|instal?ment|phase|tranche)s?\b",
    re.I,
)
STAGE_COMPLETION_RE = re.compile(r"\b(?:complete[ds]?|completed|finished|signed[- ]off|accepted)\b", re.I)
ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# Smoking-gun codes that prove money reached the linked person (or an account/address/company tied to them).
BENEFIT_SG_CODES = frozenset(
    {"payroll_account_match", "employee_home_address_match", "employee_owns_entity", "receipt_overstatement"}
)
# Smoking-gun codes proving a destination account does not belong to the legitimate payee.
ACCOUNT_OWNERSHIP_FAIL_CODES = frozenset({"payee_address_mismatch", "employee_home_address_match", "payroll_account_match"})


def _doc_type(filename: str) -> str:
    return (filename or "").split("-", 1)[0].lower()


def _parse_contract_term_ends(text: str) -> list[str]:
    """Extract ISO 'Term end' dates from a contract file (pipe-table or one-label-per-line layouts)."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    ends: list[str] = []
    for i, ln in enumerate(lines):
        cells = [c.strip() for c in ln.split("|")]
        if len(cells) > 1:
            norm = [c.lower() for c in cells]
            if "term end" not in norm:
                continue
            k = norm.index("term end")
            for row in lines[i + 1 :]:
                rc = [c.strip() for c in row.split("|")]
                if len(rc) != len(cells):
                    break
                if ISO_DATE_RE.fullmatch(rc[k]):
                    ends.append(rc[k])
        elif ln.lower() == "term end":
            def _is_label(s: str) -> bool:
                return bool(re.fullmatch(r"[A-Za-z][A-Za-z ]*", s)) and s.upper() == s

            start, end = i, i
            while start > 0 and _is_label(lines[start - 1]):
                start -= 1
            while end + 1 < len(lines) and _is_label(lines[end + 1]):
                end += 1
            n, k = end - start + 1, i - start
            if end + 1 + k < len(lines) and ISO_DATE_RE.fullmatch(lines[end + 1 + k]):
                ends.append(lines[end + 1 + k])
    return ends


RED_FLAG_RULES = [
    (
        "bank_notice",
        re.compile(
            r"\bbank_notice\b|\b\d{4}-\d{2}-\d{2},ACCT-\d+",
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
        PRESSURE_OR_SELF_RECEIPT_RE,
        "Pressure to expedite payment / self-signed receipt",
    ),
    # Contract expiry is checked against the entry posting date in analyze_document (no fixed fiscal year).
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
                            "account": acct,
                        }
                    )
        return findings

    def _engine_double_read_totals(self, document_id: str) -> list[float]:
        """Totals the proof engine kept for this document after reading it twice (digits had to agree)."""
        path = Path(self.store.ds_dir) / "engine.sqlite"
        if not document_id or not path.exists():
            return []
        try:
            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                rows = con.execute(
                    "SELECT f.value FROM doc_field f JOIN document d USING (document_id)"
                    " WHERE f.document_id = ? AND LOWER(f.label) LIKE '%total%'",
                    (document_id,),
                ).fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            return []
        out = []
        for (value,) in rows:
            m = re.search(r"([\d,]+\.\d{2})", str(value or ""))
            if m:
                out.append(float(m.group(1).replace(",", "")))
        return out

    def _receipt_total(self, doc: dict[str, Any], txt: str) -> float | None:
        """A receipt total the claim check may rely on, or None (then the check asks for a visual review).

        A receipt with its own text layer (HTML, text PDF) is read by the regex. A scan or photo is read by a single
        Gemini or OCR pass, which can misread a digit, so its total counts only when an independent second reading
        agrees: the proof engine's double reading of the same document.
        """
        parsed = doc.get("parsed") or {}
        regex_totals = re.findall(r"(?:Total|TOTAL|Amount\s+Due)\s*(?:\||:)?\s*(?:USD|\$)?\s*([\d,]+\.\d{2})", txt)
        text_total = float(regex_totals[-1].replace(",", "")) if regex_totals else None
        vis = parsed.get("vision_extraction") if isinstance(parsed.get("vision_extraction"), dict) else {}
        try:
            vis_total = float(vis["total"]) if vis.get("total") is not None else None
        except (TypeError, ValueError):
            vis_total = None
        single_pass = bool(parsed.get("ocr_used") or parsed.get("ocr_engine") or vis_total is not None
                           or parsed.get("kind") == "image")
        if not single_pass:
            return text_total
        candidate = vis_total if vis_total is not None else text_total
        if candidate is None:
            return None
        second = self._engine_double_read_totals(doc.get("document_id", ""))
        return candidate if any(abs(candidate - t) <= 0.01 for t in second) else None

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
                total = self._receipt_total(d, txt)
                if total is not None:
                    receipt_totals.append(total)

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
            claim_doc = next((d for d in docs if d["filename"].startswith("claim_form-")), None)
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
                    # Two independent documents disagree: the claim form vs. the receipt(s).
                    "evidence_doc_types": ["claim_form", "expense_receipt"],
                    "document_id": (claim_doc or {}).get("document_id"),
                    "filename": (claim_doc or {}).get("filename"),
                    "matched_values": [
                        f"{claim_total:,.2f}",
                        f"{claim_total:.2f}",
                        *[f"{rt:,.2f}" for rt in receipt_totals],
                        *[f"{rt:.2f}" for rt in receipt_totals],
                    ],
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
                me = re.search(r"Entity\s*(?:\|\s*|\n\s*)([^\n|]+)", txt)
                ma = re.search(r"Registered address\s*(?:\|\s*|\n\s*)([^\n|]+)", txt)
                if me:
                    reg_entity = me.group(1).strip()
                if ma:
                    reg_addr = ma.group(1).strip()
            elif fn.startswith("payee_setup-") or fn.startswith("account_holder-"):
                ma_acct = re.search(r"Account\s*\n\s*(ACCT-\d+)", txt)
                ma_name = re.search(r"(?:Payee name as keyed|Account holder)\s*\n\s*([^\n]+)", txt)
                ma_addr = re.search(r"(?:Address as keyed|Holder address)\s*\n\s*([^\n]+)", txt)
                ma_src = re.search(r"Set up from\s*\n\s*([^\n]+)", txt)
                ma_ent = re.search(r"Account entered on that payment by\s*\n\s*([^\n]+)", txt)
                if ma_acct and ma_addr:
                    ent_raw = ma_ent.group(1).strip() if ma_ent else ""
                    ent_pid_m = re.search(r"p-\d+", ent_raw) if "none recorded" not in ent_raw.lower() else None
                    payee_records.append(
                        {
                            "doc_id": d["document_id"],
                            "filename": fn,
                            "acct": ma_acct.group(1).strip(),
                            "name": ma_name.group(1).strip() if ma_name else "",
                            "addr": ma_addr.group(1).strip(),
                            "setup_from": ma_src.group(1).strip() if ma_src else "",
                            "entered_by_pid": ent_pid_m.group(0) if ent_pid_m else "",
                            "entered_by_raw": ent_raw,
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
                                "account": pr["acct"],
                                "evidence_doc_types": [_doc_type(pr["filename"]), "personnel_file"],
                                "matched_values": [v for v in (pr["addr"], matched_emp.get("home_address", ""), pr["acct"]) if v],
                            }
                        )

            # 4b. Check if payee bank account address disagrees with its corporate registry_extract address!
            if reg_norm and not score_address_match(pr["addr"], reg_addr)["is_match"]:
                key = ("addr_mismatch", pr["acct"])
                if key not in seen_keys:
                    seen_keys.add(key)
                    entered_emp = self._staff_by_pid.get(pr.get("entered_by_pid", "")) if pr.get("entered_by_pid") else None
                    entered_note = f" Account manually entered by {pr['entered_by_raw']}." if entered_emp else ""
                    finding: dict[str, Any] = {
                        "code": "payee_address_mismatch",
                        "severity": "smoking_gun",
                        "label": f"HIJACKED/MISMATCHED PAYEE ADDRESS: {pr['acct']} ({pr['addr']}) != {reg_entity} registry ({reg_addr})",
                        "detail": (
                            f"Remittance account {pr['acct']} (keyed as '{pr['name']}', set up from '{pr['setup_from'] or 'unknown'}') "
                            f"lists address '{pr['addr']}', which disagrees with '{reg_entity}' registered address '{reg_addr}'.{entered_note}"
                        ),
                        "document_id": pr["doc_id"],
                        "filename": pr["filename"],
                        "account": pr["acct"],
                        "evidence_doc_types": [_doc_type(pr["filename"]), "registry_extract"],
                        "matched_values": [v for v in (pr["addr"], reg_addr, pr["acct"]) if v],
                    }
                    if entered_emp:
                        # The clerk who KEYED the account is recorded as the keyer only. Keying is an execution step
                        # (Opportunity), never proof that the money reached them, so it is NOT `linked_person`.
                        finding["keyed_by"] = entered_emp
                    findings.append(finding)
        return findings

    def _check_spoofed_approval_override(self, fn: str, text: str) -> list[dict[str, Any]]:
        """Smoking gun #6: Detect out-of-workflow journal approval override or spoofed 'approved as <other>'!"""
        findings = []
        if fn.startswith("entry_change_history-"):
            for m in re.finditer(
                r"([^\n,]+?\((p-\d+)\)),([^,\n]+),manual_journals,approval,[^,\n]*,approved as (p-\d+)",
                text,
                re.I,
            ):
                actor_raw, actor_pid, tx_ref, spoofed_pid = m.group(1).strip(), m.group(2), m.group(3).strip(), m.group(4)
                actor_emp = self._staff_by_pid.get(actor_pid)
                spoofed_emp = self._staff_by_pid.get(spoofed_pid)
                spoofed_lbl = f"{spoofed_emp['name']} ({spoofed_pid})" if spoofed_emp else spoofed_pid
                if actor_pid != spoofed_pid:
                    findings.append(
                        {
                            "code": "spoofed_approval_override",
                            "severity": "smoking_gun",
                            "label": f"SPOOFED MANAGER APPROVAL OUTSIDE WORKFLOW: {actor_raw} approved {tx_ref} as {spoofed_lbl}",
                            "detail": (
                                f"Change history proves {actor_raw} overrode workflow approval on {tx_ref} "
                                f"and recorded approval under another person's identity ({spoofed_lbl})."
                            ),
                            "linked_person": actor_emp,
                        }
                    )
        elif fn.startswith("journal_voucher-"):
            if re.search(r"Approval route\s*[,|:]\s*override", text, re.I):
                m_rec = re.search(r"Approval recorded by\s*[,|:]\s*([^\n,|]+?\((p-\d+)\))", text, re.I)
                m_app = re.search(r"Approved by\s*[,|:]\s*([^\n,|]+?\((p-\d+)\))", text, re.I)
                if m_rec and m_app and m_rec.group(2) != m_app.group(2):
                    actor_emp = self._staff_by_pid.get(m_rec.group(2))
                    findings.append(
                        {
                            "code": "spoofed_approval_override",
                            "severity": "smoking_gun",
                            "label": f"WORKFLOW APPROVAL OVERRIDE: {m_rec.group(1).strip()} recorded override approval as {m_app.group(1).strip()}",
                            "detail": (
                                f"Journal voucher shows Approval route = override with Approval recorded by "
                                f"{m_rec.group(1).strip()} under Approver {m_app.group(1).strip()}."
                            ),
                            "linked_person": actor_emp,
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
                    # Keyer only (Opportunity) — not proof of personal benefit.
                    "keyed_by": linked,
                }
            ]
        return []

    def _check_contract_expired(self, doc: dict[str, Any], text: str) -> list[dict[str, Any]]:
        """Flag a contract whose latest 'Term end' precedes the posting date of an entry it supports."""
        term_ends = _parse_contract_term_ends(text)
        if not term_ends:
            return []
        latest_end = max(term_ends)
        expired_on: list[str] = []
        for tx in doc.get("transaction_ids") or []:
            row = self.store.fetchone("SELECT posting_date::VARCHAR FROM entries WHERE entry_id = ?", [tx])
            posted = str(row[0])[:10] if row and row[0] else ""
            if posted and posted > latest_end:
                expired_on.append(f"{tx} posted {posted}")
        if not expired_on:
            return []
        return [
            {
                "code": "expired_contract",
                "severity": "high",
                "label": "Expired customer/supplier contract",
                "matches": [f"term end {latest_end}; {', '.join(expired_on[:3])}"],
            }
        ]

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
        if fn.startswith("entry_change_history-") or fn.startswith("journal_voucher-"):
            flags.extend(self._check_spoofed_approval_override(fn, text))
        if re.search(r"\bterm\s+end\b", text, re.I):
            flags.extend(self._check_contract_expired(doc, text))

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

    def compute_document_highlights(
        self,
        entry_detail: dict[str, Any],
        analyzed_docs: list[dict[str, Any]],
        smoking_guns: list[dict[str, Any]],
        traps: list[dict[str, Any]],
        evidence_verdict: dict[str, Any],
        engine_context: dict[str, Any] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Compute deterministic, grounded line highlights for every document in a case.

        Returns {document_id: [{match, reason, severity ('fraud'|'caution'|'cleared'), source}]}.
        Every highlight is verified to actually appear in the target document's text so the viewer
        only lights up real, relevant lines (both suspicious lines and exculpatory/clearing lines).
        """
        severity_rank = {"fraud": 3, "caution": 2, "cleared": 1}
        generic_stop = {
            "none",
            "none recorded",
            "yes",
            "no",
            "true",
            "false",
            "n/a",
            "na",
            "-",
            "ok",
            "usd",
            "system",
        }

        def _norm_ws(s: str) -> str:
            return re.sub(r"\s+", " ", (s or "").strip())

        by_doc: dict[str, dict[str, dict[str, Any]]] = {d["document_id"]: {} for d in analyzed_docs}
        doc_texts: dict[str, tuple[str, str, str]] = {}
        for d in analyzed_docs:
            raw_txt = (d.get("parsed") or {}).get("text", "") or ""
            doc_texts[d["document_id"]] = (raw_txt, _norm_ws(raw_txt).lower(), d.get("filename", ""))

        def _add(
            doc_id: str,
            match_str: str,
            reason: str,
            severity: str,
            source: str,
            *,
            allow_none_recorded: bool = False,
        ) -> None:
            if doc_id not in by_doc:
                return
            m_clean = _norm_ws(match_str)
            if len(m_clean) < 3 or len(m_clean) > 220:
                return
            low = m_clean.lower()
            if low in generic_stop and not (allow_none_recorded and low == "none recorded"):
                return
            _, norm_txt_low, _ = doc_texts[doc_id]
            if not norm_txt_low or low not in norm_txt_low:
                return
            existing = by_doc[doc_id].get(low)
            if existing and severity_rank.get(existing["severity"], 0) >= severity_rank.get(severity, 0):
                return
            by_doc[doc_id][low] = {
                "match": m_clean,
                "reason": reason,
                "severity": severity,
                "source": source,
            }

        verdict_is_cleared = evidence_verdict.get("status") == "likely_not_fraud"

        # 1. Per-document red flags (always scoped to the flagged document itself)
        for d in analyzed_docs:
            doc_id = d["document_id"]
            raw_txt, _, fn = doc_texts[doc_id]
            for rf in d.get("red_flags") or []:
                code = rf.get("code", "")
                label = rf.get("label") or code
                if code == "duplicate_override" and verdict_is_cleared:
                    sev = "cleared"
                    reason = "Duplicate check overridden with NO bank diversion (operational keying error, not fraud)"
                elif rf.get("severity") == "smoking_gun":
                    sev = "fraud"
                    reason = rf.get("detail") or label
                else:
                    sev = "caution"
                    reason = label

                for m in rf.get("matches") or []:
                    m_str = str(m).strip()
                    if code == "expired_contract":
                        dm = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", m_str)
                        if dm:
                            _add(doc_id, dm.group(1), reason, sev, "red_flag")
                    else:
                        _add(doc_id, m_str, reason, sev, "red_flag")

                if rf.get("account"):
                    _add(doc_id, str(rf["account"]), reason, sev, "red_flag")
                if rf.get("linked_tx"):
                    _add(doc_id, str(rf["linked_tx"]), reason, sev, "red_flag")
                lp = rf.get("linked_person")
                if isinstance(lp, dict) and lp.get("name"):
                    _add(doc_id, str(lp["name"]), reason, sev, "red_flag")

                if code == "spoofed_approval_override":
                    for mo in re.finditer(r"approved as p-\d+|Approval route\s*[,|:]\s*override", raw_txt, re.I):
                        _add(doc_id, mo.group(0), reason, "fraud", "red_flag")
                elif code == "manual_payment_account_override":
                    mo = re.search(r"Beneficiary account keyed manually by\s*[\n:]\s*([^\n]+)", raw_txt, re.I)
                    if mo:
                        _add(doc_id, mo.group(1).strip(), reason, "fraud", "red_flag")

        # 2. Case-wide smoking guns propagated across ALL corroborating documents in this case
        for sg in smoking_guns or []:
            reason = sg.get("label") or sg.get("detail") or sg.get("code", "Suspicious link")
            sev = "fraud" if sg.get("severity") == "smoking_gun" else "caution"
            tokens: list[str] = []
            if sg.get("account"):
                tokens.append(str(sg["account"]))
            if sg.get("linked_tx"):
                tokens.append(str(sg["linked_tx"]))
            for mv in sg.get("matched_values") or []:
                if mv:
                    tokens.append(str(mv))
            lp = sg.get("linked_person")
            lp_tokens: list[str] = []
            if isinstance(lp, dict):
                if lp.get("name"):
                    lp_tokens.append(str(lp["name"]))
                if lp.get("person_id"):
                    lp_tokens.append(str(lp["person_id"]))
            sg_doc_id = sg.get("document_id")
            for d in analyzed_docs:
                did = d["document_id"]
                fn = d.get("filename", "")
                for tok in tokens:
                    _add(did, tok, reason, sev, "smoking_gun")
                # Only highlight the suspect's name/ID in identity/ownership docs or the smoking gun's own doc,
                # so correspondence headers don't get flooded with 10+ name highlights.
                if lp_tokens and (
                    did == sg_doc_id
                    or fn.startswith(("registry_extract-", "personnel_file-", "payee_setup-", "account_holder-"))
                ):
                    for tok in lp_tokens:
                        _add(did, tok, reason, sev, "smoking_gun")

        # 3. 5-Slot Proof Engine & Knowledge Graph collisions (propagated across case documents)
        if engine_context and engine_context.get("ready"):
            for hyp in engine_context.get("hypotheses") or []:
                if hyp.get("status") == "dropped":
                    continue
                slot_details = hyp.get("slot_details") or {}
                for slot_key, sdet in slot_details.items():
                    s_label = sdet.get("label") or slot_key
                    sev = "fraud" if slot_key in ("S3", "S4", "S5") else "caution"
                    for item in sdet.get("items") or []:
                        doc_id = item.get("document_id")
                        fval = str(item.get("field_value") or "").strip()
                        note = item.get("note") or item.get("field_label") or item.get("kind") or ""
                        reason = f"{slot_key} ({s_label}): {note}" if note else f"{slot_key} ({s_label})"
                        if doc_id and fval:
                            _add(doc_id, fval, reason, sev, "proof_slot")
                        elif fval and (RE_ACCT.fullmatch(fval) or RE_GJ.fullmatch(fval)):
                            for d in analyzed_docs:
                                _add(d["document_id"], fval, reason, sev, "proof_slot")

                for veto in hyp.get("veto_details") or []:
                    v_doc = veto.get("document_id")
                    v_note = str(veto.get("note") or "Exculpatory control verified")
                    if v_doc and v_doc in doc_texts:
                        raw_txt, _, _ = doc_texts[v_doc]
                        for pat in (
                            r"no receipt required",
                            r"advance[_ ]billing",
                            r"severance|rehire|leave of absence|resignation[_ ]withdrawn",
                            r"delegation",
                        ):
                            mo = re.search(pat, raw_txt, re.I)
                            if mo:
                                _add(v_doc, mo.group(0), f"Cleared (veto): {v_note}", "cleared", "exculpatory")

            for col in engine_context.get("kg_collisions") or []:
                key_lbl = str((col.get("key") or {}).get("label") or "").strip()
                summary = str(col.get("summary") or f"Shared entity collision: {key_lbl}")
                if key_lbl:
                    for d in analyzed_docs:
                        _add(d["document_id"], key_lbl, summary, "fraud", "kg_collision")

        # 4. Exculpatory / look-alike clearing lines (emerald)
        trap_codes = {t.get("code") for t in (traps or [])}
        for d in analyzed_docs:
            doc_id = d["document_id"]
            raw_txt, _, fn = doc_texts[doc_id]
            if "per_diem_allowance" in trap_codes and fn.startswith("claim_form-"):
                mo = re.search(r"no receipt required", raw_txt, re.I)
                if mo:
                    _add(doc_id, mo.group(0), "Cleared: authorized travel per-diem allowance (no receipt required)", "cleared", "exculpatory")
            if "stage_billing" in trap_codes and fn.startswith("entry_correspondence-"):
                for rx in (STAGE_BILLING_RE, STAGE_COMPLETION_RE):
                    mo = rx.search(raw_txt)
                    if mo:
                        _add(doc_id, mo.group(0), "Cleared: internal correspondence confirms legitimate stage billing", "cleared", "exculpatory")
            if "advance_billing_contract" in trap_codes and fn.startswith("contract_file-"):
                mo = re.search(r"advance[_ ]billing", raw_txt, re.I)
                if mo:
                    _add(doc_id, mo.group(0), "Cleared: signed contract authorizes advance billing", "cleared", "exculpatory")
            if "legit_hr_action" in trap_codes and (fn.startswith("personnel_file-") or fn.startswith("entry_change_history-")):
                mo = re.search(r"severance|rehire|leave of absence|resignation[_ ]withdrawn", raw_txt, re.I)
                if mo:
                    _add(doc_id, mo.group(0), "Cleared: documented HR action explains payroll activity", "cleared", "exculpatory")
            if "dup_override_no_diversion" in trap_codes and fn.startswith("vendor_change_history-"):
                mo = re.search(r"None recorded", raw_txt, re.I)
                if mo:
                    _add(
                        doc_id,
                        mo.group(0),
                        "Cleared: no bank detail changes recorded — payment went to legitimate supplier account",
                        "cleared",
                        "exculpatory",
                        allow_none_recorded=True,
                    )

        # Sort each document's highlights: fraud first, then caution, then cleared, longest match first
        out: dict[str, list[dict[str, Any]]] = {}
        for doc_id, m_map in by_doc.items():
            items = list(m_map.values())
            items.sort(key=lambda h: (-severity_rank.get(h["severity"], 0), -len(h["match"])))
            out[doc_id] = items[:20]
        return out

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

        has_bank_notice = False
        has_dup_override = False
        has_manual_acct = False
        for d in tx_docs:
            fn = d["filename"]
            txt = (d.get("parsed") or {}).get("text", "")
            low = txt.lower()
            if fn.startswith("vendor_change_history-") and "none recorded" not in low:
                has_bank_notice = True
            if fn.startswith("entry_change_history-") and "bank_notice" in low:
                has_bank_notice = True
            if (fn.startswith("entry_change_history-") and "dup_check,flagged,overridden" in low) or (
                fn.startswith("ap_voucher-") and re.search(r"duplicate\s+check\s+result\s*[\n:]\s*overridden", txt, re.I)
            ):
                has_dup_override = True
            if fn.startswith("payment_instruction-") and re.search(
                r"Beneficiary account keyed manually by\s*[\n:]\s*(?!None\b)", txt, re.I
            ):
                has_manual_acct = True

            if (fn.startswith("personnel_file-") or fn.startswith("entry_change_history-")) and any(
                k in low for k in ("severance", "rehire", "leave of absence", "resignation_withdrawn", "resignation withdrawn")
            ):
                traps.append(
                    {
                        "type": "lookalike_warning",
                        "code": "legit_hr_action",
                        "label": "Documented HR action on personnel file (severance / rehire / withdrawn resignation)",
                        "detail": "HR records document an authorized severance, rehire, or withdrawn resignation — verify before suspecting ghost payroll.",
                    }
                )
            if fn.startswith("claim_form-") and "no receipt required" in low:
                traps.append(
                    {
                        "type": "lookalike_warning",
                        "code": "per_diem_allowance",
                        "label": "Contains travel per-diem allowance (no receipt required)",
                        "detail": "Round-dollar daily travel allowances do not require receipts under policy; compare receipts only against receipted lines.",
                    }
                )
            # Generic staged/milestone billing explanation + a completion statement in internal correspondence
            if fn.startswith("entry_correspondence-") and STAGE_BILLING_RE.search(txt) and STAGE_COMPLETION_RE.search(txt):
                traps.append(
                    {
                        "type": "lookalike_warning",
                        "code": "stage_billing",
                        "label": "Legitimate stage billing confirmed in correspondence",
                        "detail": "Internal correspondence explains the order is billed in stages/milestones and that the stages are complete — verify it is not a fraudulent duplicate.",
                    }
                )
            if fn.startswith("contract_file-") and "advance_billing" in low:
                traps.append(
                    {
                        "type": "lookalike_warning",
                        "code": "advance_billing_contract",
                        "label": "Signed advance-billing customer contract on file",
                        "detail": "Customer contract authorizes advance billing before shipment under POL-REV.",
                    }
                )

        if has_dup_override and not has_bank_notice and not has_manual_acct:
            traps.append(
                {
                    "type": "lookalike_warning",
                    "code": "dup_override_no_diversion",
                    "label": "Duplicate check overridden, but NO bank diversion occurred",
                    "detail": (
                        "AP overrode the duplicate check without any bank detail change notice or manual beneficiary edit. "
                        "When duplicate funds go to the legitimate supplier's unchanged bank account with zero employee benefit, "
                        "it is an operational keying error — NOT employee fraud."
                    ),
                }
            )

        # Deduplicate traps by code
        seen_traps: set[str] = set()
        uniq_traps = []
        for t in traps:
            if t["code"] not in seen_traps:
                seen_traps.add(t["code"])
                uniq_traps.append(t)
        return uniq_traps

    def evaluate_evidence_verdict(
        self,
        entry_detail: dict[str, Any],
        tx_docs: list[dict[str, Any]],
        smoking_guns: list[dict[str, Any]],
        traps: list[dict[str, str]],
        person_attributions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Glass-box verdict & exculpatory checklist explaining clearly WHY an entry IS or IS NOT fraud."""
        if not tx_docs:
            return {
                "status": "no_documents",
                "headline": "No Supporting Documents Requested Yet",
                "summary": "Request supporting documents in Stage 2 to verify bank ownership, approvals, and delivery before drawing a conclusion.",
                "checks": [],
            }

        entry = entry_detail["entry"]
        doa = entry_detail["doa_check"]
        checks: list[dict[str, Any]] = []

        # Index key documents in this bundle
        doc_by_prefix: dict[str, dict[str, Any]] = {}
        for d in tx_docs:
            prefix = d["filename"].split("-")[0]
            doc_by_prefix.setdefault(prefix, d)

        reg_doc = doc_by_prefix.get("registry_extract")
        vch_doc = doc_by_prefix.get("vendor_change_history")
        pay_instr_doc = doc_by_prefix.get("payment_instruction")
        acct_doc = doc_by_prefix.get("account_holder") or doc_by_prefix.get("payee_setup")
        gr_doc = doc_by_prefix.get("goods_receipt")
        claim_doc = doc_by_prefix.get("claim_form")
        pers_doc = doc_by_prefix.get("personnel_file")
        ch_doc = doc_by_prefix.get("entry_change_history")
        corr_doc = doc_by_prefix.get("entry_correspondence")
        disp_doc = doc_by_prefix.get("dispatch_record")
        contract_doc = doc_by_prefix.get("contract_file")

        sg_codes = {sg.get("code", "") for sg in smoking_guns}

        # 1. Bank Account Integrity Check (AP / General wires / Payroll)
        bank_fail_sgs = [
            sg for sg in smoking_guns
            if sg.get("code") in ("payee_address_mismatch", "employee_home_address_match", "payroll_account_match", "manual_payment_account_override")
        ]
        bank_notice_present = any(
            "bank_notice" in ((d.get("parsed") or {}).get("text", "").lower())
            or (d["filename"].startswith("vendor_change_history-") and "none recorded" not in ((d.get("parsed") or {}).get("text", "").lower()))
            for d in tx_docs
        )
        if bank_fail_sgs:
            primary_sg = bank_fail_sgs[0]
            checks.append(
                {
                    "code": "bank_integrity",
                    "status": "fail",
                    "label": "Bank Account Diverted or Mismatched",
                    "detail": primary_sg["detail"],
                    "document_id": primary_sg.get("document_id") or (vch_doc or acct_doc or {}).get("document_id"),
                    "filename": primary_sg.get("filename") or (vch_doc or acct_doc or {}).get("filename"),
                }
            )
        elif bank_notice_present:
            # A bank-detail change notice on its own is routine; it only becomes a factual contradiction once the
            # new account is shown not to belong to the payee (address/holder/payroll/home-address checks above).
            checks.append(
                {
                    "code": "bank_integrity",
                    "status": "caution",
                    "label": "Bank Details Changed by Notice — Verify New Account Ownership",
                    "detail": "Supplier bank details were changed via a bank-detail notice; no ownership mismatch has been proven yet.",
                    "document_id": (vch_doc or acct_doc or {}).get("document_id"),
                    "filename": (vch_doc or acct_doc or {}).get("filename"),
                }
            )
        elif acct_doc or vch_doc or pay_instr_doc:
            acct_txt = ((acct_doc or {}).get("parsed") or {}).get("text", "")
            reg_txt = ((reg_doc or {}).get("parsed") or {}).get("text", "")
            m_acct = re.search(r"Account\s*\n\s*(ACCT-\d+)", acct_txt)
            m_holder = re.search(r"(?:Account holder|Payee name as keyed)\s*\n\s*([^\n]+)", acct_txt)
            m_addr = re.search(r"(?:Holder address|Address as keyed)\s*(?:\|\s*|\n\s*)([^\n|]+)", acct_txt)
            m_reg_addr = re.search(r"Registered address\s*(?:\|\s*|\n\s*)([^\n|]+)", reg_txt)
            addr_verified = bool(m_addr and m_reg_addr and score_address_match(m_addr.group(1), m_reg_addr.group(1))["is_match"])
            acct_str = m_acct.group(1) if m_acct else "remittance account"
            holder_str = m_holder.group(1).strip() if m_holder else "the registered payee"
            parts = []
            if vch_doc and "none recorded" in ((vch_doc.get("parsed") or {}).get("text", "").lower()):
                parts.append("no bank change notice recorded")
            if pay_instr_doc and "none recorded" in ((pay_instr_doc.get("parsed") or {}).get("text", "").lower()):
                parts.append("no manual beneficiary override on payment run")
            if addr_verified:
                parts.append(f"{acct_str} ({holder_str}) address matches corporate registry")
            elif m_acct:
                parts.append(f"paid to {acct_str} ({holder_str})")
            checks.append(
                {
                    "code": "bank_integrity",
                    "status": "pass",
                    "label": "Bank Account Unchanged & Verified",
                    "detail": ("Funds went to the legitimate account on file: " + "; ".join(parts) + ".") if parts else "No bank diversion or manual beneficiary override detected.",
                    "document_id": (acct_doc or vch_doc or pay_instr_doc)["document_id"],
                    "filename": (acct_doc or vch_doc or pay_instr_doc)["filename"],
                }
            )

        # 2. Counterparty Ownership / Related-Party Check
        if "employee_owns_entity" in sg_codes or "employee_home_address_match" in sg_codes:
            sg = next(s for s in smoking_guns if s.get("code") in ("employee_owns_entity", "employee_home_address_match"))
            checks.append(
                {
                    "code": "counterparty_legitimacy",
                    "status": "fail",
                    "label": "Undisclosed Employee Link to Counterparty",
                    "detail": sg["detail"],
                    "document_id": sg.get("document_id") or (reg_doc or {}).get("document_id"),
                    "filename": sg.get("filename") or (reg_doc or {}).get("filename"),
                }
            )
        elif reg_doc:
            reg_txt = (reg_doc.get("parsed") or {}).get("text", "")
            m_ent = re.search(r"Entity\s*(?:\|\s*|\n\s*)([^\n|]+)", reg_txt)
            m_inc = re.search(r"Incorporated on\s*(?:\|\s*|\n\s*)([^\n|]+)", reg_txt)
            ent_name = m_ent.group(1).strip() if m_ent else "Counterparty"
            inc_str = f" (incorporated {m_inc.group(1).strip()})" if m_inc else ""
            checks.append(
                {
                    "code": "counterparty_legitimacy",
                    "status": "pass",
                    "label": "Independent Registered Company",
                    "detail": f"{ent_name}{inc_str} is an active third-party entity with no company employees listed as owners or officers.",
                    "document_id": reg_doc["document_id"],
                    "filename": reg_doc["filename"],
                }
            )

        # 3. Physical Delivery / Substance Check (Goods Receipt, Dispatch, Stage Billing, Advance Billing)
        if gr_doc:
            gr_txt = (gr_doc.get("parsed") or {}).get("text", "")
            is_goods_gr = bool(re.search(r"(?:^|\n)\s*goods\s*(?:\n|$)|Category[\s.:|]+goods\b", gr_txt, re.I))
            no_stores = "stores log entry" in gr_txt.lower() and "none recorded" in gr_txt.lower()
            if is_goods_gr and no_stores:
                checks.append(
                    {
                        "code": "delivery_substance",
                        "status": "fail",
                        "label": "Missing Warehouse Stores Log",
                        "detail": "Physical goods receipt was signed off without any corresponding warehouse stores intake log entry.",
                        "document_id": gr_doc["document_id"],
                        "filename": gr_doc["filename"],
                    }
                )
            elif is_goods_gr:
                checks.append(
                    {
                        "code": "delivery_substance",
                        "status": "pass",
                        "label": "Physical Goods Logged by Warehouse Stores",
                        "detail": "Goods receipt includes an independent warehouse stores log entry confirming physical delivery.",
                        "document_id": gr_doc["document_id"],
                        "filename": gr_doc["filename"],
                    }
                )
            else:
                checks.append(
                    {
                        "code": "delivery_substance",
                        "status": "pass",
                        "label": "Service Delivery Accepted (No Warehouse Log Required)",
                        "detail": "Category is services (no physical warehouse stores intake applies); acceptance is recorded on file.",
                        "document_id": gr_doc["document_id"],
                        "filename": gr_doc["filename"],
                    }
                )
        elif disp_doc:
            disp_txt = (disp_doc.get("parsed") or {}).get("text", "")
            checks.append(
                {
                    "code": "delivery_substance",
                    "status": "pass" if "none recorded" not in disp_txt.lower() else "caution",
                    "label": "Warehouse Shipment Logged" if "none recorded" not in disp_txt.lower() else "No Shipment Logged Yet",
                    "detail": "Warehouse dispatch log verifies physical shipment of goods." if "none recorded" not in disp_txt.lower() else "Check whether advance-billing or bill-and-hold contract covers this invoice.",
                    "document_id": disp_doc["document_id"],
                    "filename": disp_doc["filename"],
                }
            )

        if any(t["code"] == "stage_billing" for t in traps) and corr_doc:
            checks.append(
                {
                    "code": "stage_billing_ok",
                    "status": "pass",
                    "label": "Stage Billing Verified",
                    "detail": "Correspondence confirms the order is billed in stages/milestones and that the billed stages are complete.",
                    "document_id": corr_doc["document_id"],
                    "filename": corr_doc["filename"],
                }
            )
        if any(t["code"] == "advance_billing_contract" for t in traps) and contract_doc:
            checks.append(
                {
                    "code": "advance_billing_ok",
                    "status": "pass",
                    "label": "Advance-Billing Contract on File",
                    "detail": "Signed customer contract permits advance billing prior to shipment under POL-REV.",
                    "document_id": contract_doc["document_id"],
                    "filename": contract_doc["filename"],
                }
            )

        # 4. Expense Receipt / Payroll HR / Approval Workflow Integrity
        if claim_doc:
            if "receipt_overstatement" in sg_codes:
                sg = next(s for s in smoking_guns if s.get("code") == "receipt_overstatement")
                checks.append(
                    {
                        "code": "receipt_match",
                        "status": "fail",
                        "label": "Claim Exceeds Supporting Receipts",
                        "detail": sg["detail"],
                        "document_id": claim_doc["document_id"],
                        "filename": claim_doc["filename"],
                    }
                )
            elif "receipt_needs_visual_review" in sg_codes:
                checks.append(
                    {
                        "code": "receipt_match",
                        "status": "caution",
                        "label": "Receipt Image Needs Manual Check",
                        "detail": "One or more image receipts could not be parsed automatically — inspect the original image before concluding.",
                        "document_id": claim_doc["document_id"],
                        "filename": claim_doc["filename"],
                    }
                )
            else:
                per_diem_note = " (excluding policy per-diem allowance that requires no receipt)" if any(t["code"] == "per_diem_allowance" for t in traps) else ""
                checks.append(
                    {
                        "code": "receipt_match",
                        "status": "pass",
                        "label": "Expense Claim Matches Receipts",
                        "detail": f"Claimed total matches supporting receipt(s) within policy tolerance{per_diem_note}.",
                        "document_id": claim_doc["document_id"],
                        "filename": claim_doc["filename"],
                    }
                )

        if "spoofed_approval_override" in sg_codes:
            sg = next(s for s in smoking_guns if s.get("code") == "spoofed_approval_override")
            checks.append(
                {
                    "code": "approval_integrity",
                    "status": "fail",
                    "label": "Spoofed / Out-of-Workflow Approval Override",
                    "detail": sg["detail"],
                    "document_id": sg.get("document_id") or (ch_doc or {}).get("document_id"),
                    "filename": sg.get("filename") or (ch_doc or {}).get("filename"),
                }
            )
        elif doa.get("self_approved") and doa.get("active_delegations"):
            dl = doa["active_delegations"][0]
            checks.append(
                {
                    "code": "approval_integrity",
                    "status": "pass",
                    "label": "Covered by Written Delegation",
                    "detail": f"Self-approval occurred inside an active written delegation from {dl['from']} ({dl['valid_from']} to {dl['valid_to']}, {dl['scope']}).",
                    "document_id": (ch_doc or {}).get("document_id"),
                    "filename": (ch_doc or {}).get("filename"),
                }
            )
        elif doa.get("self_approved") and not doa.get("active_delegations"):
            checks.append(
                {
                    "code": "approval_integrity",
                    "status": "fail",
                    "label": "Unauthorized Self-Approval Outside Delegation",
                    "detail": f"{entry['preparer']} self-approved this entry on {entry['posting_date']} with no active written delegation.",
                    "document_id": (ch_doc or {}).get("document_id"),
                    "filename": (ch_doc or {}).get("filename"),
                }
            )

        if pers_doc and any(t["code"] == "legit_hr_action" for t in traps) and not smoking_guns:
            checks.append(
                {
                    "code": "hr_action_ok",
                    "status": "pass",
                    "label": "Authorized HR Action Documented",
                    "detail": "Personnel file and HR change history document an approved severance, rehire, or withdrawn resignation.",
                    "document_id": pers_doc["document_id"],
                    "filename": pers_doc["filename"],
                }
            )

        # Operational anomaly note (explains WHY it was flagged initially, without calling it fraud!)
        if any(t["code"] == "dup_override_no_diversion" for t in traps):
            checks.append(
                {
                    "code": "operational_dup_override",
                    "status": "caution",
                    "label": "Operational Error Only: AP Duplicate Check Overridden",
                    "detail": (
                        f"AP clerk ({entry.get('preparer') or 'AP'}) overrode the duplicate warning under normal role permissions, "
                        "resulting in a duplicate payment to the supplier's own unchanged bank account — careless process, not personal fraud."
                    ),
                    "document_id": (ch_doc or doc_by_prefix.get("ap_voucher") or {}).get("document_id"),
                    "filename": (ch_doc or doc_by_prefix.get("ap_voucher") or {}).get("filename"),
                }
            )

        # 5. Personal Financial Benefit Gate
        strong_suspects = [p for p in person_attributions if p["classification"] == "strong_suspect"]
        beneficiaries = [p for p in person_attributions if p["benefit"]]
        if strong_suspects or beneficiaries:
            top = (strong_suspects or beneficiaries)[0]
            names = ", ".join(f"{p['name']} ({p['person_id']})" for p in (strong_suspects or beneficiaries)[:2])
            if top.get("benefit"):
                label = f"Employee Personal Benefit & Knowledge Linked: {names}"
                detail = top["benefit"][0]
            else:
                label = f"Employee Originated Proven Payment Diversion: {names}"
                detail = (top.get("diversion") or top.get("knowledge") or [""])[0]
            checks.append(
                {
                    "code": "personal_benefit",
                    "status": "fail",
                    "label": label,
                    "detail": detail,
                    "document_id": smoking_guns[0].get("document_id") if smoking_guns else None,
                    "filename": smoking_guns[0].get("filename") if smoking_guns else None,
                }
            )
        else:
            checks.append(
                {
                    "code": "personal_benefit",
                    "status": "pass",
                    "label": "No Employee Personal Financial Gain",
                    "detail": "Zero evidence that any employee received funds, owned the counterparty, or diverted a bank account.",
                    "document_id": None,
                    "filename": None,
                }
            )

        # Final Verdict Classification
        fail_checks = [c for c in checks if c["status"] == "fail"]
        pass_checks = [c for c in checks if c["status"] == "pass"]

        if fail_checks or strong_suspects:
            top_names = ", ".join(f"{p['name']} ({p['person_id']})" for p in strong_suspects[:2])
            reasons = "; ".join(c["label"] for c in fail_checks[:2])
            return {
                "status": "fraud_indicated",
                "headline": "Fraud Indicated — Smoking-Gun Evidence Found",
                "summary": (
                    f"{top_names + ': ' if top_names else ''}{reasons}. "
                    "Verify the failed checks below and pin the supporting documents before drafting an accusation."
                ),
                "checks": checks,
            }

        if len(pass_checks) >= 2 and not fail_checks:
            caution_note = ""
            if any(c["code"] == "operational_dup_override" for c in checks):
                caution_note = (
                    "Although the AP duplicate check was overridden on this invoice, "
                )
            elif any(t["code"] == "valid_delegation_active" for t in traps):
                caution_note = "Although this entry was self-approved, it fell under a valid written delegation and "
            elif any(t["code"] == "disclosed_related_party" for t in traps):
                caution_note = "This supplier relationship was formally disclosed in disclosures/all.csv and "
            passed_labels = ", ".join(c["label"].lower() for c in pass_checks[:3])
            return {
                "status": "likely_not_fraud",
                "headline": "Likely Not Fraud — Operational Error or Innocent Look-Alike",
                "summary": (
                    f"{caution_note}all key integrity checks passed ({passed_labels}). "
                    "Do NOT accuse an employee here unless another transaction shows personal gain — you can safely mark this lead as cleared."
                ),
                "checks": checks,
            }

        return {
            "status": "needs_review",
            "headline": "Auditor Review Needed — No Smoking Gun Proven Yet",
            "summary": "No direct personal financial gain has been proven in these documents yet. Review the source records below before deciding whether to clear or investigate further.",
            "checks": checks,
        }

    def _business_side_roles(self, docs: list[dict[str, Any]]) -> dict[str, list[str]]:
        """People who control the business side of a transaction: requested it, signed its receipt, or claimed it."""
        roles: dict[str, list[str]] = defaultdict(list)

        def add(pid: str, role: str) -> None:
            if pid in self._staff_by_pid and role not in roles[pid]:
                roles[pid].append(role)

        for d in docs:
            fn = d["filename"]
            txt = (d.get("parsed") or {}).get("text", "")
            if fn.startswith("purchase_order-"):
                for m in re.finditer(r"Requested by\s*(?:\||:|\n)\s*[^\n]*?\((p-\d+)\)", txt, re.I):
                    add(m.group(1), "requested the purchase")
            elif fn.startswith("goods_receipt-"):
                for m in re.finditer(r"(?:^|\n)\s*(?:goods|services)\s*\n\s*[^\n]*?\((p-\d+)\)", txt, re.I):
                    add(m.group(1), "signed the goods/services receipt")
                for m in re.finditer(r"(?:Received|Accepted|Signed)\s+by\s*(?:\||:|\n)\s*[^\n]*?\((p-\d+)\)", txt, re.I):
                    add(m.group(1), "signed the goods/services receipt")
            elif fn.startswith("approval_record-"):
                for m in re.finditer(r"\b(?:receipt|delivery|goods)\b[^\n]{0,30}\bsigned by\s*[^\n]*?\b(p-\d+)\b", txt, re.I):
                    add(m.group(1), "signed the receipt confirmation")
            elif fn.startswith("claim_form-"):
                m = re.search(r"Person ID\s*(?:\||:|\n)\s*(p-\d+)", txt)
                if m:
                    add(m.group(1), "submitted the claim")
        return dict(roles)

    def compute_person_attribution(
        self,
        entry_detail: dict[str, Any],
        docs: list[dict[str, Any]],
        smoking_guns: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Per-person forensic attribution separating Benefit + Knowledge + Opportunity vs. Keyer-Only clerks.

        - Benefit: money reached the person or an account/address/company tied to them (own payroll account, home
          address, ownership of the counterparty, own inflated claim). Never inferred from keying or filing alone.
        - Knowledge: discretionary acts showing knowing involvement (self-approval outside delegation, falsified
          approval, filing a bank-detail notice, creating a record, signing a receipt with no stores log, ...).
        - Diversion: the person ORIGINATED (filed) the change to a destination account that a cross-document check
          proves does not belong to the payee. Only counts toward Strong Suspect together with business-side control
          of the same transaction (requested it / signed its receipt / claimed it).
        - Opportunity: execution access (keying an account on a payment, role rights) — never implicating alone.
        `doc_types_implicating` holds only document types on which a check fired against this person.
        """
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
                    "diversion": [],
                    "opportunity": [],
                    "keyed": False,
                    "doc_types_implicating": set(),
                }
            if ledger_role and ledger_role not in people[pid]["ledger_roles"]:
                people[pid]["ledger_roles"].append(ledger_role)
            return people[pid]

        def implicate(p: dict[str, Any], *doc_types: str) -> None:
            for dt in doc_types:
                if dt:
                    p["doc_types_implicating"].add(dt)

        def sg_doc_types(sg: dict[str, Any]) -> list[str]:
            types = [t for t in (sg.get("evidence_doc_types") or []) if t]
            if not types and sg.get("filename"):
                types = [_doc_type(sg["filename"])]
            return types

        if entry.get("preparer_id"):
            p = ensure_person(entry["preparer_id"], "Preparer")
            if p and doa.get("self_approved") and not doa.get("active_delegations"):
                p["knowledge"].append("Prepared and self-approved entry outside any active written delegation")
                p["opportunity"].append("Bypassed workflow approval segregation")
                implicate(p, "ledger_doa")
        if entry.get("approver_id"):
            p = ensure_person(entry["approver_id"], "Approver")
            if p and doa.get("over_limit") and not doa.get("active_delegations"):
                p["opportunity"].append("Approved amount exceeding role authority limit without delegation")

        # 1. Smoking guns. Only codes proving money reached the linked person yield Benefit; keyers get Opportunity.
        proven_foreign_accounts: dict[str, dict[str, Any]] = {}
        for sg in smoking_guns:
            code = sg.get("code", "")
            acct = sg.get("account") or next(iter(RE_ACCT.findall(sg.get("label", ""))), "")
            if code in ACCOUNT_OWNERSHIP_FAIL_CODES and acct:
                proven_foreign_accounts.setdefault(acct, sg)
            lp = sg.get("linked_person")
            if lp and lp.get("person_id"):
                p = ensure_person(lp["person_id"])
                if p:
                    if code in BENEFIT_SG_CODES:
                        p["benefit"].append(sg["label"])
                        implicate(p, *sg_doc_types(sg))
                        if code == "payroll_account_match":
                            implicate(p, "ledger_payroll")
                    else:
                        # e.g. falsified approval identity: knowing conduct, not proof of personal gain
                        p["knowledge"].append(sg["label"])
                        implicate(p, *sg_doc_types(sg))
            kb = sg.get("keyed_by")
            if kb and kb.get("person_id"):
                p = ensure_person(kb["person_id"])
                if p:
                    p["keyed"] = True
                    acct_lbl = f" {acct}" if acct else ""
                    p["opportunity"].append(f"Keyed beneficiary account{acct_lbl} on a payment (execution step, not proof of benefit)")

        # 2. Attribute document-level instigation/knowledge actions
        introduced_accounts: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for d in docs:
            fn = d["filename"]
            txt = (d.get("parsed") or {}).get("text", "")
            doc_prefix = _doc_type(fn)

            for pid in set(RE_PID.findall(txt)):
                ensure_person(pid)

            # Change history: bank_notice, record creation, approval override / spoofed approval, vendor onboarding request
            if fn.startswith("entry_change_history-"):
                for m in re.finditer(
                    r"[^\n]*\((p-\d+)\)[^\n]*(bank_notice|people,record,-,created|approval route,override|manual_journals,approval,[^,\n]*,approved as (p-\d+)|created at request of (p-\d+))",
                    txt,
                    re.I,
                ):
                    actor = m.group(4) or m.group(1)
                    action = m.group(2).lower()
                    p = ensure_person(actor)
                    if not p:
                        continue
                    if "bank_notice" in action:
                        # Filing a notice is Knowledge (instigation) only — never Benefit by itself.
                        p["knowledge"].append("Filed supplier bank detail change notice (bank_notice)")
                        implicate(p, doc_prefix)
                        line_end = txt.find("\n", m.end())
                        line = txt[m.start() : line_end if line_end != -1 else len(txt)]
                        new_accts = RE_ACCT.findall(line)
                        if new_accts:
                            introduced_accounts[actor].append((new_accts[-1], doc_prefix))
                    elif "people,record,-,created" in action:
                        p["knowledge"].append("Created new employee record in HR system")
                        implicate(p, doc_prefix)
                    elif "manual_journals,approval" in action:
                        spoofed_pid = m.group(3)
                        if spoofed_pid and spoofed_pid != actor:
                            p["knowledge"].append(f"Overrode manual journal workflow and spoofed approval as {spoofed_pid}")
                        else:
                            p["knowledge"].append("Overrode manual journal approval outside normal workflow")
                        implicate(p, doc_prefix)
                    elif "approval route,override" in action:
                        p["knowledge"].append("Overrode journal approval route outside normal workflow")
                        implicate(p, doc_prefix)
                    elif "created at request of" in action:
                        p["knowledge"].append("Requested onboarding of this supplier")
                        implicate(p, doc_prefix)

            # Journal voucher workflow override ('Approval route,override' + 'Approval recorded by')
            if fn.startswith("journal_voucher-") and re.search(r"Approval route\s*[,|:]\s*override", txt, re.I):
                m_rec = re.search(r"Approval recorded by\s*[,|:]\s*[^\n,|]*\((p-\d+)\)", txt, re.I)
                m_app = re.search(r"Approved by\s*[,|:]\s*[^\n,|]*\((p-\d+)\)", txt, re.I)
                if m_rec:
                    p = ensure_person(m_rec.group(1))
                    if p:
                        if m_app and m_app.group(1) != m_rec.group(1):
                            p["knowledge"].append(f"Recorded out-of-workflow override approval under {m_app.group(1)}'s name on journal voucher")
                        else:
                            p["knowledge"].append("Recorded out-of-workflow override approval on journal voucher")
                        implicate(p, doc_prefix)

            # Payee setup: the clerk who keyed the account on the first payment is a keyer (Opportunity only)
            if fn.startswith("payee_setup-"):
                m_ent = re.search(r"Account entered on that payment by\s*\n\s*[^\n]*\((p-\d+)\)", txt, re.I)
                if m_ent:
                    p = ensure_person(m_ent.group(1))
                    if p:
                        p["keyed"] = True
                        p["opportunity"].append("Keyed beneficiary bank account on payee setup record (execution step)")

            # Goods receipt signed with NO stores log entry
            if fn.startswith("goods_receipt-") and "Stores log entry" in txt and "None recorded" in txt:
                m_gr = re.search(r"\bgoods\s*\n\s*([^\n]+?)\s*\((p-\d+)\)", txt, re.I)
                if m_gr:
                    p = ensure_person(m_gr.group(2))
                    if p:
                        p["knowledge"].append("Personally signed goods receipt with no warehouse stores log entry")
                        implicate(p, doc_prefix)

            # Correspondence pressure / self-receipt or verbatim-grounded AI suspicious signals
            if fn.startswith("entry_correspondence-"):
                ai = (d.get("parsed") or {}).get("ai_analysis") or {}
                for sig in ai.get("suspicious_signals") or []:
                    quote = sig.get("quote") or ""
                    # Ignore routine payment-run / status queries unless they also carry pressure or self-receipt language
                    if ROUTINE_PAYMENT_QUERY_RE.search(quote) and not PRESSURE_OR_SELF_RECEIPT_RE.search(quote):
                        continue
                    for pid in sig.get("person_ids") or []:
                        p = ensure_person(pid)
                        if p:
                            p["knowledge"].append(f"{sig.get('label', 'Suspicious correspondence')}: “{quote[:90]}”")
                            implicate(p, doc_prefix)
                # Deterministic fallback if AI hasn't been run yet on this email
                if not ai:
                    for m_em in re.finditer(
                        r"(?m)^([^\n()]+?)\s*\((p-\d+)\)\s+\d{4}-\d{2}-\d{2}[^\n]*\n[^\n]*\n[^\n]*\n([^\n]+)", txt
                    ):
                        body = m_em.group(3)
                        if PRESSURE_OR_SELF_RECEIPT_RE.search(body):
                            p = ensure_person(m_em.group(2))
                            if p:
                                p["knowledge"].append(f"Sent email pressuring payment or self-certifying receipt: “{body[:90]}”")
                                implicate(p, doc_prefix)

            # Expense claimant
            if fn.startswith("claim_form-"):
                mpid = re.search(r"Person ID\s*\|\s*(p-\d+)", txt)
                if mpid and any(sg.get("code") == "receipt_overstatement" for sg in smoking_guns):
                    p = ensure_person(mpid.group(1))
                    if p:
                        p["knowledge"].append("Submitted expense claim exceeding supporting receipt total")
                        implicate(p, doc_prefix)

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

        # 3. Diversion: the person filed the change to an account a cross-document check proves is not the payee's
        business_roles = self._business_side_roles(docs)
        for pid, intro in introduced_accounts.items():
            p = people.get(pid)
            if not p:
                continue
            for acct, src_type in intro:
                sg = proven_foreign_accounts.get(acct)
                if not sg or (sg.get("linked_person") or {}).get("person_id") == pid:
                    continue
                p["diversion"].append(
                    f"Filed the bank-detail change to {acct}, which fails the payee ownership check ({sg.get('code')})"
                )
                implicate(p, src_type, *sg_doc_types(sg))

        # 4. Compute final transparent attribution classification for every involved person
        CLERK_TITLES = ("accounts payable specialist", "accounts receivable specialist", "accounts payable supervisor")
        results = []
        for pid, p in people.items():
            has_benefit = len(p["benefit"]) > 0
            has_knowledge = len(p["knowledge"]) > 0
            has_diversion = len(p["diversion"]) > 0
            control_roles = business_roles.get(pid, [])
            indep_docs = len(p["doc_types_implicating"])
            is_clerk = any(ct in p["title"].lower() for ct in CLERK_TITLES)

            # Log-likelihood style transparent point breakdown (max 100)
            score = (
                (50 if has_benefit else (40 if has_diversion else 0))
                + (35 if has_knowledge else 0)
                + min(15, indep_docs * 5)
            )
            if has_benefit and has_knowledge:
                classification = "strong_suspect"
                label = "Strong Suspect (Benefit + Knowledge)"
            elif has_diversion and has_knowledge and control_roles:
                classification = "strong_suspect"
                label = "Strong Suspect (Originated Proven Diversion + Business-Side Control)"
            elif has_benefit or has_diversion or (has_knowledge and indep_docs >= 2):
                classification = "suspect"
                label = "Suspect — Verify Supporting Documents"
            elif has_knowledge:
                classification = "investigate"
                label = "Investigate Further (No Proven Gain Yet)"
            elif p["keyed"] or is_clerk or p["ledger_roles"]:
                classification = "keyer_only"
                label = "Keyer Only — Likely Innocent"
            else:
                classification = "referenced"
                label = "Referenced in Records"

            diversion = list(dict.fromkeys(p["diversion"]))
            if diversion and control_roles:
                diversion.append(f"Same person {', '.join(control_roles)} on this transaction")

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
                    "implicating_doc_types": sorted(p["doc_types_implicating"]),
                    "benefit": list(dict.fromkeys(p["benefit"])),
                    "knowledge": list(dict.fromkeys(p["knowledge"])),
                    "diversion": diversion,
                    "business_side_roles": control_roles,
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
                if sg.get("keyed_by") and sg.get("document_id"):
                    kb = sg["keyed_by"]
                    k_nid = f"person:{kb['person_id']}"
                    add_node(
                        k_nid,
                        "person",
                        f"{kb['name']} ({kb['title']})",
                        {**kb, "disclosures": self._disclosures_by_person.get(kb["person_id"], [])},
                    )
                    add_edge(k_nid, f"doc:{sg['document_id']}", "keyed_account", risk="normal")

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

    # ------------------------------------------------------------------
    # Safeguard #2: Collusion-Safe Cross-Person Convergence Detector
    # ------------------------------------------------------------------
    def detect_collusion_convergence(
        self,
        docs: list[dict[str, Any]] | None = None,
        *,
        peer_events: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Detect shared-beneficiary or shared-instigator convergence across >=2 distinct people/entities.

        Never uses peer prevalence to clear a factual contradiction; instead, if multiple staff
        converge on a shared destination bank account, shared payee address, or common instigator,
        this escalates all linked people as potential collusive/systemic fraud.
        """
        signals: list[dict[str, Any]] = []

        # Path A: Structured peer events (used for both live attribution batches and unit tests)
        if peer_events:
            by_acct: dict[str, set[str]] = defaultdict(set)
            by_addr: dict[str, set[str]] = defaultdict(set)
            by_instigator: dict[str, set[str]] = defaultdict(set)
            for ev in peer_events:
                actor = str(ev.get("person_id") or ev.get("entity") or "").strip()
                if not actor:
                    continue
                if ev.get("destination_account"):
                    by_acct[str(ev["destination_account"]).strip().upper()].add(actor)
                if ev.get("payee_address"):
                    by_addr[_normalize_address(str(ev["payee_address"]))].add(actor)
                if ev.get("instigator_id") and ev.get("instigator_id") != actor:
                    by_instigator[str(ev["instigator_id"]).strip()].add(actor)

            for acct, actors in by_acct.items():
                if len(actors) >= 2:
                    signals.append(
                        {
                            "code": "collusion_shared_account",
                            "severity": "critical",
                            "label": f"Cross-Person Beneficiary Convergence on {acct}",
                            "detail": (
                                f"{len(actors)} distinct actors ({', '.join(sorted(actors)[:5])}) converged on the "
                                f"same destination bank account {acct} — indicates coordinated/collusive diversion, "
                                "not an innocent department habit."
                            ),
                            "linked_actors": sorted(actors),
                        }
                    )
            for addr, actors in by_addr.items():
                if addr and len(actors) >= 2:
                    signals.append(
                        {
                            "code": "collusion_shared_address",
                            "severity": "high",
                            "label": "Cross-Person Payee Address Convergence",
                            "detail": (
                                f"{len(actors)} distinct actors ({', '.join(sorted(actors)[:5])}) routed payments to "
                                f"the same payee address ('{addr}')."
                            ),
                            "linked_actors": sorted(actors),
                        }
                    )
            for inst, actors in by_instigator.items():
                if len(actors) >= 2:
                    signals.append(
                        {
                            "code": "collusion_shared_instigator",
                            "severity": "critical",
                            "label": f"Common Instigator Across {len(actors)} Staff/Entries ({inst})",
                            "detail": (
                                f"{inst} directed or overrode controls across {len(actors)} distinct actors "
                                f"({', '.join(sorted(actors)[:5])}), indicating management override or department collusion."
                            ),
                            "linked_actors": sorted(actors | {inst}),
                        }
                    )
            return signals

        # Path B: Scan cached PBC documents for shared destination accounts across distinct payees/employees
        scan_docs = docs if docs is not None else self.client.get_all_cached_documents()
        acct_to_actors: dict[str, set[str]] = defaultdict(set)
        acct_to_txs: dict[str, set[str]] = defaultdict(set)
        for d in scan_docs:
            fn = d["filename"].lower()
            if not any(k in fn for k in ("payee_setup", "wire_instruction", "payment_instruction", "account_holder")):
                continue
            txt = (d.get("parsed") or {}).get("text", "")
            accts = set(RE_ACCT.findall(txt))
            if not accts:
                continue
            # Identify distinct payees / employees tied to this doc
            pids = set(RE_PID.findall(txt))
            m_holder = re.search(r"Account\s*holder\s*[:\t|\n]+\s*([^\n]+)", txt, re.I)
            holder = m_holder.group(1).strip() if m_holder else ""
            for acct in accts:
                for pid in pids:
                    st = self._staff_by_pid.get(pid)
                    acct_to_actors[acct].add(f"{st['name']} ({pid})" if st else pid)
                if holder and holder.lower() not in ("anron manufacturing, inc.", "anron manufacturing"):
                    acct_to_actors[acct].add(holder)
                for tx in d.get("transaction_ids") or []:
                    acct_to_txs[acct].add(tx)

        for acct, actors in acct_to_actors.items():
            # 2..6 distinct actors sharing one destination account (excludes company's main operating account)
            if 2 <= len(actors) <= 6 and len(acct_to_txs[acct]) >= 2:
                signals.append(
                    {
                        "code": "collusion_shared_account",
                        "severity": "high",
                        "label": f"Shared Destination Account Convergence ({acct})",
                        "detail": (
                            f"{len(actors)} distinct entities/people ({', '.join(sorted(actors)[:4])}) converge on "
                            f"account {acct} across {len(acct_to_txs[acct])} ledger entries."
                        ),
                        "linked_actors": sorted(actors),
                        "transaction_ids": sorted(acct_to_txs[acct])[:20],
                    }
                )
        return signals

    # ------------------------------------------------------------------
    # Safeguard #1: Hard Pre-Submission False-Accusation Safety Gate
    # ------------------------------------------------------------------
    def evaluate_accusation_safety(
        self,
        *,
        person_id: str,
        transaction_ids: list[str],
        document_ids: list[str] | None = None,
        require_multi_doc: bool = True,
    ) -> dict[str, Any]:
        """Pre-submission false-accusation gate requiring factual contradiction + knowing involvement.

        Prevents both:
          - Statistical/policy-exception false accusations (e.g., valid per-diem allowances with no receipt mismatch)
          - Execution-only clerk false accusations (e.g., AP clerk overriding dup_check with zero personal benefit)
        While remaining 100% collusion-safe (never suppresses factual contradictions even if multiple peers share them).
        """
        staff = self._staff_by_pid.get(person_id, {})
        person_name = staff.get("name", person_id)
        cached_tx = self.client.get_cached_tx_ids()
        pulled_txs = [tx for tx in transaction_ids if tx in cached_tx][:15]

        blockers: list[str] = []
        warnings: list[str] = []
        contradictions: list[dict[str, str]] = []
        exculpatory_notes: list[str] = []

        if not pulled_txs:
            warnings.append(
                "None of the cited ledger entries have retrieved PBC source documents yet — inspect source documents before accusing."
            )
            return {
                "verdict": "caution",
                "can_auto_accuse": False,
                "person_id": person_id,
                "person_name": person_name,
                "has_factual_contradiction": False,
                "contradictions": [],
                "person_classification": "unreviewed",
                "person_classification_label": "No PBC documents inspected",
                "is_keyer_only": False,
                "independent_doc_types": 0,
                "collusion_signals": [],
                "blockers": blockers,
                "warnings": warnings,
                "exculpatory_notes": exculpatory_notes,
            }

        graph = self.build_evidence_graph()
        sg_by_tx: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for sg in graph["smoking_guns"]:
            for tx in sg.get("transaction_ids") or []:
                sg_by_tx[tx].append(sg)
        all_cached_docs = self.client.get_all_cached_documents()
        home_idx = self._extract_personnel_home_addresses(all_cached_docs)

        CLASS_RANK = {
            "strong_suspect": 4,
            "suspect": 3,
            "investigate": 2,
            "keyer_only": 1,
            "referenced": 0,
        }
        best_attr: dict[str, Any] | None = None
        implicating_types: set[str] = set()
        seen_contradictions: set[str] = set()
        verdict_statuses: list[str] = []
        disclosed_trap_found = False
        per_diem_trap_found = False
        cited_docs_all: list[dict[str, Any]] = []

        for tx_id in pulled_txs:
            det = self.store.get_entry_detail(tx_id)
            if not det:
                continue
            tx_docs = self.client.get_documents_for_transactions([tx_id])
            cited_docs_all.extend(tx_docs)
            tx_sgs = list(sg_by_tx.get(tx_id, []))
            tx_sgs.extend(self._check_expense_receipt_delta(tx_id, tx_docs))
            tx_sgs.extend(self._check_payee_address_mismatch(tx_id, tx_docs, home_idx))
            tx_traps = self.evaluate_transaction_traps(tx_id, tx_docs)
            tx_attrs = self.compute_person_attribution(det, tx_docs, tx_sgs)
            verdict = self.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)
            verdict_statuses.append(verdict.get("status", "needs_review"))

            if any(t.get("code") == "disclosed_related_party" for t in tx_traps):
                disclosed_trap_found = True
            if any(t.get("code") == "per_diem_allowance" for t in tx_traps):
                per_diem_trap_found = True

            # Record concrete factual contradictions (fail checks excluding pure person-tag rollups)
            for chk in verdict.get("checks") or []:
                if chk.get("status") == "fail":
                    key = f"{chk.get('code')}:{chk.get('label')}"
                    if key not in seen_contradictions:
                        seen_contradictions.add(key)
                        contradictions.append(
                            {
                                "code": str(chk.get("code") or ""),
                                "label": str(chk.get("label") or ""),
                                "detail": str(chk.get("detail") or ""),
                                "filename": str(chk.get("filename") or ""),
                            }
                        )
                elif chk.get("status") == "pass" and chk.get("label") not in exculpatory_notes:
                    exculpatory_notes.append(str(chk["label"]))

            for attr in tx_attrs:
                if attr.get("person_id") == person_id:
                    implicating_types.update(attr.get("implicating_doc_types") or [])
                    if best_attr is None or CLASS_RANK.get(attr["classification"], -1) > CLASS_RANK.get(
                        best_attr["classification"], -1
                    ):
                        best_attr = attr

        # Check cross-person collusion convergence (escalates, NEVER suppresses!)
        collusion_signals = [
            sig
            for sig in self.detect_collusion_convergence(all_cached_docs)
            if set(sig.get("transaction_ids") or []) & set(pulled_txs)
        ]

        has_factual_contradiction = len(contradictions) > 0
        person_cls = best_attr["classification"] if best_attr else "not_linked"
        person_cls_label = (
            best_attr["classification_label"]
            if best_attr
            else "Not linked to cited entries or documents"
        )
        is_keyer_only = person_cls in ("keyer_only", "referenced")
        # Multi-document guardrail: count ONLY document types on which a check fired against this person (union across
        # the cited entries). Merely citing more files never raises this count.
        indep_docs = len(implicating_types)

        # --- Evaluate Hard Blockers (policy-exception look-alikes and execution-only clerks) ---
        if not has_factual_contradiction:
            if per_diem_trap_found:
                blockers.append(
                    "No factual contradiction found: cited claims match policy-permitted daily travel allowances (no receipt overstatement or bank diversion)."
                )
            else:
                blockers.append(
                    "No factual contradiction found across cited source documents (statistical outlier or control override alone is not proof of fraud)."
                )

        if is_keyer_only:
            blockers.append(
                f"{person_name} is classified as '{person_cls_label}' across cited entries — no personal financial benefit or knowing instigation proven."
            )
        elif person_cls == "not_linked":
            blockers.append(
                f"{person_name} ({person_id}) does not appear as preparer, approver, or evidence-linked suspect on the cited transactions."
            )

        if verdict_statuses and all(s == "likely_not_fraud" for s in verdict_statuses):
            blockers.append(
                "Every inspected transaction in this draft evaluated as 'Likely Not Fraud' (verified bank account, legitimate delivery/policy basis, and zero personal gain)."
            )

        if disclosed_trap_found and not any(
            c["code"] in ("bank_integrity", "approval_override", "expense_receipts") for c in contradictions
        ):
            blockers.append(
                "A formal related-party disclosure exists in disclosures/all.csv and no separate bank diversion or falsification was proven."
            )

        # --- Evaluate Softer Warnings ---
        min_docs = 2 if require_multi_doc else 1
        if indep_docs < min_docs:
            warnings.append(
                f"Only {indep_docs} independent document type(s) linked (recommended: ≥{min_docs} independent sources)."
            )
        if person_cls == "investigate":
            warnings.append(
                f"{person_name} has partial signals ('Needs Review') — verify knowing involvement before submitting."
            )
        elif person_cls == "suspect":
            warnings.append(
                f"{person_name} is 'Suspect', not 'Strong Suspect' — personal benefit (or originating a proven diversion) "
                "and knowing involvement are not both proven; verify before submitting."
            )

        if blockers:
            verdict_code = "high_false_accusation_risk"
        elif warnings:
            verdict_code = "caution"
        else:
            verdict_code = "safe_to_submit"

        can_auto_accuse = (
            not blockers
            and has_factual_contradiction
            and person_cls == "strong_suspect"
            and indep_docs >= min_docs
        )

        return {
            "verdict": verdict_code,
            "can_auto_accuse": can_auto_accuse,
            "person_id": person_id,
            "person_name": person_name,
            "has_factual_contradiction": has_factual_contradiction,
            "contradictions": contradictions,
            "person_classification": person_cls,
            "person_classification_label": person_cls_label,
            "is_keyer_only": is_keyer_only,
            "independent_doc_types": indep_docs,
            "collusion_signals": collusion_signals,
            "blockers": blockers,
            "warnings": warnings,
            "exculpatory_notes": exculpatory_notes[:5],
        }
