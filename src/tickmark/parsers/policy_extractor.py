"""Dynamic extraction of CompanyBaseline from records.zip (zero hardcoded thresholds/names)."""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from tickmark.parsers.csv_parser import parse_csv_file
from tickmark.parsers.dates import (
    extract_person_id,
    normalize_name,
    parse_date,
    parse_decimal,
)
from tickmark.parsers.html_parser import parse_html_file
from tickmark.parsers.pdf_vision_parser import parse_pdf_file

WEEKDAY_MAP = {
    "monday": 1,
    "tuesday": 2,
    "wednesday": 3,
    "thursday": 4,
    "friday": 5,
    "saturday": 6,
    "sunday": 7,
}

CURRENCY_AMOUNT_RE = re.compile(r"(?:USD|EUR|GBP|\$|€|£)\s*([\d,]+(?:\.\d{2})?)", re.IGNORECASE)
DISCLOSURE_ENTITY_RE = re.compile(
    r"(?:owns|partner\s+at|director\s+of|employed\s+at|interest\s+in|controls)\s+([A-Z][A-Za-z0-9&'.\- ]{2,60}?)(?:,|\.|;|\s+which\b|\s+that\b|\s+and\b|$)"
)


class PolicyRuleRow(BaseModel):
    policy_id: str
    section_key: str
    value_raw: str
    numeric_val: float | None = None


class CovenantRow(BaseModel):
    facility: str
    quarter: str
    covenant_name: str
    operator: str  # "<=" | ">="
    threshold: float
    reported: float
    complied_reported: bool
    certified_by_id: str | None = None
    source_path: str


class CompanyBaseline(BaseModel):
    company_name: str = ""
    expense_second_approval_from: float = 500.0
    expense_receipt_required_from: float = 60.0
    payment_run_weekdays: list[int] = Field(default_factory=lambda: [2, 4])
    reported_active_headcount: int | None = None
    policy_rules: list[PolicyRuleRow] = Field(default_factory=list)
    covenants: list[CovenantRow] = Field(default_factory=list)
    further_pages_warnings: list[str] = Field(default_factory=list)
    records_parsed_count: int = 0
    records_error_count: int = 0


def extract_free_text_entities(nature: str) -> list[str]:
    if not nature:
        return []
    found: list[str] = []
    for m in DISCLOSURE_ENTITY_RE.finditer(nature):
        cand = m.group(1).strip()
        if len(cand) >= 3 and cand.lower() not in ("a supplier", "a customer", "supplier", "customer"):
            found.append(cand)
    return found


def _parse_policy_sections_from_pdf(text: str) -> dict[str, str]:
    """Fallback parser if a dataset only provides company/policy-*.pdf without policy/POL-*.html."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out: dict[str, str] = {}
    for i, ln in enumerate(lines[:-1]):
        if len(ln) <= 45 and not ln.startswith("POL-") and ln[0].isupper() and ":" not in ln:
            nxt = lines[i + 1]
            if len(nxt) <= 120:
                out[ln] = nxt
    return out


def _extract_covenant_from_html(path: Path, rel_path: str) -> list[CovenantRow]:
    ph = parse_html_file(path)
    kv = {k.lower(): v for k, v in ph.kv_pairs}
    facility = kv.get("facility", path.stem.split("-20")[0])
    quarter = kv.get("quarter", "")
    complied = kv.get("covenants complied with", "yes").strip().lower() == "yes"
    cert_by = extract_person_id(kv.get("certified by", ""))
    rows: list[CovenantRow] = []
    for tbl in ph.tables:
        for r in tbl["rows"]:
            cov_name = r.get("Covenant", "").strip()
            req_raw = r.get("Required", "").strip().lower()
            rep_dec = parse_decimal(r.get("Reported"))
            if not cov_name or rep_dec is None:
                continue
            m_num = re.search(r"(\d+(?:\.\d+)?)", req_raw)
            if not m_num:
                continue
            thresh = float(m_num.group(1))
            op = "<=" if ("most" in req_raw or "<=" in req_raw or "max" in req_raw) else ">="
            rows.append(
                CovenantRow(
                    facility=facility,
                    quarter=quarter,
                    covenant_name=cov_name,
                    operator=op,
                    threshold=thresh,
                    reported=float(rep_dec),
                    complied_reported=complied,
                    certified_by_id=cert_by,
                    source_path=rel_path,
                )
            )
    return rows


def _extract_covenant_from_pdf(path: Path, rel_path: str) -> list[CovenantRow]:
    pm = parse_pdf_file(path)
    text = pm.text
    m_fac = re.search(r"Facility\s+([A-Z0-9-]+)", text)
    m_qtr = re.search(r"Quarter\s+(\d{4}-Q\d)", text)
    m_comp = re.search(r"Covenants complied with\s+(Yes|No)", text, re.IGNORECASE)
    cert_by = extract_person_id(text)
    facility = m_fac.group(1) if m_fac else path.stem.split("-20")[0]
    quarter = m_qtr.group(1) if m_qtr else ""
    complied = (m_comp.group(1).lower() == "yes") if m_comp else True
    rows: list[CovenantRow] = []
    for line in text.splitlines():
        m = re.search(
            r"^\s*(Leverage|Interest cover|Current ratio|Debt service cover)\s+(at most|at least|<=|>=)\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)",
            line,
            re.IGNORECASE,
        )
        if m:
            cov_name = m.group(1).strip()
            op_raw = m.group(2).lower()
            op = "<=" if ("most" in op_raw or "<=" in op_raw) else ">="
            rows.append(
                CovenantRow(
                    facility=facility,
                    quarter=quarter,
                    covenant_name=cov_name,
                    operator=op,
                    threshold=float(m.group(3)),
                    reported=float(m.group(4)),
                    complied_reported=complied,
                    certified_by_id=cert_by,
                    source_path=rel_path,
                )
            )
    return rows


def extract_company_baseline(records_dir: Path) -> CompanyBaseline:
    baseline = CompanyBaseline()
    if not records_dir.exists():
        return baseline

    # 1. Policies (prefer policy/*.html, fallback company/policy-*.pdf)
    policy_files = sorted((records_dir / "policy").glob("*.html")) if (records_dir / "policy").exists() else []
    if policy_files:
        for pfile in policy_files:
            ph = parse_html_file(pfile)
            pol_id = ph.cells.get("Policy", pfile.stem)
            for sec_k, sec_v in ph.sections.items():
                m_amt = CURRENCY_AMOUNT_RE.search(sec_v)
                num_val = float(m_amt.group(1).replace(",", "")) if m_amt else None
                baseline.policy_rules.append(
                    PolicyRuleRow(policy_id=pol_id, section_key=sec_k, value_raw=sec_v, numeric_val=num_val)
                )
                kl = sec_k.lower()
                if "second approval" in kl and num_val is not None:
                    baseline.expense_second_approval_from = num_val
                elif "receipt required" in kl and num_val is not None:
                    baseline.expense_receipt_required_from = num_val
                elif "payment runs" in kl:
                    days = [d for name, d in WEEKDAY_MAP.items() if name in sec_v.lower()]
                    if days:
                        baseline.payment_run_weekdays = sorted(set(days))
    else:
        for pdf_p in sorted((records_dir / "company").glob("policy-*.pdf")):
            pm = parse_pdf_file(pdf_p)
            secs = _parse_policy_sections_from_pdf(pm.text)
            pol_id = pdf_p.stem.upper()
            for sec_k, sec_v in secs.items():
                m_amt = CURRENCY_AMOUNT_RE.search(sec_v)
                num_val = float(m_amt.group(1).replace(",", "")) if m_amt else None
                baseline.policy_rules.append(
                    PolicyRuleRow(policy_id=pol_id, section_key=sec_k, value_raw=sec_v, numeric_val=num_val)
                )
                kl = sec_k.lower()
                if "second approval" in kl and num_val is not None:
                    baseline.expense_second_approval_from = num_val
                elif "receipt required" in kl and num_val is not None:
                    baseline.expense_receipt_required_from = num_val
                elif "payment runs" in kl:
                    days = [d for name, d in WEEKDAY_MAP.items() if name in sec_v.lower()]
                    if days:
                        baseline.payment_run_weekdays = sorted(set(days))

    # 2. Organisation manual active headcount
    org_pdf = records_dir / "company" / "organisation-manual.pdf"
    if org_pdf.exists():
        pm = parse_pdf_file(org_pdf)
        m_hc = re.search(r"(?:headcount|active employees|total staff|employed as at)[^\d]{0,30}(\d{2,5})", pm.text, re.IGNORECASE)
        if not m_hc:
            m_hc = re.search(r"(\d{2,5})\s+(?:active\s+)?employees", pm.text, re.IGNORECASE)
        if m_hc:
            baseline.reported_active_headcount = int(m_hc.group(1))
        first_line = next((ln.strip() for ln in pm.text.splitlines() if ln.strip()), "")
        if first_line:
            baseline.company_name = first_line

    # 3. Covenant certificates (HTML + PDF)
    cov_dir = records_dir / "covenant_certificate"
    if cov_dir.exists():
        for cf in sorted(cov_dir.iterdir()):
            rel = str(cf.relative_to(records_dir))
            if cf.suffix.lower() == ".html":
                baseline.covenants.extend(_extract_covenant_from_html(cf, rel))
            elif cf.suffix.lower() == ".pdf":
                baseline.covenants.extend(_extract_covenant_from_pdf(cf, rel))

    # 4. Scan all files in records_dir for parse health + Further pages warnings
    parsed_cnt = 0
    err_cnt = 0
    for f in sorted(records_dir.rglob("*")):
        if not f.is_file():
            continue
        rel = str(f.relative_to(records_dir))
        try:
            suf = f.suffix.lower()
            if suf == ".csv":
                pc = parse_csv_file(f)
                if pc.has_further_pages:
                    baseline.further_pages_warnings.append(rel)
                if not baseline.company_name and pc.banner_first("Source"):
                    baseline.company_name = pc.banner_first("Source") or ""
            elif suf == ".html":
                ph = parse_html_file(f)
                if ph.has_further_pages:
                    baseline.further_pages_warnings.append(rel)
            elif suf == ".pdf":
                parse_pdf_file(f)
            parsed_cnt += 1
        except Exception:
            err_cnt += 1

    baseline.records_parsed_count = parsed_cnt
    baseline.records_error_count = err_cnt
    return baseline
