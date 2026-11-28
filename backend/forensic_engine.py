"""Scalable DuckDB Forensic Detection Engine (handles 1M+ ledger lines in ~1-2s, ZERO PBC cost)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from backend.dataset_loader import DatasetStore
from backend.doc_parser import extract_document_content


def _lead_id(category: str, key: str) -> str:
    h = hashlib.sha1(f"{category}:{key}".encode()).hexdigest()[:10]
    return f"{category}-{h}"


class ForensicEngine:
    """Runs 14 generalizable forensic detectors over the free ledger + company records."""

    def __init__(self, store: DatasetStore):
        self.store = store
        self.con = store.connect()
        self._disclosures_by_supplier: dict[str, list[dict[str, str]]] = {}
        self._disclosures_by_person: dict[str, list[dict[str, str]]] = {}
        self._staff_by_empno: dict[str, dict[str, str]] = {}
        self._staff_by_pid: dict[str, dict[str, str]] = {}
        self._policy_thresholds: dict[str, float] = {
            "expense_second_approval": 500.0,
            "expense_receipt_limit": 60.0,
            "goods_auto_match_limit": 25000.0,
        }
        self._load_lookups()
        self._parse_policy_thresholds()

    def _parse_policy_thresholds(self) -> None:
        """Dynamically parse policy thresholds from records/policy/POL-*.html and authority_matrix."""
        pol_exp = self.store.records_dir / "policy" / "POL-EXP.html"
        if pol_exp.exists():
            txt = extract_document_content(pol_exp, run_ai_semantic=False).get("text", "")
            m_sec = re.search(r"Second approval from\s*[\n|:]+\s*(?:USD|\$)?\s*([\d,]+\.\d{2})", txt, re.I)
            m_rec = re.search(r"Receipt required from\s*[\n|:]+\s*(?:USD|\$)?\s*([\d,]+\.\d{2})", txt, re.I)
            if m_sec:
                self._policy_thresholds["expense_second_approval"] = float(m_sec.group(1).replace(",", ""))
            if m_rec:
                self._policy_thresholds["expense_receipt_limit"] = float(m_rec.group(1).replace(",", ""))

        # Empirically infer the ERP's exact goods 3-way auto-match ceiling directly from auto-matched AP entries!
        auto_max = self.con.execute(
            """
            SELECT MAX(e.total_debit)
            FROM entries e
            JOIN suppliers s ON LOWER(TRIM(REGEXP_EXTRACT(e.memo, '^(.*?)\\s+inv\\s+', 1))) = LOWER(s.name)
            WHERE e.source = 'Accounts Payable' AND e.approver = '' AND LOWER(COALESCE(s.category, '')) = 'goods'
            """
        ).fetchone()
        if auto_max and auto_max[0]:
            # Round up to nearest $5,000 tier (e.g. 24,987 -> 25,000)
            inferred = float(int((float(auto_max[0]) + 4999) // 5000) * 5000)
            if inferred >= 5000:
                self._policy_thresholds["goods_auto_match_limit"] = inferred

        lims = [
            float(r[0])
            for r in self.con.execute(
                "SELECT DISTINCT approval_limit FROM authority_matrix WHERE approval_limit > 0 AND approval_limit < 1e12 ORDER BY 1"
            ).fetchall()
        ]
        if lims:
            self._policy_thresholds["authority_tiers"] = lims[:6]  # type: ignore[assignment]

    def _load_lookups(self) -> None:
        for row in self.con.execute(
            "SELECT person_id, employee_no, name, title, department, site, manager_id FROM staff"
        ).fetchall():
            rec = {
                "person_id": row[0],
                "employee_no": row[1],
                "name": row[2],
                "title": row[3],
                "department": row[4],
                "site": row[5],
                "manager_id": row[6],
            }
            if row[1]:
                self._staff_by_empno[row[1]] = rec
            if row[0]:
                self._staff_by_pid[row[0]] = rec

        for row in self.con.execute(
            "SELECT filed_on, employee_raw, person_id, supplier_name, supplier_id, nature FROM disclosures"
        ).fetchall():
            rec = {
                "filed_on": row[0],
                "employee_raw": row[1],
                "person_id": row[2],
                "supplier_name": row[3],
                "supplier_id": row[4],
                "nature": row[5],
            }
            if row[3] and row[3] != "-":
                self._disclosures_by_supplier.setdefault(row[3].lower(), []).append(rec)
            if row[2]:
                self._disclosures_by_person.setdefault(row[2], []).append(rec)

    def run_all(self) -> list[dict[str, Any]]:
        leads: list[dict[str, Any]] = []
        detectors = [
            self._detect_goods_three_way_match_failures,
            self._detect_hourly_flat_payroll,
            self._detect_rush_supplier_payments,
            self._detect_duplicate_payments,
            self._detect_off_schedule_payments,
            self._detect_split_purchases,
            self._detect_unknown_or_spiking_vendors,
            self._detect_ghost_or_anomalous_payroll,
            self._detect_payroll_salary_outliers,
            self._detect_expense_claim_anomalies,
            self._detect_period_end_revenue_reversals,
            self._detect_unshipped_or_spike_revenue,
            self._detect_expense_capitalization,
            self._detect_inventory_shrinkage_and_stock_counts,
            self._detect_doa_and_delegation_violations,
            self._detect_unusual_manual_journals_and_wires,
            self._detect_price_drift_suppliers,
            self._detect_mdl_account_pair_surprise,
            self._detect_covenant_pressure_and_distance,
        ]
        with self.store.lock:
            for det in detectors:
                try:
                    leads.extend(det())
                except Exception as exc:
                    leads.append(
                        {
                            "lead_id": _lead_id("detector_error", det.__name__),
                            "category": "detector_error",
                            "title": f"Detector error in {det.__name__}",
                            "severity": "low",
                            "score": 1,
                            "materiality": 0.0,
                            "description": str(exc),
                            "involved_entities": {},
                            "declared_disclosure": None,
                            "recommended_pbc_ids": [],
                            "all_transaction_ids": [],
                            "free_records_refs": [],
                        }
                    )

            # Value-of-Information (VoI) Diagnosticity Entry Picker:
            # Ensure recommended_pbc_ids[0] is the most informative entry (linked payment, override, or tweaked suffix!)
            self._apply_voi_diagnosticity_picker(leads)

        leads.sort(key=lambda x: (-x["score"], -x["materiality"]))
        return leads

    def _apply_voi_diagnosticity_picker(self, leads: list[dict[str, Any]]) -> None:
        """Greedy Value-of-Information picker: prefer the entry whose 1-unit PBC bundle settles the most hypotheses."""
        all_candidates = list(
            {
                eid
                for l in leads
                for eid in (l.get("recommended_pbc_ids") or [])[:3] + (l.get("all_transaction_ids") or [])[:6]
                if eid
            }
        )
        if not all_candidates:
            return
        # Batch-load entry metadata once from DuckDB
        placeholders = ",".join("?" for _ in all_candidates)
        meta_rows = self.con.execute(
            f"""
            SELECT entry_id, posting_date, source, doc_num, memo, total_debit, preparer_id, approver_id
            FROM entries WHERE entry_id IN ({placeholders})
            """,
            all_candidates,
        ).fetchall()
        meta = {r[0]: r for r in meta_rows}

        # Check which doc_nums have a linked Cash Disbursement payment entry
        doc_nums = list({r[3] for r in meta_rows if r[3]})
        paid_docs: set[str] = set()
        if doc_nums:
            paid_rows = self.con.execute(
                """
                SELECT TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num
                FROM entries WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
                """
            ).fetchall()
            paid_docs = {r[0] for r in paid_rows if r[0]}

        for lead in leads:
            cands = list(dict.fromkeys((lead.get("recommended_pbc_ids") or []) + (lead.get("all_transaction_ids") or [])[:6]))
            if len(cands) <= 1:
                continue

            def voi_score(eid: str) -> tuple[float, float]:
                r = meta.get(eid)
                if not r:
                    return (0.0, 0.0)
                _, dt, src, doc_num, memo, amt, pid, aid = r
                s = 0.0
                if eid in (lead.get("recommended_pbc_ids") or []):
                    s += 1.5  # respect detector-specific primary pick unless another is clearly more diagnostic
                if doc_num and doc_num in paid_docs:
                    s += 3.0  # linked invoice + disbursement resolves payment trail in 1 pull!
                if pid and pid == aid:
                    s += 3.0  # self-approval override
                if doc_num and any(doc_num.endswith(suf) for suf in ("R", "-1", "-A", "/2")):
                    s += 2.5  # tweaked-suffix duplicate invoice
                if src == "Accounts Payable" and aid and amt < self._policy_thresholds["goods_auto_match_limit"]:
                    s += 2.0  # manual approval on <$25k invoice (3-way match failure!)
                if src == "General" and (memo or "").startswith("Wire payment -"):
                    s += 2.0  # direct wire carries wire_instruction + payee_setup + bank_statement
                return (s, float(amt or 0.0))

            ranked = sorted(cands, key=voi_score, reverse=True)
            lead["recommended_pbc_ids"] = ranked[: max(1, len(lead.get("recommended_pbc_ids") or [1]))]

    # ------------------------------------------------------------------
    # 0a. Goods 3-Way Match Failures (<$25k Goods AP Requiring Manual Approval + Fast Payment!)
    # ------------------------------------------------------------------
    def _detect_goods_three_way_match_failures(self) -> list[dict[str, Any]]:
        limit = self._policy_thresholds["goods_auto_match_limit"]
        rows = self.con.execute(
            f"""
            WITH ap AS (
                SELECT
                    e.entry_id,
                    e.posting_date,
                    e.doc_num,
                    TRIM(REGEXP_EXTRACT(e.memo, '^(.*?)\\s+inv\\s+', 1)) AS supp,
                    e.total_debit AS amt,
                    e.preparer, e.approver
                FROM entries e
                WHERE e.source = 'Accounts Payable'
                  AND e.memo LIKE '% inv %'
                  AND e.total_debit < {limit}
                  AND e.approver != ''
                  AND e.doc_num NOT LIKE '%R'
                  AND e.doc_num NOT LIKE '%-1'
                  AND e.doc_num NOT LIKE '%-A'
                  AND e.doc_num NOT LIKE '%/2'
                  AND e.memo NOT LIKE 'Void duplicate%'
            ),
            pay AS (
                SELECT
                    TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supp,
                    TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num,
                    MIN(posting_date) AS pay_dt,
                    MIN(entry_id) AS pay_eid
                FROM entries
                WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
                GROUP BY 1, 2
            )
            SELECT
                a.supp,
                COUNT(*) AS fail_cnt,
                ROUND(SUM(a.amt), 2) AS total_amt,
                ROUND(AVG(DATEDIFF('day', a.posting_date, p.pay_dt)), 1) AS avg_lag,
                MIN(DATEDIFF('day', a.posting_date, p.pay_dt)) AS min_lag,
                LIST(DISTINCT a.approver) AS apprs,
                LIST(a.entry_id ORDER BY DATEDIFF('day', a.posting_date, p.pay_dt) ASC NULLS LAST, a.amt DESC) AS ap_eids,
                LIST(p.pay_eid ORDER BY DATEDIFF('day', a.posting_date, p.pay_dt) ASC NULLS LAST, a.amt DESC) AS pay_eids
            FROM ap a
            JOIN suppliers s ON LOWER(a.supp) = LOWER(s.name)
            LEFT JOIN pay p ON a.supp = p.supp AND a.doc_num = p.inv_num
            WHERE LOWER(COALESCE(s.category, '')) = 'goods'
            GROUP BY a.supp
            HAVING COUNT(*) >= 2 AND COALESCE(AVG(DATEDIFF('day', a.posting_date, p.pay_dt)), 30) <= 10
            ORDER BY avg_lag ASC NULLS LAST, fail_cnt DESC
            LIMIT 12
            """
        ).fetchall()

        leads = []
        for supp, cnt, tot, avg_lag, min_lag, apprs, ap_eids, pay_eids in rows:
            disc = self._disclosures_by_supplier.get(supp.lower())
            score = 96 if (avg_lag is not None and avg_lag <= 4) else (91 if (avg_lag is not None and avg_lag <= 7) else 84)
            if disc:
                score -= 14
            pay_clean = [p for p in (pay_eids or []) if p]
            leads.append(
                {
                    "lead_id": _lead_id("three_way_match_fail", supp),
                    "category": "fictitious_receipt",
                    "title": f"Goods 3-way match bypass + rush pay: {supp} ({cnt}x manually approved, avg {avg_lag}d pay)",
                    "severity": "critical" if score >= 90 else "high",
                    "score": score,
                    "materiality": float(tot or 0),
                    "description": (
                        f"Goods supplier '{supp}' had {cnt} invoice(s) under $25,000 that failed automated 3-way match "
                        f"(requiring manual approval by {', '.join(apprs)}) AND were rushed to payment in an average of {avg_lag} days "
                        f"(min {min_lag}d; total ${tot:,.2f}). Classic fictitious goods receipt / missing stores log + hijacked payee bank account signal!"
                    ),
                    "involved_entities": {"supplier": supp, "approvers": apprs},
                    "declared_disclosure": disc,
                    "recommended_pbc_ids": [ap_eids[0]],
                    "all_transaction_ids": (ap_eids[:15] + pay_clean[:15])[:30],
                    "free_records_refs": ["company/supplier-list.csv", "policy/POL-PROC.html", "policy/POL-PAY.html"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 0b. Flat-Pay Hourly Ghost Employees (zero pay variance in hourly roles!)
    # ------------------------------------------------------------------
    def _detect_hourly_flat_payroll(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH slips AS (
                SELECT
                    entry_id,
                    posting_date,
                    REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                    ROUND(SUM(CASE WHEN account_clean LIKE 'WAGES%' THEN debit ELSE 0 END), 2) AS gross
                FROM ledger
                WHERE source = 'Payroll'
                GROUP BY entry_id, posting_date, emp_no
            ),
            emp_var AS (
                SELECT
                    s.emp_no,
                    st.person_id, st.name, st.title, st.department,
                    COUNT(*) AS n_slips,
                    COUNT(DISTINCT s.gross) AS n_distinct_gross,
                    ROUND(MEDIAN(s.gross), 2) AS med_gross,
                    ROUND(SUM(s.gross), 2) AS tot_gross,
                    MIN(s.posting_date)::VARCHAR AS fdt,
                    MAX(s.posting_date)::VARCHAR AS ldt,
                    LIST(s.entry_id ORDER BY s.posting_date DESC) AS eids
                FROM slips s
                JOIN staff st ON s.emp_no = st.employee_no
                GROUP BY s.emp_no, st.person_id, st.name, st.title, st.department
                HAVING COUNT(*) >= 3
            ),
            title_var AS (
                SELECT
                    title,
                    COUNT(*) AS n_peers,
                    AVG(CASE WHEN n_distinct_gross = n_slips THEN 1.0 ELSE 0.0 END) AS pct_variable_peers
                FROM emp_var
                GROUP BY title
            )
            SELECT
                e.emp_no, e.person_id, e.name, e.title, e.department,
                e.n_slips, e.n_distinct_gross, e.med_gross, e.tot_gross,
                e.fdt, e.ldt, e.eids, ROUND(t.pct_variable_peers * 100, 1) AS peer_var_pct
            FROM emp_var e
            JOIN title_var t ON e.title = t.title
            WHERE t.n_peers >= 5
              AND t.pct_variable_peers >= 0.75
              AND e.n_distinct_gross <= 2
            ORDER BY e.tot_gross DESC
            LIMIT 15
            """
        ).fetchall()

        leads = []
        for emp_no, pid, name, title, dept, n_slips, n_dist, med_g, tot_g, fdt, ldt, eids, peer_pct in rows:
            leads.append(
                {
                    "lead_id": _lead_id("flat_hourly_ghost", emp_no),
                    "category": "ghost_payroll",
                    "title": f"Flat-pay ghost risk in variable role: {name} ({title}, {n_dist} unique pay amt across {n_slips} slips)",
                    "severity": "critical",
                    "score": 97,
                    "materiality": float(tot_g or 0),
                    "description": (
                        f"{name} ({pid}, #{emp_no}, {title}, {dept}) received flat gross pay of ${med_g:,.2f} "
                        f"({n_dist} distinct amount(s) across {n_slips} monthly runs, {fdt}–{ldt}, total ${tot_g:,.2f}), "
                        f"whereas {peer_pct}% of peers with title '{title}' have variable monthly pay. "
                        f"Extremely high-precision ghost employee signal! Check entry_change_history (who created {pid}) and payee_setup (First payment link)."
                    ),
                    "involved_entities": {"person_id": pid, "employee_no": emp_no, "name": name, "title": title, "department": dept},
                    "declared_disclosure": self._disclosures_by_person.get(pid),
                    "recommended_pbc_ids": [eids[0]],
                    "all_transaction_ids": eids[:24],
                    "free_records_refs": ["company/staff-directory.csv", "policy/POL-PAY.html", "access_rights/all.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 1. Rush / Early Supplier Payments (classic undisclosed vendor / kickback signal!)
    # ------------------------------------------------------------------
    def _detect_rush_supplier_payments(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH ap AS (
                SELECT
                    entry_id AS ap_entry,
                    posting_date AS inv_date,
                    doc_num AS inv_num,
                    TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    total_debit AS amount,
                    preparer, approver
                FROM entries
                WHERE source = 'Accounts Payable' AND memo LIKE '% inv %'
            ),
            pay AS (
                SELECT
                    entry_id AS pay_entry,
                    posting_date AS pay_date,
                    doc_num AS pay_ref,
                    TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num,
                    total_debit AS pay_amount,
                    preparer AS pay_prep, approver AS pay_appr
                FROM entries
                WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
            ),
            joined AS (
                SELECT
                    ap.supplier_name,
                    ap.inv_num,
                    ap.ap_entry,
                    pay.pay_entry,
                    ap.inv_date,
                    pay.pay_date,
                    DATEDIFF('day', ap.inv_date, pay.pay_date) AS days_to_pay,
                    ap.amount
                FROM ap
                JOIN pay ON ap.supplier_name = pay.supplier_name AND ap.inv_num = pay.inv_num
            )
            SELECT
                supplier_name,
                COUNT(*) AS paid_count,
                SUM(CASE WHEN days_to_pay BETWEEN 0 AND 10 THEN 1 ELSE 0 END) AS fast_count,
                ROUND(AVG(days_to_pay), 1) AS avg_days,
                MIN(days_to_pay) AS min_days,
                ROUND(SUM(amount), 2) AS total_amount,
                LIST(ap_entry ORDER BY days_to_pay ASC, amount DESC) AS ap_entries,
                LIST(pay_entry ORDER BY days_to_pay ASC, amount DESC) AS pay_entries
            FROM joined
            GROUP BY supplier_name
            HAVING (AVG(days_to_pay) < 14 AND COUNT(*) >= 2)
                OR (SUM(CASE WHEN days_to_pay BETWEEN 0 AND 7 THEN 1 ELSE 0 END) >= 3)
            ORDER BY avg_days ASC, total_amount DESC
            LIMIT 25
            """
        ).fetchall()

        leads = []
        for supp, cnt, fast_cnt, avg_d, min_d, tot, ap_list, pay_list in rows:
            disc = self._disclosures_by_supplier.get(supp.lower())
            # Score higher if NOT disclosed and very fast payment
            base_score = 92 if avg_d <= 8 else (84 if avg_d <= 12 else 74)
            if disc:
                base_score -= 18  # Could be innocent declared relationship, still worth flagging clearly!
            rec_ids = [ap_list[0]] + ([pay_list[0]] if pay_list else [])
            all_ids = (ap_list[:15] + pay_list[:15])[:30]
            leads.append(
                {
                    "lead_id": _lead_id("rush_payment", supp),
                    "category": "rush_payment",
                    "title": f"Rush AP payments to {supp} (avg {avg_d}d vs 30d terms)",
                    "severity": "critical" if base_score >= 88 else "high",
                    "score": base_score,
                    "materiality": float(tot or 0),
                    "description": (
                        f"Supplier '{supp}' had {cnt} matched invoices paid in an average of {avg_d} days "
                        f"(min {min_d}d; {fast_cnt} paid within 10 days) totaling ${tot:,.2f}. "
                        f"Fast payment of a supplier is a classic indicator of an employee-owned vendor, kickback, or payment override. "
                        + (f"NOTE: Related-party disclosure exists on file ({disc[0]['employee_raw']})." if disc else "No outside interest disclosed in disclosures/all.csv.")
                    ),
                    "involved_entities": {"supplier": supp, "disclosure": disc},
                    "declared_disclosure": disc,
                    "recommended_pbc_ids": rec_ids[:1],  # Request AP invoice entry first (1 unit!) to get PO + Invoice + Goods Receipt + Registry + Correspondence!
                    "all_transaction_ids": all_ids,
                    "free_records_refs": ["company/supplier-list.csv", "disclosures/all.csv", "policy/POL-PROC.html", "policy/POL-PAY.html"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 2. Duplicate Payments (same supplier+invoice paid >=2x, or same supplier+amount within 14d)
    # ------------------------------------------------------------------
    def _detect_duplicate_payments(self) -> list[dict[str, Any]]:
        leads = []
        # 2a. Exact same supplier + invoice number paid multiple times in Cash Disbursements
        rows = self.con.execute(
            """
            WITH pay AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    memo,
                    TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num,
                    total_debit AS amount,
                    preparer, preparer_id, approver, approver_id
                FROM entries
                WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
            )
            SELECT
                supplier_name,
                inv_num,
                COUNT(*) AS pay_count,
                ROUND(SUM(amount), 2) AS total_paid,
                ROUND(MIN(amount), 2) AS single_amt,
                MIN(posting_date)::VARCHAR AS first_date,
                MAX(posting_date)::VARCHAR AS last_date,
                LIST(entry_id ORDER BY posting_date) AS entry_ids,
                LIST(DISTINCT preparer) AS preparers
            FROM pay
            GROUP BY supplier_name, inv_num
            HAVING COUNT(*) >= 2
            ORDER BY total_paid DESC
            LIMIT 30
            """
        ).fetchall()

        # Group by supplier so we don't spam 10 leads for one duplicate-payment perpetrator
        by_supp: dict[str, list[Any]] = {}
        for r in rows:
            by_supp.setdefault(r[0], []).append(r)

        for supp, items in by_supp.items():
            total_dup = sum(x[3] - x[4] for x in items)
            all_ids = [eid for x in items for eid in x[7]]
            rec = items[0][7][:2]
            preps = sorted({p for x in items for p in x[8]})
            leads.append(
                {
                    "lead_id": _lead_id("duplicate_payment", supp),
                    "category": "duplicate_payment",
                    "title": f"Duplicate invoice payments to {supp} ({len(items)} invoice(s) paid twice)",
                    "severity": "critical" if len(items) >= 2 or total_dup >= 5000 else "high",
                    "score": min(96, 85 + len(items) * 3),
                    "materiality": round(total_dup, 2),
                    "description": (
                        f"Supplier '{supp}' has {len(items)} invoice(s) paid multiple times in Cash Disbursements "
                        f"(excess paid: ${total_dup:,.2f}). Sample: inv {items[0][1]} paid {items[0][2]}x on {items[0][5]} & {items[0][6]} (${items[0][4]:,.2f}). "
                        f"Preparers: {', '.join(preps)}. Check if duplicate check was overridden or diverted to a different bank account, vs an honest mistake reversed later."
                    ),
                    "involved_entities": {"supplier": supp, "preparers": preps},
                    "declared_disclosure": self._disclosures_by_supplier.get(supp.lower()),
                    "recommended_pbc_ids": rec[:2],
                    "all_transaction_ids": all_ids[:40],
                    "free_records_refs": ["policy/POL-PAY.html", "access_rights/all.csv", "company/supplier-list.csv"],
                }
            )

        # 2b. Same supplier + exact same amount within 21 days with DIFFERENT/tweaked invoice numbers, EXCLUDING voided entries!
        rows_amt = self.con.execute(
            """
            WITH ap AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    ROUND(total_debit, 2) AS amount,
                    preparer, approver
                FROM entries
                WHERE source = 'Accounts Payable' AND memo LIKE '% inv %'
                  AND memo NOT LIKE 'Void duplicate%' AND memo NOT LIKE 'Correction of%'
                  AND total_debit >= 200
            ),
            voids AS (
                SELECT memo FROM entries
                WHERE source = 'Accounts Payable' AND (memo LIKE 'Void duplicate%' OR memo LIKE 'Correction of%')
            ),
            pay AS (
                SELECT
                    TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num
                FROM entries
                WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
            ),
            pairs AS (
                SELECT
                    a.supplier_name,
                    a.amount,
                    a.entry_id AS e1, b.entry_id AS e2,
                    a.doc_num AS d1, b.doc_num AS d2,
                    a.posting_date AS dt1, b.posting_date AS dt2,
                    a.preparer AS p1, b.preparer AS p2,
                    CASE WHEN b.doc_num LIKE '%R' OR b.doc_num LIKE '%-1' OR b.doc_num LIKE '%-A'
                           OR b.doc_num LIKE '%/2' OR b.doc_num LIKE 'R-%' OR b.doc_num LIKE 'A-%'
                           OR b.doc_num LIKE 'CR-%' THEN 1 ELSE 0 END AS is_tweaked,
                    (SELECT COUNT(*) FROM pay WHERE pay.supplier_name = b.supplier_name AND pay.inv_num = b.doc_num) AS paid2
                FROM ap a
                JOIN ap b
                  ON a.supplier_name = b.supplier_name
                 AND a.amount = b.amount
                 AND a.entry_id < b.entry_id
                 AND ABS(DATEDIFF('day', a.posting_date, b.posting_date)) <= 21
                WHERE NOT EXISTS (SELECT 1 FROM voids v WHERE v.memo LIKE '%' || b.doc_num || '%' OR v.memo LIKE '%' || a.doc_num || '%')
            )
            SELECT
                supplier_name,
                COUNT(*) AS pair_count,
                SUM(is_tweaked) AS tweaked_count,
                SUM(CASE WHEN paid2 >= 1 THEN 1 ELSE 0 END) AS paid_count,
                ROUND(SUM(amount), 2) AS dup_value,
                LIST(e2 ORDER BY is_tweaked DESC, amount DESC) AS e2s,
                LIST(e1 ORDER BY is_tweaked DESC, amount DESC) AS e1s,
                LIST(d1 || ' vs ' || d2) AS inv_pairs,
                LIST(DISTINCT p2) AS preps
            FROM pairs
            GROUP BY supplier_name
            HAVING SUM(is_tweaked) >= 1 OR (COUNT(*) >= 3 AND SUM(CASE WHEN paid2 >= 1 THEN 1 ELSE 0 END) >= 3)
            ORDER BY tweaked_count DESC, dup_value DESC
            LIMIT 20
            """
        ).fetchall()
        for supp, cnt, tweaked_cnt, paid_cnt, val, e2s, e1s, inv_pairs, preps in rows_amt:
            if supp in by_supp:
                continue
            score = min(96, 86 + tweaked_cnt * 2) if tweaked_cnt > 0 else min(84, 72 + cnt * 2)
            leads.append(
                {
                    "lead_id": _lead_id("duplicate_ap_amount", supp),
                    "category": "duplicate_payment",
                    "title": f"Unvoided duplicate/tweaked AP invoices for {supp} ({tweaked_cnt} tweaked, {paid_cnt} paid)",
                    "severity": "critical" if tweaked_cnt >= 2 else "high",
                    "score": score,
                    "materiality": float(val or 0),
                    "description": (
                        f"Supplier '{supp}' has {cnt} unvoided pairs of identical-amount AP invoices within 21 days "
                        f"({tweaked_cnt} with tweaked invoice suffixes like R/-1/-A//2; {paid_cnt} actually disbursed; excess ${val:,.2f}). "
                        f"Sample pairs: {', '.join(inv_pairs[:3])}. Preparers: {', '.join(preps)}. "
                        f"Request the reissued/tweaked entry ({e2s[0]}) to inspect dup_check override, bank_notice diversion, and correspondence."
                    ),
                    "involved_entities": {"supplier": supp, "preparers": preps},
                    "declared_disclosure": self._disclosures_by_supplier.get(supp.lower()),
                    "recommended_pbc_ids": [e2s[0]],
                    "all_transaction_ids": (e2s[:15] + e1s[:15])[:30],
                    "free_records_refs": ["policy/POL-PAY.html", "company/supplier-list.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 3. Off-Schedule Payment Runs (POL-PAY specifies Tuesday & Thursday!)
    # ------------------------------------------------------------------
    def _detect_off_schedule_payments(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH pay AS (
                SELECT
                    entry_id,
                    posting_date,
                    DAYNAME(posting_date) AS dow,
                    doc_num,
                    memo,
                    TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    total_debit AS amount,
                    preparer, approver
                FROM entries
                WHERE source = 'Cash Disbursements'
            ),
            dow_counts AS (
                SELECT dow, COUNT(*) AS cnt FROM pay GROUP BY dow
            ),
            total_cnt AS (SELECT COUNT(*) AS n FROM pay)
            SELECT
                p.supplier_name,
                COUNT(*) AS off_cnt,
                ROUND(SUM(p.amount), 2) AS total_amt,
                LIST(DISTINCT p.dow) AS dows,
                LIST(DISTINCT p.preparer) AS preps,
                LIST(p.entry_id ORDER BY p.amount DESC) AS entry_ids
            FROM pay p
            JOIN dow_counts dc ON p.dow = dc.dow
            CROSS JOIN total_cnt tc
            WHERE dc.cnt * 1.0 / tc.n < 0.05
            GROUP BY p.supplier_name
            ORDER BY total_amt DESC
            LIMIT 15
            """
        ).fetchall()

        leads = []
        for supp, cnt, amt, dows, preps, eids in rows:
            label = supp or "Unknown supplier"
            leads.append(
                {
                    "lead_id": _lead_id("off_schedule_payment", label),
                    "category": "off_schedule_payment",
                    "title": f"Off-schedule payment run(s) to {label} on {', '.join(dows)} ({cnt}x)",
                    "severity": "high" if cnt >= 2 or amt >= 10000 else "medium",
                    "score": min(91, 78 + cnt * 3),
                    "materiality": float(amt or 0),
                    "description": (
                        f"{cnt} Cash Disbursement(s) totaling ${amt:,.2f} to '{label}' occurred on rare payment day(s) ({', '.join(dows)}), "
                        f"outside standard payment run days (POL-PAY: Tuesday & Thursday). Preparer(s): {', '.join(preps)}."
                    ),
                    "involved_entities": {"supplier": label, "preparers": preps},
                    "declared_disclosure": self._disclosures_by_supplier.get(label.lower()),
                    "recommended_pbc_ids": eids[:1],
                    "all_transaction_ids": eids[:30],
                    "free_records_refs": ["policy/POL-PAY.html"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 4. Split Purchases / Structuring Just Below Approval Thresholds ($5k, $10k, $25k, $50k)
    # ------------------------------------------------------------------
    def _detect_split_purchases(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH ap AS (
                SELECT
                    entry_id,
                    posting_date,
                    DATE_TRUNC('week', posting_date) AS wk,
                    TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    total_debit AS amount,
                    approver, approver_id
                FROM entries
                WHERE source = 'Accounts Payable' AND memo LIKE '% inv %'
            ),
            near_thresh AS (
                SELECT *,
                    CASE
                        WHEN amount BETWEEN 4200 AND 4999.99 THEN 5000
                        WHEN amount BETWEEN 8500 AND 9999.99 THEN 10000
                        WHEN amount BETWEEN 22000 AND 24999.99 THEN 25000
                        WHEN amount BETWEEN 44000 AND 49999.99 THEN 50000
                        ELSE 0
                    END AS threshold
                FROM ap
            ),
            wk_agg AS (
                SELECT
                    supplier_name,
                    threshold,
                    wk,
                    COUNT(*) AS cnt_in_wk,
                    ROUND(SUM(amount), 2) AS wk_sum,
                    LIST(entry_id ORDER BY posting_date) AS eids,
                    LIST(DISTINCT approver) AS approvers
                FROM near_thresh
                WHERE threshold > 0
                GROUP BY supplier_name, threshold, wk
                HAVING COUNT(*) >= 2 AND SUM(amount) > threshold
            )
            SELECT
                supplier_name,
                threshold,
                COUNT(*) AS split_weeks,
                SUM(cnt_in_wk) AS total_invoices,
                ROUND(SUM(wk_sum), 2) AS total_amount,
                FLATTEN(LIST(eids)) AS all_eids,
                FLATTEN(LIST(approvers)) AS all_apprs
            FROM wk_agg
            GROUP BY supplier_name, threshold
            HAVING COUNT(*) >= 2 OR SUM(cnt_in_wk) >= 3
            ORDER BY total_invoices DESC, total_amount DESC
            LIMIT 15
            """
        ).fetchall()

        leads = []
        for supp, thresh, wks, cnt, amt, eids, apprs in rows:
            uniq_apprs = sorted({a for a in apprs if a})
            leads.append(
                {
                    "lead_id": _lead_id("split_purchases", f"{supp}:{thresh}"),
                    "category": "split_purchases",
                    "title": f"Possible split purchases to {supp} under ${thresh:,} limit ({cnt} invoices across {wks} wks)",
                    "severity": "high" if wks >= 3 or cnt >= 4 else "medium",
                    "score": min(89, 72 + wks * 4 + cnt),
                    "materiality": float(amt or 0),
                    "description": (
                        f"{cnt} invoices to '{supp}' fell just below the ${thresh:,} authority threshold in the same week "
                        f"({wks} distinct weeks, combined ${amt:,.2f}). Approvers on ledger: {', '.join(uniq_apprs) or 'none/auto-matched'}."
                    ),
                    "involved_entities": {"supplier": supp, "approvers": uniq_apprs},
                    "declared_disclosure": self._disclosures_by_supplier.get(supp.lower()),
                    "recommended_pbc_ids": eids[:2],
                    "all_transaction_ids": eids[:30],
                    "free_records_refs": ["authority_matrix/all.csv", "policy/POL-PROC.html", "policy/POL-DOA.html"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 5. Unknown Vendors (not in supplier-list.csv) or Unusually High Single-Supplier Spend
    # ------------------------------------------------------------------
    def _detect_unknown_or_spiking_vendors(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH ap AS (
                SELECT
                    entry_id,
                    posting_date,
                    TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    total_debit AS amount,
                    preparer, approver
                FROM entries
                WHERE source = 'Accounts Payable' AND memo LIKE '% inv %'
            )
            SELECT
                ap.supplier_name,
                COUNT(*) AS cnt,
                ROUND(SUM(ap.amount), 2) AS total_amt,
                MIN(ap.posting_date)::VARCHAR AS first_dt,
                MAX(ap.posting_date)::VARCHAR AS last_dt,
                LIST(ap.entry_id ORDER BY ap.amount DESC) AS eids
            FROM ap
            LEFT JOIN suppliers s ON LOWER(ap.supplier_name) = LOWER(s.name)
            WHERE s.name IS NULL AND ap.supplier_name != ''
              AND ap.supplier_name NOT LIKE 'Void duplicate%'
              AND ap.supplier_name NOT LIKE 'Correction of%'
            GROUP BY ap.supplier_name
            ORDER BY total_amt DESC
            LIMIT 20
            """
        ).fetchall()

        leads = []
        for supp, cnt, amt, fdt, ldt, eids in rows:
            leads.append(
                {
                    "lead_id": _lead_id("unknown_vendor", supp),
                    "category": "unknown_vendor",
                    "title": f"Unlisted supplier '{supp}' in AP ({cnt} invoices, ${amt:,.2f})",
                    "severity": "critical",
                    "score": 93,
                    "materiality": float(amt or 0),
                    "description": (
                        f"Supplier '{supp}' appears in {cnt} AP entries (${amt:,.2f}, {fdt} to {ldt}) "
                        f"but is NOT in company/supplier-list.csv! Strong phantom/unvetted vendor signal."
                    ),
                    "involved_entities": {"supplier": supp},
                    "declared_disclosure": self._disclosures_by_supplier.get(supp.lower()),
                    "recommended_pbc_ids": eids[:1],
                    "all_transaction_ids": eids[:30],
                    "free_records_refs": ["company/supplier-list.csv", "policy/POL-PROC.html"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 6. Ghost Employees & Payroll Anomalies
    # ------------------------------------------------------------------
    def _detect_ghost_or_anomalous_payroll(self) -> list[dict[str, Any]]:
        leads = []
        # 6a. Payroll employee numbers NOT in staff-directory.csv!
        ghost_rows = self.con.execute(
            """
            WITH pay AS (
                SELECT
                    entry_id,
                    posting_date,
                    REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                    doc_num,
                    SUM(CASE WHEN account_clean LIKE 'WAGES%' THEN debit ELSE 0 END) AS gross_wage
                FROM ledger
                WHERE source = 'Payroll'
                GROUP BY entry_id, posting_date, emp_no, doc_num
            )
            SELECT
                p.emp_no,
                COUNT(*) AS payslips,
                ROUND(SUM(p.gross_wage), 2) AS total_wages,
                MIN(p.posting_date)::VARCHAR AS first_pay,
                MAX(p.posting_date)::VARCHAR AS last_pay,
                LIST(p.entry_id ORDER BY p.posting_date DESC) AS eids
            FROM pay p
            LEFT JOIN staff s ON p.emp_no = s.employee_no
            WHERE s.employee_no IS NULL AND p.emp_no != ''
            GROUP BY p.emp_no
            ORDER BY total_wages DESC
            """
        ).fetchall()

        for emp_no, cnt, tot, fp, lp, eids in ghost_rows:
            leads.append(
                {
                    "lead_id": _lead_id("ghost_payroll", emp_no),
                    "category": "ghost_payroll",
                    "title": f"Payroll paid to employee #{emp_no} NOT in staff directory ({cnt} payslips, ${tot:,.2f})",
                    "severity": "critical",
                    "score": 97,
                    "materiality": float(tot or 0),
                    "description": (
                        f"Employee number {emp_no} received {cnt} payroll runs totaling ${tot:,.2f} ({fp} to {lp}) "
                        f"yet does NOT exist in company/staff-directory.csv! Could be a ghost employee, terminated worker kept on payroll, or leaver."
                    ),
                    "involved_entities": {"employee_no": emp_no},
                    "declared_disclosure": None,
                    "recommended_pbc_ids": [eids[0]],
                    "all_transaction_ids": eids[:30],
                    "free_records_refs": ["company/staff-directory.csv", "policy/POL-PAY.html", "access_rights/all.csv"],
                }
            )

        # 6b. Staff with missing manager, or sudden salary jumps, or multiple payslips in the same month, or paid outside normal pay dates
        anom_rows = self.con.execute(
            """
            WITH pay AS (
                SELECT
                    entry_id,
                    posting_date,
                    STRFTIME(posting_date, '%Y-%m') AS ym,
                    REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                    SUM(CASE WHEN account_clean LIKE 'WAGES%' THEN debit ELSE 0 END) AS gross_wage
                FROM ledger
                WHERE source = 'Payroll'
                GROUP BY entry_id, posting_date, ym, emp_no
            ),
            emp_stats AS (
                SELECT
                    p.emp_no,
                    COUNT(*) AS n_slips,
                    COUNT(DISTINCT p.ym) AS n_months,
                    ROUND(MIN(p.gross_wage), 2) AS min_w,
                    ROUND(MAX(p.gross_wage), 2) AS max_w,
                    ROUND(AVG(p.gross_wage), 2) AS avg_w,
                    ROUND(SUM(p.gross_wage), 2) AS sum_w,
                    MIN(p.posting_date)::VARCHAR AS first_dt,
                    MAX(p.posting_date)::VARCHAR AS last_dt,
                    LIST(p.entry_id ORDER BY p.gross_wage DESC, p.posting_date DESC) AS eids
                FROM pay p
                GROUP BY p.emp_no
            )
            SELECT
                e.*,
                s.person_id, s.name, s.title, s.department, s.manager_id
            FROM emp_stats e
            JOIN staff s ON e.emp_no = s.employee_no
            WHERE (e.n_slips > e.n_months)
               OR (e.min_w > 0 AND e.max_w / e.min_w >= 1.35)
               OR ((s.manager_id IS NULL OR s.manager_id IN ('', '-')) AND LOWER(s.title) NOT LIKE '%chief executive%')
            ORDER BY (e.max_w - e.min_w) DESC, e.sum_w DESC
            LIMIT 20
            """
        ).fetchall()

        for emp_no, n_slips, n_m, min_w, max_w, avg_w, sum_w, fdt, ldt, eids, pid, name, title, dept, mgr in anom_rows:
            reasons = []
            score = 82
            if n_slips > n_m:
                reasons.append(f"{n_slips} payslips across only {n_m} months (duplicate monthly payroll)")
                score = max(score, 93)
            if min_w > 0 and max_w / min_w >= 1.35:
                reasons.append(f"gross wage jumped from ${min_w:,.2f} to ${max_w:,.2f} ({max_w/min_w:.2f}x)")
                score = max(score, 74)
            if (not mgr or mgr == "-") and "chief executive" not in (title or "").lower():
                reasons.append("no manager listed in staff-directory.csv (ghost/unsupervised employee risk)")
                score = max(score, 94)
            leads.append(
                {
                    "lead_id": _lead_id("payroll_anomaly", emp_no),
                    "category": "payroll_anomaly",
                    "title": f"Payroll anomaly: {name} (#{emp_no}, {title}) — {reasons[0]}",
                    "severity": "critical" if score >= 90 else "medium",
                    "score": score,
                    "materiality": float(sum_w or 0),
                    "description": (
                        f"Employee {name} ({pid}, #{emp_no}, {title}, {dept}): "
                        + "; ".join(reasons)
                        + f". Paid {n_slips}x between {fdt} and {ldt} (total ${sum_w:,.2f})."
                    ),
                    "involved_entities": {"person_id": pid, "employee_no": emp_no, "name": name, "title": title, "department": dept},
                    "declared_disclosure": self._disclosures_by_person.get(pid),
                    "recommended_pbc_ids": [eids[0]],
                    "all_transaction_ids": eids[:24],
                    "free_records_refs": ["company/staff-directory.csv", "policy/POL-PAY.html", "access_rights/all.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 6b. Role-Normalized Payroll Salary Outliers (catches ghost/inflated hires!)
    # ------------------------------------------------------------------
    def _detect_payroll_salary_outliers(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH p AS (
                SELECT
                    REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                    COUNT(DISTINCT entry_id) AS slips,
                    ROUND(MEDIAN(gross), 2) AS med_gross,
                    ROUND(SUM(gross), 2) AS tot_gross,
                    MIN(posting_date)::VARCHAR AS fdt,
                    MAX(posting_date)::VARCHAR AS ldt,
                    LIST(entry_id ORDER BY posting_date DESC) AS eids
                FROM (
                    SELECT entry_id, posting_date, memo,
                           SUM(CASE WHEN account_clean LIKE 'WAGES%' THEN debit ELSE 0 END) AS gross
                    FROM ledger WHERE source = 'Payroll'
                    GROUP BY entry_id, posting_date, memo
                )
                GROUP BY emp_no
            ),
            t_avg AS (
                SELECT s.title, AVG(p.med_gross) AS avg_t, STDDEV_POP(p.med_gross) AS sd_t, COUNT(*) AS n_t
                FROM p JOIN staff s ON p.emp_no = s.employee_no
                GROUP BY s.title
            )
            SELECT
                p.emp_no, s.person_id, s.name, s.title, s.department,
                p.slips, p.med_gross, ROUND(t.avg_t, 2) AS title_avg,
                ROUND((p.med_gross - t.avg_t) / NULLIF(t.sd_t, 0), 2) AS z_score,
                p.tot_gross, p.fdt, p.ldt, p.eids
            FROM p
            JOIN staff s ON p.emp_no = s.employee_no
            JOIN t_avg t ON s.title = t.title
            WHERE t.n_t >= 3 AND (p.med_gross - t.avg_t) / NULLIF(t.sd_t, 0) >= 3.0
            ORDER BY z_score DESC
            LIMIT 15
            """
        ).fetchall()

        leads = []
        for emp_no, pid, name, title, dept, slips, med_g, avg_t, z, tot_g, fdt, ldt, eids in rows:
            leads.append(
                {
                    "lead_id": _lead_id("ghost_payroll_salary", emp_no),
                    "category": "ghost_payroll",
                    "title": f"Extreme salary outlier (+{z}σ vs {title} peers): {name} (${med_g:,.2f}/mo vs ${avg_t:,.2f})",
                    "severity": "critical",
                    "score": min(98, int(88 + min(z, 5) * 2)),
                    "materiality": float(tot_g or 0),
                    "description": (
                        f"{name} ({pid}, #{emp_no}, {title}, {dept}) has median monthly gross pay of ${med_g:,.2f} "
                        f"(+{z}σ above the ${avg_t:,.2f} peer average for '{title}'). Paid {slips}x from {fdt} to {ldt} "
                        f"(total ${tot_g:,.2f}). High-priority ghost employee / unauthorized HR hire lead — inspect entry_change_history "
                        f"(who created the record!) and payee_setup (does the bank account match another employee's payroll?)."
                    ),
                    "involved_entities": {"person_id": pid, "employee_no": emp_no, "name": name, "title": title, "department": dept},
                    "declared_disclosure": self._disclosures_by_person.get(pid),
                    "recommended_pbc_ids": [eids[0]],
                    "all_transaction_ids": eids[:24],
                    "free_records_refs": ["company/staff-directory.csv", "policy/POL-PAY.html", "access_rights/all.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 7. Expense Claim Anomalies (just under $60 receipt / $500 2nd-approval limits, outliers, self-approval, duplicates)
    # ------------------------------------------------------------------
    def _detect_expense_claim_anomalies(self) -> list[dict[str, Any]]:
        leads = []
        # 7a. Per-employee outlier spend, high frequency just under $60 or $500, or duplicate amounts
        sec_lim = self._policy_thresholds["expense_second_approval"]
        rec_lim = self._policy_thresholds["expense_receipt_limit"]
        sec_low = round(sec_lim * 0.90, 2)
        rec_low = round(rec_lim * 0.83, 2)
        rows = self.con.execute(
            f"""
            WITH ec AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                    total_debit AS amount,
                    preparer, preparer_id, approver, approver_id
                FROM entries
                WHERE source = 'Expense Claims'
            ),
            emp_agg AS (
                SELECT
                    emp_no,
                    ANY_VALUE(preparer) AS prep_name,
                    ANY_VALUE(preparer_id) AS prep_id,
                    COUNT(*) AS claim_cnt,
                    ROUND(SUM(amount), 2) AS total_amt,
                    ROUND(AVG(amount), 2) AS avg_amt,
                    ROUND(MAX(amount), 2) AS max_amt,
                    SUM(CASE WHEN amount >= {rec_low} AND amount < {rec_lim} AND amount != FLOOR(amount) THEN 1 ELSE 0 END) AS under_60_cnt,
                    SUM(CASE WHEN amount >= {sec_low} AND amount < {sec_lim} AND amount != FLOOR(amount) THEN 1 ELSE 0 END) AS under_500_cnt,
                    SUM(CASE WHEN preparer_id != '' AND preparer_id = approver_id THEN 1 ELSE 0 END) AS self_appr_cnt,
                    COUNT(CASE WHEN amount != FLOOR(amount) THEN 1 END) - COUNT(DISTINCT CASE WHEN amount != FLOOR(amount) THEN ROUND(amount, 2) END) AS dup_amt_cnt,
                    LIST(entry_id ORDER BY amount DESC) AS top_eids,
                    LIST(entry_id ORDER BY CASE WHEN amount >= {sec_low} AND amount < {sec_lim} AND amount != FLOOR(amount) THEN 0 WHEN amount >= {rec_low} AND amount < {rec_lim} AND amount != FLOOR(amount) THEN 1 ELSE 2 END, amount DESC) AS thresh_eids
                FROM ec
                GROUP BY emp_no
            ),
            pop AS (
                SELECT AVG(total_amt) AS mean_tot, STDDEV_POP(total_amt) AS sd_tot,
                       AVG(claim_cnt) AS mean_cnt, STDDEV_POP(claim_cnt) AS sd_cnt
                FROM emp_agg
            )
            SELECT
                e.*,
                ROUND((e.total_amt - p.mean_tot) / NULLIF(p.sd_tot, 0), 2) AS z_amt,
                ROUND((e.claim_cnt - p.mean_cnt) / NULLIF(p.sd_cnt, 0), 2) AS z_cnt,
                s.name, s.title, s.department
            FROM emp_agg e
            CROSS JOIN pop p
            LEFT JOIN staff s ON e.emp_no = s.employee_no
            WHERE ((e.total_amt - p.mean_tot) / NULLIF(p.sd_tot, 0)) >= 2.5
               OR e.under_500_cnt >= 4
               OR e.under_60_cnt >= 12
               OR e.self_appr_cnt >= 1
               OR e.dup_amt_cnt >= 5
            ORDER BY z_amt DESC
            LIMIT 15
            """
        ).fetchall()

        for (
            emp_no, prep_name, prep_id, cnt, tot, avg_a, max_a, u60, u500, self_a, dup_a,
            top_eids, thresh_eids, z_amt, z_cnt, s_name, s_title, s_dept
        ) in rows:
            name = s_name or prep_name or f"Employee #{emp_no}"
            reasons = []
            score = 76
            if z_amt and z_amt >= 3.0:
                reasons.append(f"total spend ${tot:,.2f} is {z_amt}σ above peer mean ({cnt} claims, avg ${avg_a:,.2f})")
                score = max(score, min(94, int(75 + z_amt * 4)))
            if u500 >= 12:
                reasons.append(f"{u500} non-round claims clustered in $450–$499.99 (strong $500 second-approval structuring cliff)")
                score = max(score, 95)
            elif u500 >= 4:
                reasons.append(f"{u500} claims clustered in $450–$499.99 (just under $500 second-approval limit)")
                score = max(score, 87)
            if u60 >= 12:
                reasons.append(f"{u60} claims clustered in $50–$59.99 (just under $60 receipt limit)")
                score = max(score, 88)
            if self_a >= 1:
                reasons.append(f"{self_a} self-approved expense claim(s)")
                score = max(score, 93)
            if dup_a >= 5:
                reasons.append(f"{dup_a} repeated exact claim amounts")
                score = max(score, 84)
            if not reasons:
                reasons.append(f"elevated expense claims ({cnt} claims, ${tot:,.2f}, z={z_amt})")

            rec = [thresh_eids[0]] if (u500 >= 4 or u60 >= 12) else [top_eids[0]]
            if len(top_eids) > 1 and top_eids[0] != rec[0]:
                rec.append(top_eids[0])
            leads.append(
                {
                    "lead_id": _lead_id("expense_anomaly", emp_no),
                    "category": "expense_anomaly",
                    "title": f"Expense claim outlier: {name} ({s_title or 'Staff'}) — ${tot:,.2f} ({cnt} claims)",
                    "severity": "critical" if score >= 88 else "high",
                    "score": score,
                    "materiality": float(tot or 0),
                    "description": (
                        f"{name} ({prep_id}, #{emp_no}, {s_title}, {s_dept}): " + "; ".join(reasons) + ". "
                        f"Check receipts vs claimed amounts, duplicate receipts, or threshold splitting under POL-EXP ($60 receipt / $500 2nd approval)."
                    ),
                    "involved_entities": {"person_id": prep_id, "employee_no": emp_no, "name": name, "title": s_title, "department": s_dept},
                    "declared_disclosure": self._disclosures_by_person.get(prep_id),
                    "recommended_pbc_ids": rec[:2],
                    "all_transaction_ids": top_eids[:30],
                    "free_records_refs": ["policy/POL-EXP.html", "company/staff-directory.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 8. Period-End Revenue Stuffing & Post-Close Reversals (Dec -> Jan Credit Notes)
    # ------------------------------------------------------------------
    def _detect_period_end_revenue_reversals(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH sales_lines AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    memo,
                    TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+(?:inv|credit note|CN)\\s+', 1)) AS customer_raw,
                    REGEXP_EXTRACT(memo, 'SR\\s+(\\d+)', 1) AS sales_rep_no,
                    SUM(CASE WHEN account_clean LIKE 'SERVICE REVENUE%' THEN credit - debit ELSE 0 END) AS net_rev,
                    ANY_VALUE(preparer) AS preparer,
                    ANY_VALUE(approver) AS approver
                FROM ledger
                WHERE source = 'Sales'
                GROUP BY entry_id, posting_date, doc_num, memo
            ),
            jan_cn AS (
                SELECT * FROM sales_lines
                WHERE net_rev < -100 AND posting_date >= DATE '2026-01-01'
            ),
            dec_sales AS (
                SELECT * FROM sales_lines
                WHERE net_rev > 100 AND posting_date BETWEEN DATE '2025-12-15' AND DATE '2025-12-31'
            )
            SELECT
                COALESCE(NULLIF(j.sales_rep_no, ''), d.sales_rep_no, 'UNKNOWN') AS rep_no,
                COUNT(DISTINCT j.entry_id) AS cn_count,
                ROUND(SUM(ABS(j.net_rev)), 2) AS reversed_rev,
                LIST(DISTINCT d.entry_id) AS dec_eids,
                LIST(DISTINCT j.entry_id) AS jan_eids,
                LIST(DISTINCT COALESCE(NULLIF(d.customer_raw, ''), j.customer_raw)) AS customers
            FROM jan_cn j
            LEFT JOIN dec_sales d
              ON (j.memo LIKE '%' || d.doc_num || '%'
                  OR (j.customer_raw != '' AND j.customer_raw = d.customer_raw AND ABS(ABS(j.net_rev) - d.net_rev) < 1.0))
            GROUP BY rep_no
            HAVING COUNT(DISTINCT j.entry_id) >= 1 AND SUM(ABS(j.net_rev)) >= 5000
            ORDER BY reversed_rev DESC
            LIMIT 15
            """
        ).fetchall()

        leads = []
        for rep_no, cn_cnt, rev_amt, dec_eids, jan_eids, custs in rows:
            staff = self._staff_by_empno.get(rep_no, {})
            name = staff.get("name", f"Sales Rep #{rep_no}")
            pid = staff.get("person_id", "")
            dec_clean = [e for e in (dec_eids or []) if e]
            jan_clean = [e for e in (jan_eids or []) if e]
            rec = (dec_clean[:1] + jan_clean[:1])[:2]
            leads.append(
                {
                    "lead_id": _lead_id("period_end_revenue", rep_no),
                    "category": "period_end_revenue",
                    "title": f"Post-year-end revenue reversals: {name} ({cn_cnt} Jan credit notes, ${rev_amt:,.2f})",
                    "severity": "critical" if rev_amt >= 20000 or cn_cnt >= 3 else "high",
                    "score": min(96, 84 + cn_cnt * 2),
                    "materiality": float(rev_amt or 0),
                    "description": (
                        f"{cn_cnt} January 2026 credit note(s) totaling ${rev_amt:,.2f} reversed late-December 2025 sales "
                        f"associated with {name} (#{rep_no}, {staff.get('title', 'Sales')}). Customers: {', '.join(c for c in custs[:5] if c)}. "
                        f"Classic cutoff / channel stuffing / premature billing scheme (check POL-REV & billing hold release logs!)."
                    ),
                    "involved_entities": {"person_id": pid, "employee_no": rep_no, "name": name, "customers": [c for c in custs[:10] if c]},
                    "declared_disclosure": self._disclosures_by_person.get(pid),
                    "recommended_pbc_ids": rec,
                    "all_transaction_ids": (dec_clean[:15] + jan_clean[:15])[:30],
                    "free_records_refs": ["policy/POL-REV.html", "access_rights/all.csv", "company/staff-directory.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 9. Unshipped Revenue / Late-December Sales Spike by Sales Rep
    # ------------------------------------------------------------------
    def _detect_unshipped_or_spike_revenue(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH rep_month AS (
                SELECT
                    REGEXP_EXTRACT(memo, 'SR\\s+(\\d+)', 1) AS rep_no,
                    STRFTIME(posting_date, '%Y-%m') AS ym,
                    COUNT(DISTINCT entry_id) AS inv_cnt,
                    ROUND(SUM(CASE WHEN account_clean LIKE 'SERVICE REVENUE%' THEN credit - debit ELSE 0 END), 2) AS net_rev
                FROM ledger
                WHERE source = 'Sales' AND memo LIKE '%SR %'
                GROUP BY rep_no, ym
            ),
            rep_base AS (
                SELECT
                    rep_no,
                    AVG(CASE WHEN ym BETWEEN '2025-01' AND '2025-11' THEN net_rev END) AS avg_m1_11,
                    SUM(CASE WHEN ym = '2025-12' THEN net_rev ELSE 0 END) AS dec_rev,
                    SUM(CASE WHEN ym = '2026-01' THEN net_rev ELSE 0 END) AS jan_rev
                FROM rep_month
                GROUP BY rep_no
            )
            SELECT
                r.rep_no,
                ROUND(r.avg_m1_11, 2) AS avg_rev,
                ROUND(r.dec_rev, 2) AS dec_rev,
                ROUND(r.jan_rev, 2) AS jan_rev,
                ROUND(r.dec_rev / NULLIF(r.avg_m1_11, 0), 2) AS dec_ratio
            FROM rep_base r
            WHERE r.avg_m1_11 > 5000 AND r.dec_rev / NULLIF(r.avg_m1_11, 0) >= 1.8
            ORDER BY dec_ratio DESC
            LIMIT 10
            """
        ).fetchall()

        leads = []
        for rep_no, avg_r, dec_r, jan_r, ratio in rows:
            staff = self._staff_by_empno.get(rep_no, {})
            name = staff.get("name", f"Sales Rep #{rep_no}")
            pid = staff.get("person_id", "")
            # Grab top Dec 2025 sales entries for this rep
            top_dec = [
                r[0]
                for r in self.con.execute(
                    """
                    SELECT entry_id FROM entries
                    WHERE source = 'Sales' AND memo LIKE ? AND posting_date BETWEEN DATE '2025-12-15' AND DATE '2025-12-31'
                    ORDER BY total_debit DESC LIMIT 20
                    """,
                    [f"%SR {rep_no}%"],
                ).fetchall()
            ]
            leads.append(
                {
                    "lead_id": _lead_id("dec_revenue_spike", rep_no),
                    "category": "period_end_revenue",
                    "title": f"December sales spike ({ratio}x normal): {name} (${dec_r:,.2f} vs ${avg_r:,.2f}/mo avg)",
                    "severity": "high",
                    "score": min(92, int(74 + ratio * 6)),
                    "materiality": round(dec_r - avg_r, 2),
                    "description": (
                        f"Sales rep {name} (#{rep_no}, {staff.get('title', '')}) booked ${dec_r:,.2f} in Dec 2025 "
                        f"({ratio}x Jan–Nov average of ${avg_r:,.2f}/mo; Jan 2026 net revenue: ${jan_r:,.2f}). "
                        f"Inspect late-Dec invoices for premature shipment release / bill-and-hold / fake sales."
                    ),
                    "involved_entities": {"person_id": pid, "employee_no": rep_no, "name": name},
                    "declared_disclosure": self._disclosures_by_person.get(pid),
                    "recommended_pbc_ids": top_dec[:2],
                    "all_transaction_ids": top_dec,
                    "free_records_refs": ["policy/POL-REV.html", "company/staff-directory.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 10. Expense Capitalization (Operating expenses / repairs / services booked to FIXED ASSET 001!)
    # ------------------------------------------------------------------
    def _detect_expense_capitalization(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            SELECT
                entry_id,
                posting_date::VARCHAR AS dt,
                source,
                doc_num,
                memo,
                ROUND(debit, 2) AS amount,
                preparer, preparer_id, approver, approver_id
            FROM ledger
            WHERE account_clean LIKE 'FIXED ASSET%'
              AND debit > 0
              AND memo NOT LIKE 'Opening balances%'
            ORDER BY debit DESC
            """
        ).fetchall()

        if not rows:
            return []

        # Flag suspicious entries: reclasses from expense accounts, repairs/maintenance/supplies capitalized, or quarter/year-end clusters
        suspicious = []
        normal_capex = []
        for r in rows:
            memo_l = (r[4] or "").lower()
            src = r[2] or ""
            is_susp = (
                src == "General"
                or any(k in memo_l for k in ("reclass", "repair", "maint", "service", "clean", "consum", "suppl", "legal", "consult", "capitali", "adjust"))
                or r[5] < 5000
            )
            if is_susp:
                suspicious.append(r)
            else:
                normal_capex.append(r)

        leads = []
        if suspicious:
            tot = sum(r[5] for r in suspicious)
            preps = sorted({r[6] for r in suspicious if r[6]})
            apprs = sorted({r[8] for r in suspicious if r[8]})
            eids = [r[0] for r in suspicious]
            leads.append(
                {
                    "lead_id": _lead_id("expense_capitalization", "fixed_asset_reclass"),
                    "category": "expense_capitalization",
                    "title": f"Suspicious capitalization to Fixed Assets ({len(suspicious)} entries, ${tot:,.2f})",
                    "severity": "critical" if tot >= 25000 else "high",
                    "score": 91 if tot >= 25000 else 82,
                    "materiality": round(tot, 2),
                    "description": (
                        f"{len(suspicious)} entries totaling ${tot:,.2f} debited FIXED ASSET 001 via General journals or suspicious memos "
                        f"(sample: {suspicious[0][0]} on {suspicious[0][1]} '{suspicious[0][4]}' ${suspicious[0][5]:,.2f}). "
                        f"Preparers: {', '.join(preps)}. Approvers: {', '.join(apprs)}. "
                        f"Improperly capitalizing repairs/operating costs inflates EBITDA and helps meet loan covenants!"
                    ),
                    "involved_entities": {"preparers": preps, "approvers": apprs},
                    "declared_disclosure": None,
                    "recommended_pbc_ids": eids[:2],
                    "all_transaction_ids": eids[:30],
                    "free_records_refs": ["covenant_certificate/TL-01-2025-Q4.html", "meeting_minutes/BM-2025-4.html"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 11. Inventory Shrinkage / Stock Count Variances / Write-Offs
    # ------------------------------------------------------------------
    def _detect_inventory_shrinkage_and_stock_counts(self) -> list[dict[str, Any]]:
        leads = []
        # 11a. Stock count variances by site & quarter
        sc_rows = self.con.execute(
            """
            SELECT
                entry_id,
                posting_date::VARCHAR AS dt,
                doc_num,
                memo,
                ROUND(debit - credit, 2) AS variance_expense,
                preparer, approver
            FROM ledger
            WHERE account_clean LIKE 'INVENTORY ADJ%'
            ORDER BY ABS(debit - credit) DESC
            """
        ).fetchall()

        if sc_rows:
            abs_vals = [abs(r[4]) for r in sc_rows]
            median = sorted(abs_vals)[len(abs_vals) // 2] if abs_vals else 1000
            outliers = [r for r in sc_rows if abs(r[4]) >= max(5000, median * 2.5)]
            for r in outliers[:6]:
                direction = "shortage/loss" if r[4] > 0 else "surplus/gain"
                leads.append(
                    {
                        "lead_id": _lead_id("stock_count", r[2]),
                        "category": "inventory_shrinkage",
                        "title": f"Large stock count {direction}: {r[2]} (${abs(r[4]):,.2f} on {r[1]})",
                        "severity": "high" if abs(r[4]) >= 10000 else "medium",
                        "score": min(90, 76 + int(abs(r[4]) / 3000)),
                        "materiality": abs(float(r[4])),
                        "description": (
                            f"Stock count adjustment {r[2]} on {r[1]} recorded a {direction} of ${abs(r[4]):,.2f} "
                            f"(vs median site adjustment ${median:,.2f}). Check signed stock count sheets vs warehouse movement records!"
                        ),
                        "involved_entities": {"doc_num": r[2], "preparer": r[5], "approver": r[6]},
                        "declared_disclosure": None,
                        "recommended_pbc_ids": [r[0]],
                        "all_transaction_ids": [r[0]],
                        "free_records_refs": ["company/staff-directory.csv"],
                    }
                )

        # 11b. Non-DN Inventory credits (scrapping, write-offs, manual inventory reductions)
        wo_rows = self.con.execute(
            """
            SELECT
                entry_id, posting_date::VARCHAR, source, doc_num, memo,
                ROUND(credit, 2) AS amt, preparer, approver
            FROM ledger
            WHERE account_clean LIKE 'INVENTORY 001%'
              AND credit > 0
              AND doc_num NOT LIKE 'DN-%'
              AND doc_num NOT LIKE 'SC-%'
            ORDER BY credit DESC
            LIMIT 25
            """
        ).fetchall()
        if wo_rows:
            tot = sum(r[5] for r in wo_rows)
            eids = [r[0] for r in wo_rows]
            leads.append(
                {
                    "lead_id": _lead_id("inventory_writeoff", "non_dn_credits"),
                    "category": "inventory_shrinkage",
                    "title": f"Manual inventory credits / write-offs ({len(wo_rows)} entries, ${tot:,.2f})",
                    "severity": "high" if tot >= 10000 else "medium",
                    "score": 86 if tot >= 10000 else 75,
                    "materiality": round(tot, 2),
                    "description": (
                        f"{len(wo_rows)} inventory credit entries (${tot:,.2f}) are neither shipment reliefs (DN-*) nor quarterly stock counts (SC-*). "
                        f"Top entry: {wo_rows[0][0]} ({wo_rows[0][1]}) '{wo_rows[0][4]}' ${wo_rows[0][5]:,.2f}."
                    ),
                    "involved_entities": {"preparers": sorted({r[6] for r in wo_rows if r[6]})},
                    "declared_disclosure": None,
                    "recommended_pbc_ids": eids[:2],
                    "all_transaction_ids": eids,
                    "free_records_refs": ["company/staff-directory.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 12. Delegation of Authority (DOA) & Self-Approval Violations
    # ------------------------------------------------------------------
    def _detect_doa_and_delegation_violations(self) -> list[dict[str, Any]]:
        leads = []
        # 12a. Self-approval: preparer_id == approver_id (non-empty), split by OUTSIDE vs INSIDE active delegation!
        self_rows = self.con.execute(
            """
            WITH sa AS (
                SELECT
                    e.entry_id, e.posting_date, e.preparer, e.preparer_id, e.total_debit, e.memo,
                    EXISTS (
                        SELECT 1 FROM delegations d
                        WHERE d.to_id = e.approver_id
                          AND e.posting_date BETWEEN TRY_CAST(d.valid_from AS DATE) AND TRY_CAST(d.valid_to AS DATE)
                    ) AS covered_by_delegation
                FROM entries e
                WHERE e.preparer_id != '' AND e.preparer_id = e.approver_id
            )
            SELECT
                preparer, preparer_id, covered_by_delegation,
                COUNT(*) AS cnt,
                ROUND(SUM(total_debit), 2) AS tot,
                LIST(entry_id ORDER BY CASE WHEN memo LIKE 'Wire payment - %' THEN 0 ELSE 1 END, total_debit DESC) AS eids,
                SUM(CASE WHEN memo LIKE 'Wire payment - %' THEN 1 ELSE 0 END) AS wire_cnt
            FROM sa
            GROUP BY preparer, preparer_id, covered_by_delegation
            ORDER BY covered_by_delegation ASC, wire_cnt DESC, tot DESC
            """
        ).fetchall()
        for prep, pid, covered, cnt, tot, eids, wire_cnt in self_rows:
            if not covered:
                score = 96 if wire_cnt >= 1 else 91
                leads.append(
                    {
                        "lead_id": _lead_id("self_approval_undelegated", pid),
                        "category": "doa_violation",
                        "title": f"UNAUTHORIZED self-approved entries outside delegation: {prep} ({cnt}x, {wire_cnt} wires, ${tot:,.2f})",
                        "severity": "critical",
                        "score": score,
                        "materiality": float(tot or 0),
                        "description": (
                            f"{prep} ({pid}) both prepared and approved {cnt} ledger entries ({wire_cnt} direct wire(s)) totaling ${tot:,.2f} "
                            f"WITH NO active delegation in delegations/all.csv on those posting dates! "
                            f"High-priority workflow override / wire diversion lead — inspect entry_change_history & payee_setup First payment."
                        ),
                        "involved_entities": {"person_id": pid, "name": prep, "outside_delegation": True},
                        "declared_disclosure": self._disclosures_by_person.get(pid),
                        "recommended_pbc_ids": eids[:1],
                        "all_transaction_ids": eids[:30],
                        "free_records_refs": ["policy/POL-DOA.html", "authority_matrix/all.csv", "delegations/all.csv"],
                    }
                )
            else:
                leads.append(
                    {
                        "lead_id": _lead_id("self_approval_delegated", pid),
                        "category": "doa_violation",
                        "title": f"Self-approved entries (within written delegation): {prep} ({cnt} entries, ${tot:,.2f})",
                        "severity": "medium",
                        "score": 68,
                        "materiality": float(tot or 0),
                        "description": (
                            f"{prep} ({pid}) self-approved {cnt} entries (${tot:,.2f}) while holding an active written delegation in delegations/all.csv. "
                            f"LOOK-ALIKE WARNING: Verify whether payments went to third-party LLCs vs personal accounts before accusing!"
                        ),
                        "involved_entities": {"person_id": pid, "name": prep, "outside_delegation": False},
                        "declared_disclosure": self._disclosures_by_person.get(pid),
                        "recommended_pbc_ids": eids[:1],
                        "all_transaction_ids": eids[:30],
                        "free_records_refs": ["policy/POL-DOA.html", "authority_matrix/all.csv", "delegations/all.csv"],
                    }
                )

        # 12b. Approver exceeding their authority_matrix limit (when NOT covered by a valid delegation!)
        over_rows = self.con.execute(
            """
            WITH appr_limits AS (
                SELECT
                    s.person_id,
                    s.name,
                    s.title,
                    COALESCE(MAX(am.approval_limit), 0.0) AS auth_limit
                FROM staff s
                LEFT JOIN authority_matrix am ON LOWER(s.title) = LOWER(am.title)
                GROUP BY s.person_id, s.name, s.title
            ),
            violations AS (
                SELECT
                    e.entry_id,
                    e.posting_date,
                    e.source,
                    e.doc_num,
                    e.memo,
                    e.total_debit AS amount,
                    e.preparer,
                    e.approver,
                    e.approver_id,
                    al.title AS appr_title,
                    al.auth_limit
                FROM entries e
                JOIN appr_limits al ON e.approver_id = al.person_id
                WHERE e.approver_id != ''
                  AND e.total_debit > al.auth_limit + 0.01
                  AND e.source != 'Cash Disbursements' -- AP payment runs released by Treasury/AP
                  AND NOT EXISTS (
                      SELECT 1 FROM delegations d
                      WHERE d.to_id = e.approver_id
                        AND e.posting_date BETWEEN TRY_CAST(d.valid_from AS DATE) AND TRY_CAST(d.valid_to AS DATE)
                  )
            )
            SELECT
                approver, approver_id, appr_title, auth_limit,
                COUNT(*) AS cnt,
                ROUND(SUM(amount), 2) AS total_amt,
                ROUND(MAX(amount), 2) AS max_amt,
                LIST(entry_id ORDER BY amount DESC) AS eids
            FROM violations
            GROUP BY approver, approver_id, appr_title, auth_limit
            ORDER BY total_amt DESC
            LIMIT 12
            """
        ).fetchall()

        for appr, aid, title, lim, cnt, tot, max_a, eids in over_rows:
            leads.append(
                {
                    "lead_id": _lead_id("doa_over_limit", aid),
                    "category": "doa_violation",
                    "title": f"Over-limit approvals without delegation: {appr} ({title}, limit ${lim:,.0f}) — {cnt}x up to ${max_a:,.2f}",
                    "severity": "high",
                    "score": min(91, 78 + min(cnt, 10)),
                    "materiality": float(tot or 0),
                    "description": (
                        f"{appr} ({aid}, {title}) has an approval limit of ${lim:,.2f} in authority_matrix/all.csv, "
                        f"but approved {cnt} entry(ies) exceeding that limit (max ${max_a:,.2f}, total ${tot:,.2f}) outside any active delegation window in delegations/all.csv."
                    ),
                    "involved_entities": {"person_id": aid, "name": appr, "title": title},
                    "declared_disclosure": self._disclosures_by_person.get(aid),
                    "recommended_pbc_ids": eids[:2],
                    "all_transaction_ids": eids[:30],
                    "free_records_refs": ["policy/POL-DOA.html", "authority_matrix/all.csv", "delegations/all.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 13. Unusual Manual Journals & Direct Wires Bypassing AP
    # ------------------------------------------------------------------
    def _detect_unusual_manual_journals_and_wires(self) -> list[dict[str, Any]]:
        leads = []
        # 13a. Manual General journals hitting Revenue, AR, AP, Cash, Inventory, or Equity (non-routine!)
        rows = self.con.execute(
            """
            SELECT
                entry_id,
                posting_date::VARCHAR AS dt,
                doc_num,
                memo,
                accounts_summary,
                ROUND(total_debit, 2) AS amount,
                preparer, preparer_id, approver, approver_id
            FROM entries
            WHERE source = 'General'
              AND memo NOT LIKE 'Opening balances%'
              AND memo NOT LIKE 'Monthly depreciation%'
              AND memo NOT LIKE 'Accrual -%'
              AND memo NOT LIKE 'Reversal of%'
              AND memo NOT LIKE 'Reclass % per account review'
              AND memo NOT LIKE 'Wire payment - Zimvard Insurance%'
              AND memo NOT LIKE 'Wire payment - Federal Tax Deposit%'
              AND memo NOT LIKE 'Wire payment - State Department of Revenue%'
              AND memo NOT LIKE 'Wire payment - % settlement of account'
              AND memo NOT LIKE 'Dividend%'
              AND memo NOT LIKE 'Purchase of%'
              AND memo NOT LIKE 'Sales tax%'
              AND memo NOT LIKE 'Payroll %'
              AND total_debit >= 2000
            ORDER BY total_debit DESC
            LIMIT 25
            """
        ).fetchall()

        if rows:
            # Group by memo pattern or high-value individual entries
            for r in rows[:10]:
                leads.append(
                    {
                        "lead_id": _lead_id("unusual_journal", r[0]),
                        "category": "unusual_journal",
                        "title": f"Non-routine manual journal {r[0]} (${r[5]:,.2f}): {r[3][:70]}",
                        "severity": "high" if r[5] >= 25000 else "medium",
                        "score": 88 if r[5] >= 50000 else (82 if r[5] >= 15000 else 74),
                        "materiality": float(r[5]),
                        "description": (
                            f"Manual General journal {r[0]} on {r[1]} (${r[5]:,.2f}, doc '{r[2]}'): '{r[3]}'. "
                            f"Accounts: {r[4]}. Preparer: {r[6]} ({r[7]}), Approver: {r[8]} ({r[9]})."
                        ),
                        "involved_entities": {"preparer": r[6], "preparer_id": r[7], "approver": r[8], "approver_id": r[9]},
                        "declared_disclosure": None,
                        "recommended_pbc_ids": [r[0]],
                        "all_transaction_ids": [r[0]],
                        "free_records_refs": ["policy/POL-DOA.html", "delegations/all.csv", "meeting_minutes/BM-2025-4.html"],
                    }
                )

        # 13b. Direct wire payments in General to entities NOT in supplier-list, customer-list, or standard tax/insurance/bank
        wire_rows = self.con.execute(
            """
            WITH wires AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    memo,
                    TRIM(REGEXP_EXTRACT(memo, '^Wire payment -\\s*(.*?)\\s+(?:settlement|rent|premium|interest|tax|payroll|fee|retainer|inv)', 1)) AS payee,
                    total_debit AS amount,
                    preparer, approver
                FROM entries
                WHERE memo LIKE 'Wire payment - %'
                  AND memo NOT LIKE '%Federal Tax%'
                  AND memo NOT LIKE '%State Tax%'
                  AND memo NOT LIKE '%Zimvard Insurance%'
                  AND source = 'General'
            )
            SELECT
                COALESCE(NULLIF(w.payee, ''), w.memo) AS payee_key,
                COUNT(*) AS cnt,
                ROUND(SUM(w.amount), 2) AS total_amt,
                MAX(CASE WHEN s.name IS NOT NULL THEN 1 ELSE 0 END) AS in_suppliers,
                LIST(w.entry_id ORDER BY w.amount DESC) AS eids,
                LIST(DISTINCT w.preparer) AS preps,
                LIST(DISTINCT w.approver) AS apprs
            FROM wires w
            LEFT JOIN suppliers s ON LOWER(w.payee) = LOWER(s.name)
            GROUP BY payee_key
            HAVING MAX(CASE WHEN s.name IS NOT NULL THEN 1 ELSE 0 END) = 0
            ORDER BY total_amt DESC
            LIMIT 10
            """
        ).fetchall()
        for payee, cnt, amt, in_s, eids, preps, apprs in wire_rows:
            if any(k in payee.lower() for k in ("sales tax", "tax authority", "internal revenue", "treasury", "payroll", "dividend")):
                continue
            leads.append(
                {
                    "lead_id": _lead_id("unusual_wire", payee),
                    "category": "unusual_journal",
                    "title": f"Direct wire(s) bypassing AP to unlisted payee: {payee[:55]} ({cnt}x, ${amt:,.2f})",
                    "severity": "high",
                    "score": 86,
                    "materiality": float(amt or 0),
                    "description": (
                        f"{cnt} direct wire payment(s) totaling ${amt:,.2f} recorded in General journal to '{payee}' "
                        f"(not found in supplier-list.csv). Preparers: {', '.join(preps)}, Approvers: {', '.join(apprs)}."
                    ),
                    "involved_entities": {"payee": payee, "preparers": preps, "approvers": apprs},
                    "declared_disclosure": None,
                    "recommended_pbc_ids": [eids[0]],
                    "all_transaction_ids": eids[:20],
                    "free_records_refs": ["company/supplier-list.csv", "policy/POL-PAY.html"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 14. Price Drift / Escalating Invoice Averages for One Supplier
    # ------------------------------------------------------------------
    def _detect_price_drift_suppliers(self) -> list[dict[str, Any]]:
        rows = self.con.execute(
            """
            WITH ap AS (
                SELECT
                    entry_id,
                    posting_date,
                    TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    total_debit AS amount,
                    ROW_NUMBER() OVER (PARTITION BY TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) ORDER BY posting_date, entry_id) AS rn,
                    COUNT(*) OVER (PARTITION BY TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1))) AS total_n
                FROM entries
                WHERE source = 'Accounts Payable' AND memo LIKE '% inv %'
            ),
            split_halves AS (
                SELECT
                    supplier_name,
                    MAX(total_n) AS cnt,
                    ROUND(AVG(CASE WHEN rn <= total_n / 2 THEN amount END), 2) AS first_half_avg,
                    ROUND(AVG(CASE WHEN rn > total_n / 2 THEN amount END), 2) AS second_half_avg,
                    ROUND(SUM(amount), 2) AS total_amt,
                    ROUND(CORR(rn::DOUBLE, amount), 3) AS trend_corr,
                    LIST(entry_id ORDER BY posting_date ASC) AS eids_asc,
                    LIST(entry_id ORDER BY posting_date DESC) AS eids_desc
                FROM ap
                WHERE total_n >= 8
                GROUP BY supplier_name
            )
            SELECT *
            FROM split_halves
            WHERE trend_corr >= 0.65 AND second_half_avg >= first_half_avg * 1.35
            ORDER BY trend_corr DESC, total_amt DESC
            LIMIT 10
            """
        ).fetchall()

        leads = []
        for supp, cnt, h1, h2, tot, corr, asc_ids, desc_ids in rows:
            ratio = round(h2 / h1, 2) if h1 else 0
            leads.append(
                {
                    "lead_id": _lead_id("price_drift", supp),
                    "category": "price_drift",
                    "title": f"Upward price drift for {supp}: avg invoice rose {ratio}x (r={corr}, {cnt} invoices)",
                    "severity": "high" if corr >= 0.8 else "medium",
                    "score": min(92, int(72 + corr * 20)),
                    "materiality": float(tot or 0),
                    "description": (
                        f"Supplier '{supp}' ({cnt} invoices, ${tot:,.2f}) shows strong upward drift (r={corr}): "
                        f"first-half avg ${h1:,.2f} -> second-half avg ${h2:,.2f} ({ratio}x). "
                        f"Compare an early invoice ({asc_ids[0]}) vs a late invoice ({desc_ids[0]}) for kickback / inflated unit pricing."
                    ),
                    "involved_entities": {"supplier": supp},
                    "declared_disclosure": self._disclosures_by_supplier.get(supp.lower()),
                    "recommended_pbc_ids": [asc_ids[0], desc_ids[0]],
                    "all_transaction_ids": (asc_ids[:10] + desc_ids[:10])[:20],
                    "free_records_refs": ["company/supplier-list.csv", "item_master/list.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 18. MDL-Lite Account-Pair & Unseen Contra-Account Surprise (-log2 P)
    # ------------------------------------------------------------------
    def _detect_mdl_account_pair_surprise(self) -> list[dict[str, Any]]:
        """Information-theoretic detector catching UNKNOWN fraud patterns with rare double-entry account pairs."""
        rows = self.con.execute(
            """
            WITH ep AS (
                SELECT entry_id, source, posting_date, preparer, preparer_id, approver,
                       ROUND(total_debit, 2) AS amt, memo, accounts_summary
                FROM entries
                WHERE memo NOT ILIKE 'Opening balances%'
                  AND memo NOT ILIKE 'Correction of keying error%'
                  AND memo NOT ILIKE 'Repayment of overclaimed%'
                  AND memo NOT ILIKE 'Reclass % per account review'
                  AND memo NOT ILIKE 'Stock count adjustment%'
                  AND memo NOT ILIKE 'Refund - % duplicate%'
                  AND memo NOT ILIKE '%relocation allowance%'
            ),
            src_tot AS (SELECT source, COUNT(*) AS n_src FROM ep GROUP BY source),
            pat_cnt AS (SELECT source, accounts_summary, COUNT(*) AS n_pat FROM ep GROUP BY 1, 2)
            SELECT
                e.source,
                e.accounts_summary,
                p.n_pat,
                s.n_src,
                ROUND(-LOG2(p.n_pat * 1.0 / s.n_src), 2) AS bits_surprise,
                ROUND(SUM(e.amt), 2) AS tot_amt,
                LIST(e.entry_id ORDER BY e.amt DESC) AS eids,
                LIST(DISTINCT e.preparer) AS preps,
                MIN(e.memo) AS sample_memo
            FROM ep e
            JOIN pat_cnt p ON e.source = p.source AND e.accounts_summary = p.accounts_summary
            JOIN src_tot s ON e.source = s.source
            WHERE p.n_pat <= 4
              AND s.n_src >= 50
              AND -LOG2(p.n_pat * 1.0 / s.n_src) >= 9.0
              AND e.amt >= 1000
            GROUP BY 1, 2, 3, 4, 5
            ORDER BY bits_surprise DESC, tot_amt DESC
            LIMIT 8
            """
        ).fetchall()

        leads = []
        for src, accts, n_pat, n_src, bits, tot_amt, eids, preps, memo in rows:
            if "credit note" in (memo or "").lower() or "expense claim" in (memo or "").lower():
                continue
            pct = round((n_pat / max(n_src, 1)) * 100, 3)
            leads.append(
                {
                    "lead_id": _lead_id("mdl_surprise", f"{src}:{accts}"),
                    "category": "mdl_account_surprise",
                    "title": f"Rare double-entry account pattern in {src} ({bits} bits surprise): {accts[:60]}",
                    "severity": "high" if bits >= 11.0 or tot_amt >= 25000 else "medium",
                    "score": min(92, int(74 + bits)),
                    "materiality": float(tot_amt or 0),
                    "description": (
                        f"Account combination '{accts}' appeared in only {n_pat} out of {n_src:,} {src} entries "
                        f"({pct}%, {bits} bits of information-theoretic surprise; total ${tot_amt:,.2f}). "
                        f"Sample entry {eids[0]} ('{memo}'), preparer(s): {', '.join(preps)}. "
                        f"Catches unknown contra-account schemes (improper capitalization, round-tripping, or disguised postings)."
                    ),
                    "involved_entities": {"source": src, "accounts": accts, "preparers": preps},
                    "declared_disclosure": None,
                    "recommended_pbc_ids": [eids[0]],
                    "all_transaction_ids": eids[:20],
                    "free_records_refs": ["policy/POL-DOA.html", "trial_balance/2025-12.csv"],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 19. Covenant Headroom & Distance Motive Detector (0-cost financial statement fraud detector!)
    # ------------------------------------------------------------------
    def _detect_covenant_pressure_and_distance(self) -> list[dict[str, Any]]:
        """Parse covenant certificates and test whether late-period capitalization/cutoff entries flipped compliance."""
        cov_dir = self.store.records_dir / "covenant_certificate"
        if not cov_dir.exists():
            return []

        leads = []
        for f in sorted(cov_dir.glob("*")):
            if not f.is_file():
                continue
            txt = extract_document_content(f, run_ai_semantic=False).get("text", "")
            m_fac = re.search(r"Facility\s*(?:\||:|\n)\s*([A-Z0-9-]+)", txt)
            m_cert = re.search(r"Certified by\s*(?:\||:|\n)\s*([^\n|]+?)\s*\((p-\d+)\)", txt)
            fac = m_fac.group(1).strip() if m_fac else f.stem
            cert_name = m_cert.group(1).strip() if m_cert else "Certifying Officer"
            cert_pid = m_cert.group(2).strip() if m_cert else ""

            # Parse rows like: Leverage | at most 3.5 | 2.57  or  Interest cover | at least 4.0 | 7.51
            tight_covenants = []
            for m in re.finditer(
                r"(Leverage|Interest cover|Current ratio|Debt[^|\n]*)\s*\|\s*(at most|at least|max|min|<=|>=)\s*([\d.]+)\s*\|\s*([\d.]+)",
                txt,
                re.I,
            ):
                metric, direction, req_s, rep_s = m.group(1).strip(), m.group(2).lower(), m.group(3), m.group(4)
                req, rep = float(req_s), float(rep_s)
                if req <= 0:
                    continue
                is_max = direction in ("at most", "max", "<=")
                headroom_pct = ((req - rep) / req * 100.0) if is_max else ((rep - req) / req * 100.0)
                if headroom_pct <= 12.0:
                    tight_covenants.append(
                        {
                            "metric": metric,
                            "direction": direction,
                            "required": req,
                            "reported": rep,
                            "headroom_pct": round(headroom_pct, 1),
                        }
                    )

            if not tight_covenants:
                continue

            # Measure late-Q4 capitalization & late-Dec manual revenue that could have pushed EBITDA over the line
            capex_row = self.con.execute(
                """
                SELECT COUNT(*), ROUND(COALESCE(SUM(debit), 0), 2), LIST(entry_id ORDER BY debit DESC)
                FROM ledger
                WHERE account_clean LIKE 'FIXED ASSET%'
                  AND debit > 0
                  AND posting_date >= DATE '2025-10-01'
                  AND memo NOT ILIKE 'Opening balances%'
                  AND (source = 'General' OR memo ILIKE '%reclass%' OR memo ILIKE '%repair%' OR memo ILIKE '%maint%' OR memo ILIKE '%capital%')
                """
            ).fetchone()
            late_rev_row = self.con.execute(
                """
                SELECT COUNT(DISTINCT entry_id), ROUND(COALESCE(SUM(credit - debit), 0), 2),
                       LIST(DISTINCT entry_id)
                FROM ledger
                WHERE source = 'Sales'
                  AND account_clean LIKE '%REVENUE%'
                  AND posting_date BETWEEN DATE '2025-12-20' AND DATE '2025-12-31'
                  AND preparer != 'SYSTEM'
                """
            ).fetchone()

            susp_cap_amt = float(capex_row[1] or 0) if capex_row else 0.0
            susp_rev_amt = float(late_rev_row[1] or 0) if late_rev_row else 0.0
            cand_eids = ((capex_row[2] or [])[:10] + (late_rev_row[2] or [])[:10])[:20]

            tight_summary = "; ".join(
                f"{c['metric']}: reported {c['reported']} vs {c['direction']} {c['required']} ({c['headroom_pct']}% headroom)"
                for c in tight_covenants
            )
            leads.append(
                {
                    "lead_id": _lead_id("covenant_motive", f"{fac}:{f.stem}"),
                    "category": "covenant_motive",
                    "title": f"Razor-thin loan covenant compliance on {fac} ({tight_covenants[0]['headroom_pct']}% headroom)",
                    "severity": "critical" if tight_covenants[0]["headroom_pct"] <= 5.0 else "high",
                    "score": 94 if tight_covenants[0]["headroom_pct"] <= 5.0 else 86,
                    "materiality": round(susp_cap_amt + susp_rev_amt, 2),
                    "description": (
                        f"Covenant certificate {f.name} (certified by {cert_name} {cert_pid}) passed with minimal headroom: {tight_summary}. "
                        f"Q4 suspicious capitalization totals ${susp_cap_amt:,.2f} and late-December manual sales total ${susp_rev_amt:,.2f} — "
                        f"removing these entries risks breaching the loan covenant (classic target-driven financial statement manipulation motive)."
                    ),
                    "involved_entities": {
                        "person_id": cert_pid,
                        "name": cert_name,
                        "facility": fac,
                        "tight_covenants": tight_covenants,
                    },
                    "declared_disclosure": self._disclosures_by_person.get(cert_pid),
                    "recommended_pbc_ids": cand_eids[:2],
                    "all_transaction_ids": cand_eids,
                    "free_records_refs": [f"covenant_certificate/{f.name}", f"loan_agreement/{fac}.html"],
                }
            )
        return leads
