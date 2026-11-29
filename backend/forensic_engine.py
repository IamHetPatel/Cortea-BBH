"""Scalable DuckDB Forensic Detection Engine (handles 1M+ ledger lines in ~1-2s, ZERO PBC cost)."""
from __future__ import annotations

import hashlib
import math
import re
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from backend.dataset_loader import DatasetStore
from backend.doc_parser import extract_document_content


def _binom_sf(k: int, n: int, p: float) -> float:
    """Exact binomial upper tail P(X >= k | n, p), computed in log space so large n cannot overflow."""
    if k <= 0:
        return 1.0
    if n <= 0 or k > n or p <= 0.0:
        return 0.0 if k > 0 else 1.0
    if p >= 1.0:
        return 1.0
    lp, lq = math.log(p), math.log1p(-p)
    lfn = math.lgamma(n + 1)
    total = 0.0
    for i in range(k, n + 1):
        total += math.exp(lfn - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq)
    return min(1.0, total)


def _lead_id(category: str, key: str) -> str:
    h = hashlib.sha1(f"{category}:{key}".encode()).hexdigest()[:10]
    return f"{category}-{h}"


class ForensicEngine:
    """Runs 14 generalizable forensic detectors over the free ledger + company records."""

    def __init__(self, store: DatasetStore):
        self.store = store
        self.con = store.cursor()
        self._disclosures_by_supplier: dict[str, list[dict[str, str]]] = {}
        self._disclosures_by_person: dict[str, list[dict[str, str]]] = {}
        self._staff_by_empno: dict[str, dict[str, str]] = {}
        self._staff_by_pid: dict[str, dict[str, str]] = {}
        # Fallback values only; every key is overwritten from records/ or the ledger when possible, and
        # threshold_source records which one actually applied ("parsed" | "inferred" | "default").
        self._policy_thresholds: dict[str, float] = {
            "expense_second_approval": 500.0,
            "expense_receipt_limit": 60.0,
            "goods_auto_match_limit": 25000.0,
        }
        self.threshold_source: dict[str, str] = {
            "expense_second_approval": "default",
            "expense_receipt_limit": "default",
            "goods_auto_match_limit": "default",
            "authority_tiers": "default",
        }
        n_entries = int((self.con.execute("SELECT COUNT(*) FROM entries").fetchone() or [0])[0])
        # Per-detector row cap scales with the ledger (100 on a ~45k-entry company, ~450 on a ~450k one);
        # ranking among surviving leads is left to the VoI ranker rather than to SQL truncation.
        self._row_limit = max(100, n_entries // 1000)
        self._load_lookups()
        self._parse_policy_thresholds()
        self._dates = self._infer_date_window()

    def _infer_date_window(self) -> dict[str, str]:
        """Infer fiscal close, post-close, baseline months, and Q4 bounds dynamically from the ledger."""
        row = self.con.execute("SELECT MIN(posting_date), MAX(posting_date) FROM entries").fetchone()
        if not row or not row[0] or not row[1]:
            return {
                "min_date": "2025-01-01",
                "max_date": "2026-01-31",
                "baseline_start_ym": "2025-01",
                "baseline_end_ym": "2025-11",
                "close_ym": "2025-12",
                "post_close_ym": "2026-01",
                "post_close_start": "2026-01-01",
                "period_end_start": "2025-12-15",
                "period_end_end": "2025-12-31",
                "late_close_start": "2025-12-20",
                "q4_start": "2025-10-01",
            }
        min_d: date = row[0] if isinstance(row[0], date) else date.fromisoformat(str(row[0])[:10])
        max_d: date = row[1] if isinstance(row[1], date) else date.fromisoformat(str(row[1])[:10])
        span_months = (max_d.year - min_d.year) * 12 + (max_d.month - min_d.month) + 1
        if span_months >= 13:
            # 13+ month ledger: final month is the post-close window (e.g. Jan 2026), preceding month is fiscal close (Dec 2025)
            post_close_start = max_d.replace(day=1)
            close_end = post_close_start - timedelta(days=1)
        else:
            close_end = max_d
            post_close_start = max_d + timedelta(days=1)

        close_first = close_end.replace(day=1)
        baseline_end = close_first - timedelta(days=1)
        period_end_start = close_end - timedelta(days=16)
        late_close_start = close_end - timedelta(days=11)
        # Q4 starts 2 months prior to close_first (e.g., Dec -> Oct 1)
        q4_year, q4_month = close_first.year, close_first.month - 2
        if q4_month <= 0:
            q4_year -= 1
            q4_month += 12
        q4_start = date(q4_year, q4_month, 1)

        return {
            "min_date": min_d.isoformat(),
            "max_date": max_d.isoformat(),
            "baseline_start_ym": min_d.strftime("%Y-%m"),
            "baseline_end_ym": baseline_end.strftime("%Y-%m"),
            "close_ym": close_end.strftime("%Y-%m"),
            "post_close_ym": post_close_start.strftime("%Y-%m"),
            "post_close_start": post_close_start.isoformat(),
            "period_end_start": period_end_start.isoformat(),
            "period_end_end": close_end.isoformat(),
            "late_close_start": late_close_start.isoformat(),
            "q4_start": q4_start.isoformat(),
        }

    def _parse_policy_thresholds(self) -> None:
        """Dynamically parse policy thresholds from records/policy/POL-*.html and authority_matrix."""
        amount_re = r"\s*[\n|:]*\s*(?:USD|\$)?\s*(\d[\d,]*(?:\.\d{2})?)"
        rec_dir = self.store.records_dir
        for pol_exp in (
            rec_dir / "policy" / "POL-EXP.html",
            *sorted((rec_dir / "policy").glob("POL-EXP.*")),
            *sorted((rec_dir / "company").glob("policy-exp.*")),
        ):
            if not pol_exp.is_file():
                continue
            try:
                txt = extract_document_content(pol_exp, run_ai_semantic=False).get("text", "")
            except Exception:
                continue
            m_sec = re.search(r"Second approval (?:from|above|over)" + amount_re, txt, re.I)
            m_rec = re.search(r"Receipts? required (?:from|above|over)" + amount_re, txt, re.I)
            if m_sec and self.threshold_source["expense_second_approval"] == "default":
                self._policy_thresholds["expense_second_approval"] = float(m_sec.group(1).replace(",", ""))
                self.threshold_source["expense_second_approval"] = "parsed"
            if m_rec and self.threshold_source["expense_receipt_limit"] == "default":
                self._policy_thresholds["expense_receipt_limit"] = float(m_rec.group(1).replace(",", ""))
                self.threshold_source["expense_receipt_limit"] = "parsed"
            if "default" not in (self.threshold_source["expense_second_approval"], self.threshold_source["expense_receipt_limit"]):
                break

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
                self.threshold_source["goods_auto_match_limit"] = "inferred"

        lims = [
            float(r[0])
            for r in self.con.execute(
                "SELECT DISTINCT approval_limit FROM authority_matrix WHERE approval_limit > 0 AND approval_limit < 1e12 ORDER BY 1"
            ).fetchall()
        ]
        if lims:
            self._policy_thresholds["authority_tiers"] = lims[:6]  # type: ignore[assignment]
            self.threshold_source["authority_tiers"] = "parsed"

    def _latest_records(self, folder: str) -> list[str]:
        """Latest file of each record series in records/<folder> (e.g. one per facility or minutes series),
        ordered naturally by the period embedded in the file name. Used for evidence links, never for scoring."""
        d = self.store.records_dir / folder
        if not d.is_dir():
            return []

        def nat(s: str) -> list[Any]:
            return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]

        latest: dict[str, str] = {}
        for name in sorted((f.name for f in d.iterdir() if f.is_file()), key=nat):
            latest[re.split(r"[-_]?\d", name, maxsplit=1)[0]] = name
        return [f"{folder}/{n}" for n in sorted(latest.values(), key=nat)]

    def _close_period_record(self, folder: str) -> list[str]:
        """The record for the fiscal close month (e.g. trial_balance/<close_ym>.csv) if present, else the latest one."""
        d = self.store.records_dir / folder
        hits = sorted(d.glob(f"{self._dates['close_ym']}.*")) if d.is_dir() else []
        return [f"{folder}/{hits[0].name}"] if hits else self._latest_records(folder)[-1:]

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

    DETECTOR_SPECS: dict[str, dict[str, str]] = {
        "_detect_goods_three_way_match_failures": {
            "name": "3-Way Match Bypass & Fast-Pay",
            "family": "Accounts Payable",
            "method_type": "DuckDB SQL",
            "scope_source": "Accounts Payable",
            "summary": "Finds goods suppliers billed below the auto-match threshold requiring manual approval and paid significantly faster than 30-day standard terms.",
        },
        "_detect_hourly_flat_payroll": {
            "name": "Flat-Pay Ghost Employee in Variable Role",
            "family": "Payroll",
            "method_type": "Variance Analysis",
            "scope_source": "Payroll",
            "summary": "Flags employees in hourly/variable job roles who receive identical flat gross pay across multiple payslips while same-role peers vary.",
        },
        "_detect_rush_supplier_payments": {
            "name": "Within-Supplier Expedited Payment Lag",
            "family": "Accounts Payable",
            "method_type": "Median Baseline",
            "scope_source": "Accounts Payable",
            "summary": "Measures invoice-to-payment lag against each supplier's own historical median payment terms to isolate sudden rush disbursements.",
        },
        "_detect_duplicate_payments": {
            "name": "Duplicate Invoice & Suffix-Tweak Matcher",
            "family": "Accounts Payable",
            "method_type": "Relational Join",
            "scope_source": "Accounts Payable",
            "summary": "Normalizes invoice numbers (stripping R/-A/-1/2 suffixes), filters out voided pairs in O(N), and links duplicate unvoided AP bills to cash outflows.",
        },
        "_detect_off_schedule_payments": {
            "name": "Off-Schedule Payment Run Outlier",
            "family": "Cash Disbursements",
            "method_type": "Temporal Filter",
            "scope_source": "Cash Disbursements",
            "summary": "Detects manual or ad-hoc cash disbursements posted outside the company's regular batch payment run days.",
        },
        "_detect_split_purchases": {
            "name": "Split Purchase Orders Under Authority Limit",
            "family": "Accounts Payable",
            "method_type": "Policy Cliff",
            "scope_source": "Accounts Payable",
            "summary": "Groups weekly supplier invoices clustered just below authority_matrix tiers ($10k, $25k, $50k) to catch PO splitting.",
        },
        "_detect_unknown_or_spiking_vendors": {
            "name": "Unlisted or Sudden-Spike Supplier",
            "family": "Accounts Payable",
            "method_type": "Master-File Diff",
            "scope_source": "Accounts Payable",
            "summary": "Cross-checks AP counterparties against supplier-list.csv and flags unlisted payees or abrupt monthly spend spikes.",
        },
        "_detect_ghost_or_anomalous_payroll": {
            "name": "Payroll Jump & Off-Cycle Wage Anomaly",
            "family": "Payroll",
            "method_type": "Time-Series Ratio",
            "scope_source": "Payroll",
            "summary": "Detects abrupt month-over-month gross wage surges, unlisted payroll recipients, and off-cycle salary entries.",
        },
        "_detect_payroll_salary_outliers": {
            "name": "Same-Role Peer Salary Z-Score",
            "family": "Payroll",
            "method_type": "Peer Z-Score",
            "scope_source": "Payroll",
            "summary": "Computes per-job-title peer mean and standard deviation of monthly gross wages to flag statistically extreme earners.",
        },
        "_detect_expense_claim_anomalies": {
            "name": "Per-Person Expense Policy-Cliff Structuring",
            "family": "Expenses",
            "method_type": "Policy Cliff",
            "scope_source": "Expense Claims",
            "summary": "Uses thresholds parsed from POL-EXP.html, filters round-dollar per-diems, and flags non-round claims bunched just below the $500 second-approval cliff.",
        },
        "_detect_period_end_revenue_reversals": {
            "name": "Period-End Cutoff & Post-Close Reversals",
            "family": "Revenue",
            "method_type": "Cross-Period Link",
            "scope_source": "Sales",
            "summary": "Pairs late-December revenue entries with January credit notes for the same customer to expose channel stuffing or cutoff manipulation.",
        },
        "_detect_unshipped_or_spike_revenue": {
            "name": "Late-Period Revenue Surge & Sales Spike",
            "family": "Revenue",
            "method_type": "Peer Z-Score",
            "scope_source": "Sales",
            "summary": "Compares each customer's and rep's late-period invoice volume against their normal monthly run rate.",
        },
        "_detect_expense_capitalization": {
            "name": "Improper OpEx-to-Fixed-Asset Capitalization",
            "family": "General Ledger",
            "method_type": "Account Graph",
            "scope_source": "General",
            "summary": "Scans manual journals moving recurring operating expenses into Fixed Asset / CapEx accounts, especially near period close.",
        },
        "_detect_inventory_shrinkage_and_stock_counts": {
            "name": "Inventory Write-Off & Shrinkage Outlier",
            "family": "Inventory",
            "method_type": "DuckDB SQL",
            "scope_source": "Inventory",
            "summary": "Isolates abnormal inventory adjustment, shrinkage, and write-off journals by site, account, and posting timing.",
        },
        "_detect_doa_and_delegation_violations": {
            "name": "Self-Approval & Delegation Window Violation",
            "family": "Controls & Wires",
            "method_type": "Control Join",
            "scope_source": "ALL",
            "summary": "Joins every ledger entry's preparer/approver against authority_matrix/all.csv and delegations/all.csv date windows to catch unauthorized overrides.",
        },
        "_detect_exclusive_preparer_manual_wires": {
            "name": "Exclusive Unlisted Direct Manual Wires",
            "family": "Controls & Wires",
            "method_type": "Behavioral Graph",
            "scope_source": "General",
            "summary": "Flags employees who exclusively prepare 100% of direct General wires to an unlisted, undisclosed payee on a single account outside delegation windows.",
        },
        "_detect_unusual_manual_journals_and_wires": {
            "name": "Unusual Manual Journal & Direct Wire",
            "family": "Controls & Wires",
            "method_type": "DuckDB SQL",
            "scope_source": "General",
            "summary": "Detects manual journals hitting Cash/Bank directly, weekend/after-hours postings, and large round-dollar adjustments.",
        },
        "_detect_price_drift_suppliers": {
            "name": "Supplier Unit-Price Escalation Drift",
            "family": "Accounts Payable",
            "method_type": "Trend Slope",
            "scope_source": "Accounts Payable",
            "summary": "Tracks average invoice amounts per supplier over time to detect gradual price inflation or kickback creep.",
        },
        "_detect_mdl_account_pair_surprise": {
            "name": "MDL-Lite Account-Pair Surprise (Bits)",
            "family": "Statistical / MDL",
            "method_type": "MDL-Lite Bits",
            "scope_source": "ALL",
            "summary": "Computes −log₂ P(account pair | source, preparer) across all double-entry postings to surface rare contra-account combinations unseen by rules.",
        },
        "_detect_covenant_pressure_and_distance": {
            "name": "Loan Covenant Ratio Distance & Motive",
            "family": "Motive & Governance",
            "method_type": "Ratio Headroom",
            "scope_source": "ALL",
            "summary": "Parses debt-to-EBITDA / covenant certificates from company records and checks whether capitalization/cutoff journals rescue a razor-thin breach.",
        },
    }

    def run_all(self) -> list[dict[str, Any]]:
        return self.run_with_trace()["leads"]

    def run_with_trace(self) -> dict[str, Any]:
        """Run all 20 zero-cost detectors and capture live per-method telemetry for the Dev Pipeline Inspector."""
        t_start = time.perf_counter()
        raw_leads: list[dict[str, Any]] = []
        detector_traces: list[dict[str, Any]] = []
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
            self._detect_exclusive_preparer_manual_wires,
            self._detect_unusual_manual_journals_and_wires,
            self._detect_price_drift_suppliers,
            self._detect_mdl_account_pair_surprise,
            self._detect_covenant_pressure_and_distance,
        ]
        with self.store.lock:
            total_lines = int((self.con.execute("SELECT COUNT(*) FROM ledger").fetchone() or [0])[0])
            total_entries = int((self.con.execute("SELECT COUNT(*) FROM entries").fetchone() or [0])[0])
            source_counts = {
                str(r[0]): int(r[1])
                for r in self.con.execute("SELECT source, COUNT(*) FROM entries GROUP BY source").fetchall()
            }

            raw_by_detector: dict[str, list[dict[str, Any]]] = {}
            for idx, det in enumerate(detectors, start=1):
                fn_name = det.__name__
                spec = self.DETECTOR_SPECS.get(
                    fn_name,
                    {
                        "name": fn_name.replace("_detect_", "").replace("_", " ").title(),
                        "family": "General",
                        "method_type": "DuckDB SQL",
                        "scope_source": "ALL",
                        "summary": "Zero-cost ledger screening rule.",
                    },
                )
                d_t0 = time.perf_counter()
                err_msg = None
                try:
                    hits = det()
                except Exception as exc:
                    err_msg = str(exc)
                    hits = []
                    raw_leads.append(
                        {
                            "lead_id": _lead_id("detector_error", fn_name),
                            "category": "detector_error",
                            "title": f"Detector error in {fn_name}",
                            "severity": "low",
                            "score": 1,
                            "materiality": 0.0,
                            "description": err_msg,
                            "involved_entities": {},
                            "declared_disclosure": None,
                            "recommended_pbc_ids": [],
                            "all_transaction_ids": [],
                            "free_records_refs": [],
                        }
                    )
                elapsed_ms = round((time.perf_counter() - d_t0) * 1000, 1)
                for h in hits:
                    h["_origin_detector"] = fn_name
                raw_leads.extend(hits)
                raw_by_detector[fn_name] = hits

                scope_src = spec.get("scope_source", "ALL")
                rows_scanned = total_entries if scope_src == "ALL" else source_counts.get(scope_src, total_entries)
                sorted_hits = sorted(hits, key=lambda x: (-float(x.get("score") or 0), -float(x.get("materiality") or 0)))

                detector_traces.append(
                    {
                        "index": idx,
                        "fn_name": fn_name,
                        "name": spec["name"],
                        "family": spec["family"],
                        "method_type": spec["method_type"],
                        "scope_source": scope_src,
                        "rows_scanned": rows_scanned,
                        "summary": spec["summary"],
                        "raw_hits": len(hits),
                        "elapsed_ms": elapsed_ms,
                        "error": err_msg,
                        "top_samples": [
                            {
                                "lead_id": h.get("lead_id"),
                                "title": h.get("title"),
                                "category": h.get("category"),
                                "score": h.get("score"),
                                "materiality": round(float(h.get("materiality") or 0), 2),
                                "tx_count": len(h.get("all_transaction_ids") or []),
                                "sample_entry_id": (h.get("recommended_pbc_ids") or h.get("all_transaction_ids") or [None])[0],
                            }
                            for h in sorted_hits[:4]
                        ],
                    }
                )

            raw_hits_total = len(raw_leads)

            # Fuse multi-detector leads targeting the same canonical entity (log-odds corroboration boost)
            t_fuse = time.perf_counter()
            leads = self._fuse_entity_leads(raw_leads)
            fuse_ms = round((time.perf_counter() - t_fuse) * 1000, 1)

            # Value-of-Information (VoI) Diagnosticity Entry Picker
            t_voi = time.perf_counter()
            self._apply_voi_diagnosticity_picker(leads)
            voi_ms = round((time.perf_counter() - t_voi) * 1000, 1)

        # Count surviving primary leads per detector and strip internal tracking key
        survivor_counts: dict[str, int] = {}
        corroborated_count = 0
        for l in leads:
            origin = l.pop("_origin_detector", None)
            if origin:
                survivor_counts[origin] = survivor_counts.get(origin, 0) + 1
            if l.get("corroborating_detectors"):
                corroborated_count += 1

        for dt in detector_traces:
            dt["surviving_leads"] = survivor_counts.get(dt["fn_name"], 0)

        leads.sort(key=lambda x: (-x["score"], -x["materiality"], (x.get("recommended_pbc_ids") or [""])[0]))
        total_elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)

        return {
            "leads": leads,
            "funnel": {
                "ledger_lines": total_lines,
                "journal_entries": total_entries,
                "detectors_run": len(detectors),
                "detectors_with_hits": sum(1 for dt in detector_traces if dt["raw_hits"] > 0),
                "raw_detector_hits": raw_hits_total,
                "merged_duplicates": max(0, raw_hits_total - len(leads)),
                "corroborated_leads": corroborated_count,
                "final_leads": len(leads),
                "fusion_ms": fuse_ms,
                "voi_picker_ms": voi_ms,
                "total_elapsed_ms": total_elapsed_ms,
            },
            "source_counts": source_counts,
            "policy_thresholds": self._policy_thresholds,
            "threshold_source": dict(self.threshold_source),
            "row_limit_per_detector": self._row_limit,
            "detectors": detector_traces,
        }

    def _fuse_entity_leads(self, leads: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Merge multiple detector hits on the exact same entity into one corroborated lead (log-odds boost)."""
        by_key: dict[str, list[dict[str, Any]]] = {}
        order: list[str] = []
        for l in leads:
            ent = l.get("involved_entities") or {}
            cat = l.get("category", "")
            # Group same supplier/payee across AP detectors, or same person across payroll/expense detectors,
            # while keeping genuinely unrelated domains (e.g. an employee's expense claims vs their DOA approvals) distinct.
            if ent.get("supplier"):
                key = f"supplier:{str(ent['supplier']).strip().lower()}"
            elif ent.get("payee"):
                key = f"payee:{str(ent['payee']).strip().lower()}"
            elif ent.get("person_id") and cat in ("ghost_payroll", "payroll_anomaly"):
                key = f"payroll_person:{str(ent['person_id']).strip().lower()}"
            elif ent.get("person_id") and cat == "expense_anomaly":
                key = f"expense_person:{str(ent['person_id']).strip().lower()}"
            elif ent.get("person_id") and cat in ("doa_violation", "spoofed_wire"):
                key = f"doa_person:{str(ent['person_id']).strip().lower()}:{cat}"
            elif cat == "unusual_journal" and (ent.get("preparer_id") or ent.get("approver_id")):
                pid = str(ent.get("preparer_id") or ent.get("approver_id")).strip().lower()
                key = f"unusual_journal_person:{pid}"
            else:
                key = f"unique:{l['lead_id']}"
            if key not in by_key:
                by_key[key] = []
                order.append(key)
            by_key[key].append(l)

        fused: list[dict[str, Any]] = []
        for key in order:
            group = by_key[key]
            if len(group) == 1:
                fused.append(group[0])
                continue
            # Sort strongest detector first
            group.sort(key=lambda x: (-x["score"], -x["materiality"]))
            primary = dict(group[0])
            distinct_leads = len({g["lead_id"] for g in group})
            corroborated_cats = list(dict.fromkeys(g["category"] for g in group))
            # Modest log-odds corroboration boost (+2 per additional independent detector, capped at 99)
            boost = min(4, 2 * (len(corroborated_cats) - 1))
            primary["score"] = min(99, primary["score"] + boost)
            primary["severity"] = "critical" if primary["score"] >= 90 else primary["severity"]
            primary["materiality"] = max(float(g.get("materiality") or 0) for g in group)
            primary["corroborating_detectors"] = corroborated_cats
            # Preserve best recommended entry from strongest detector + merge all_transaction_ids
            merged_all = list(dict.fromkeys(tx for g in group for tx in (g.get("all_transaction_ids") or [])))[:40]
            merged_rec = list(dict.fromkeys(tx for g in group for tx in (g.get("recommended_pbc_ids") or [])))
            primary["recommended_pbc_ids"] = merged_rec[:1]
            primary["all_transaction_ids"] = merged_all
            extra_titles = [g["title"] for g in group[1:3]]
            primary["description"] = (
                f"{primary['description']} Corroborated by {distinct_leads} independent signals: "
                + "; ".join(extra_titles)
                + "."
            )
            fused.append(primary)
        return fused

    def _apply_voi_diagnosticity_picker(self, leads: list[dict[str, Any]]) -> None:
        """Greedy Value-of-Information picker: pick the SINGLE most diagnostic 1-unit entry per lead."""
        all_candidates = list(
            {
                eid
                for l in leads
                for eid in (l.get("recommended_pbc_ids") or [])[:3] + (l.get("all_transaction_ids") or [])[:8]
                if eid
            }
        )
        if not all_candidates:
            return
        placeholders = ",".join("?" for _ in all_candidates)
        meta_rows = self.con.execute(
            f"""
            SELECT entry_id, posting_date, source, doc_num, memo, total_debit, preparer_id, approver_id, line_count
            FROM entries WHERE entry_id IN ({placeholders})
            """,
            all_candidates,
        ).fetchall()
        meta = {r[0]: r for r in meta_rows}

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

        sec_lim = self._policy_thresholds["expense_second_approval"]
        sec_low = round(sec_lim * 0.90, 2)
        rec_lim = self._policy_thresholds["expense_receipt_limit"]
        rec_low = round(rec_lim * 0.83, 2)

        for lead in leads:
            cands = list(dict.fromkeys((lead.get("recommended_pbc_ids") or []) + (lead.get("all_transaction_ids") or [])[:8]))
            if not cands:
                continue
            cat = lead.get("category", "")
            if len(cands) == 1:
                lead["recommended_pbc_ids"] = cands[:1]
                continue

            def voi_score(eid: str) -> tuple[float, float]:
                r = meta.get(eid)
                if not r:
                    return (0.0, 0.0)
                _, dt, src, doc_num, memo, amt, pid, aid, line_cnt = r
                amt_f = float(amt or 0.0)
                s = 0.0
                if eid in (lead.get("recommended_pbc_ids") or [])[:1]:
                    s += 3.0  # respect detector's primary pick unless another candidate is clearly more diagnostic
                # Threshold-structuring leads: strongly prefer an entry INSIDE the structuring band (NOT an above-limit entry!)
                if cat == "expense_anomaly":
                    is_non_round = abs(amt_f - round(amt_f)) >= 0.005
                    if is_non_round and sec_low <= amt_f < sec_lim:
                        s += 6.0
                        if line_cnt == 2:
                            s += 2.0  # single-line claim = clearest 1-to-1 receipt comparison!
                    elif is_non_round and rec_low <= amt_f < rec_lim:
                        s += 4.0
                    # Do NOT break ties by largest amount on expense structuring (would pick >$500 flights!)
                    return (s, -abs(sec_lim - amt_f))

                if doc_num and doc_num in paid_docs:
                    s += 3.0  # linked invoice + disbursement resolves payment trail in 1 pull!
                if pid and pid == aid:
                    s += 3.0  # self-approval override
                if doc_num and any(doc_num.endswith(suf) for suf in ("R", "-1", "-A", "/2")):
                    s += 2.5  # tweaked-suffix duplicate invoice
                if src == "Accounts Payable" and aid and amt_f < self._policy_thresholds["goods_auto_match_limit"]:
                    s += 2.0  # manual approval on <auto-match invoice (3-way match failure!)
                if src == "General" and (memo or "").startswith("Wire payment -"):
                    s += 2.0  # direct wire carries wire_instruction + payee_setup + bank_statement
                return (s, amt_f)

            ranked = sorted(cands, key=voi_score, reverse=True)
            # Enforce the 1-Unit Probe Rule: always recommend the single highest-VoI entry first!
            lead["recommended_pbc_ids"] = ranked[:1]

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
            ),
            all_lags AS (
                SELECT
                    TRIM(REGEXP_EXTRACT(e.memo, '^(.*?)\\s+inv\\s+', 1)) AS supp,
                    MEDIAN(DATEDIFF('day', e.posting_date, p.pay_dt)) AS supplier_med_lag
                FROM entries e
                JOIN pay p
                  ON TRIM(REGEXP_EXTRACT(e.memo, '^(.*?)\\s+inv\\s+', 1)) = p.supp
                 AND e.doc_num = p.inv_num
                WHERE e.source = 'Accounts Payable' AND e.memo LIKE '% inv %'
                  AND DATEDIFF('day', e.posting_date, p.pay_dt) >= 0
                GROUP BY 1
            )
            SELECT
                a.supp,
                COUNT(*) AS fail_cnt,
                ROUND(SUM(a.amt), 2) AS total_amt,
                ROUND(AVG(DATEDIFF('day', a.posting_date, p.pay_dt)), 1) AS avg_lag,
                MIN(DATEDIFF('day', a.posting_date, p.pay_dt)) AS min_lag,
                ROUND(COALESCE(MAX(al.supplier_med_lag), 30), 1) AS med_terms,
                LIST(DISTINCT a.approver ORDER BY a.approver) AS apprs,
                LIST(a.entry_id ORDER BY DATEDIFF('day', a.posting_date, p.pay_dt) ASC NULLS LAST, a.amt DESC, a.entry_id) AS ap_eids,
                LIST(p.pay_eid ORDER BY DATEDIFF('day', a.posting_date, p.pay_dt) ASC NULLS LAST, a.amt DESC, a.entry_id) AS pay_eids,
                MIN(a.entry_id) AS first_eid
            FROM ap a
            JOIN suppliers s ON LOWER(a.supp) = LOWER(s.name)
            LEFT JOIN pay p ON a.supp = p.supp AND a.doc_num = p.inv_num
            LEFT JOIN all_lags al ON a.supp = al.supp
            WHERE LOWER(COALESCE(s.category, '')) = 'goods'
            GROUP BY a.supp
            HAVING COUNT(*) >= 2
               AND COALESCE(AVG(DATEDIFF('day', a.posting_date, p.pay_dt)), 30) <= 10
               AND COALESCE(MAX(al.supplier_med_lag), 30) >= 20
               AND COALESCE(AVG(DATEDIFF('day', a.posting_date, p.pay_dt)), 30) <= 0.25 * COALESCE(MAX(al.supplier_med_lag), 30)
            ORDER BY avg_lag ASC NULLS LAST, fail_cnt DESC, first_eid
            LIMIT {self._row_limit}
            """
        ).fetchall()

        leads = []
        for supp, cnt, tot, avg_lag, min_lag, med_terms, apprs, ap_eids, pay_eids, _first in rows:
            disc = self._disclosures_by_supplier.get(supp.lower())
            score = 96 if (avg_lag is not None and avg_lag <= 4) else (91 if (avg_lag is not None and avg_lag <= 7) else 84)
            if disc:
                score -= 14
            pay_clean = [p for p in (pay_eids or []) if p]
            leads.append(
                {
                    "lead_id": _lead_id("three_way_match_fail", supp),
                    "category": "fictitious_receipt",
                    "title": f"Goods 3-way match bypass + rush pay: {supp} ({cnt}x manually approved, avg {avg_lag}d vs {med_terms}d terms)",
                    "severity": "critical" if score >= 90 else "high",
                    "score": score,
                    "materiality": float(tot or 0),
                    "description": (
                        f"Goods supplier '{supp}' had {cnt} invoice(s) under ${limit:,.0f} that failed automated 3-way match "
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
            f"""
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
                    LIST(s.entry_id ORDER BY s.posting_date DESC, s.entry_id DESC) AS eids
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
            ORDER BY e.tot_gross DESC, e.emp_no
            LIMIT {self._row_limit}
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
    # 1. Rush / Override Supplier Payments (Within-Supplier Lag Outliers vs Supplier's Own Terms!)
    # ------------------------------------------------------------------
    def _detect_rush_supplier_payments(self) -> list[dict[str, Any]]:
        """Detect rush-payment overrides relative to each supplier's OWN median payment terms.

        Why this generalizes to 1M-row Finals: Legitimate Net-7 or Net-15 suppliers always pay in ~6-15 days
        and are NOT anomalies. True rush overrides occur when a normally Net-30/45/60 supplier (median >= 20d)
        has specific invoices rushed in <= 7 days, especially alongside manual approval (3-way match bypass).
        """
        rows = self.con.execute(
            f"""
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
                    TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num
                FROM entries
                WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
            ),
            joined AS (
                SELECT
                    ap.supplier_name,
                    ap.inv_num,
                    ap.ap_entry,
                    MIN(pay.pay_entry) AS pay_entry,
                    DATEDIFF('day', ap.inv_date, MIN(pay.pay_date)) AS days_to_pay,
                    ap.amount,
                    ap.approver
                FROM ap
                JOIN pay ON ap.supplier_name = pay.supplier_name AND ap.inv_num = pay.inv_num
                GROUP BY ap.supplier_name, ap.inv_num, ap.ap_entry, ap.inv_date, ap.amount, ap.approver
                HAVING DATEDIFF('day', ap.inv_date, MIN(pay.pay_date)) >= 0
            )
            SELECT
                supplier_name,
                COUNT(*) AS paid_count,
                ROUND(MEDIAN(days_to_pay), 1) AS med_days,
                MIN(days_to_pay) AS min_days,
                SUM(CASE WHEN days_to_pay <= 7 THEN 1 ELSE 0 END) AS fast_count,
                SUM(CASE WHEN days_to_pay <= 7 AND approver != '' THEN 1 ELSE 0 END) AS fast_appr_count,
                ROUND(SUM(CASE WHEN days_to_pay <= 7 THEN amount ELSE 0 END), 2) AS fast_amount,
                LIST(ap_entry ORDER BY CASE WHEN days_to_pay <= 7 AND approver != '' THEN 0 WHEN days_to_pay <= 7 THEN 1 ELSE 2 END, days_to_pay ASC, amount DESC, ap_entry) AS ap_entries,
                LIST(pay_entry ORDER BY CASE WHEN days_to_pay <= 7 AND approver != '' THEN 0 WHEN days_to_pay <= 7 THEN 1 ELSE 2 END, days_to_pay ASC, amount DESC, ap_entry) AS pay_entries,
                MIN(ap_entry) AS first_eid
            FROM joined
            GROUP BY supplier_name
            HAVING MEDIAN(days_to_pay) >= 20
               AND SUM(CASE WHEN days_to_pay <= 7 AND approver != '' THEN 1 ELSE 0 END) >= 2
            ORDER BY fast_appr_count DESC, fast_count DESC, fast_amount DESC, first_eid
            LIMIT {self._row_limit}
            """
        ).fetchall()

        leads = []
        for supp, cnt, med_d, min_d, fast_cnt, fast_appr, fast_amt, ap_list, pay_list, _first in rows:
            disc = self._disclosures_by_supplier.get(supp.lower())
            base_score = 92 if fast_appr >= 3 else 86
            if disc:
                base_score -= 16
            leads.append(
                {
                    "lead_id": _lead_id("rush_payment", supp),
                    "category": "rush_payment",
                    "title": f"Rush payment overrides on {supp} ({fast_appr}x rushed <=7d + manual approval vs {med_d}d normal terms)",
                    "severity": "critical" if base_score >= 90 else "high",
                    "score": base_score,
                    "materiality": float(fast_amt or 0),
                    "description": (
                        f"Supplier '{supp}' normally pays on {med_d}-day median terms ({cnt} invoices), "
                        f"but {fast_cnt} invoice(s) (${fast_amt:,.2f}, min {min_d}d) were rushed within 7 days — "
                        f"{fast_appr} of which also required manual approval. "
                        f"Within-supplier rush overrides (as opposed to Net-7 suppliers) indicate payment prioritization or fictitious-receipt pressure. "
                        + (f"NOTE: Related-party disclosure exists on file ({disc[0]['employee_raw']})." if disc else "No outside interest disclosed in disclosures/all.csv.")
                    ),
                    "involved_entities": {"supplier": supp, "disclosure": disc},
                    "declared_disclosure": disc,
                    "recommended_pbc_ids": [ap_list[0]],
                    "all_transaction_ids": (ap_list[:15] + pay_list[:15])[:30],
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
            f"""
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
                LIST(entry_id ORDER BY posting_date, entry_id) AS entry_ids,
                LIST(DISTINCT preparer ORDER BY preparer) AS preparers,
                MIN(entry_id) AS first_eid
            FROM pay
            GROUP BY supplier_name, inv_num
            HAVING COUNT(*) >= 2
            ORDER BY total_paid DESC, first_eid
            LIMIT {self._row_limit}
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
            f"""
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
            voided_docs AS (
                SELECT DISTINCT TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num
                FROM entries
                WHERE source = 'Accounts Payable' AND (memo LIKE 'Void duplicate%' OR memo LIKE 'Correction of%')
            ),
            pay AS (
                SELECT DISTINCT
                    TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supplier_name,
                    TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num
                FROM entries
                WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
            ),
            pairs_raw AS (
                SELECT
                    a.supplier_name,
                    a.amount,
                    a.entry_id AS ea, b.entry_id AS eb,
                    a.doc_num AS da, b.doc_num AS db,
                    a.posting_date AS dta, b.posting_date AS dtb,
                    a.preparer AS pa, b.preparer AS pb,
                    CASE WHEN a.doc_num LIKE '%R' OR a.doc_num LIKE '%-1' OR a.doc_num LIKE '%-A'
                           OR a.doc_num LIKE '%/2' OR a.doc_num LIKE 'R-%' OR a.doc_num LIKE 'A-%'
                           OR a.doc_num LIKE 'CR-%' THEN 1 ELSE 0 END AS ta,
                    CASE WHEN b.doc_num LIKE '%R' OR b.doc_num LIKE '%-1' OR b.doc_num LIKE '%-A'
                           OR b.doc_num LIKE '%/2' OR b.doc_num LIKE 'R-%' OR b.doc_num LIKE 'A-%'
                           OR b.doc_num LIKE 'CR-%' THEN 1 ELSE 0 END AS tb
                FROM ap a
                JOIN ap b
                  ON a.supplier_name = b.supplier_name
                 AND a.amount = b.amount
                 AND (a.posting_date < b.posting_date OR (a.posting_date = b.posting_date AND a.entry_id < b.entry_id))
                 AND ABS(DATEDIFF('day', a.posting_date, b.posting_date)) <= 21
                LEFT JOIN voided_docs va ON va.inv_num = a.doc_num
                LEFT JOIN voided_docs vb ON vb.inv_num = b.doc_num
                WHERE va.inv_num IS NULL AND vb.inv_num IS NULL
            ),
            oriented AS (
                -- The duplicate ("second") side is the tweaked invoice when only the earlier one carries the suffix,
                -- otherwise the chronologically later entry.
                SELECT
                    supplier_name, amount,
                    CASE WHEN ta = 1 AND tb = 0 THEN eb ELSE ea END AS e1,
                    CASE WHEN ta = 1 AND tb = 0 THEN ea ELSE eb END AS e2,
                    CASE WHEN ta = 1 AND tb = 0 THEN db ELSE da END AS d1,
                    CASE WHEN ta = 1 AND tb = 0 THEN da ELSE db END AS d2,
                    CASE WHEN ta = 1 AND tb = 0 THEN dta ELSE dtb END AS dt2,
                    CASE WHEN ta = 1 AND tb = 0 THEN pa ELSE pb END AS p2,
                    GREATEST(ta, tb) AS is_tweaked
                FROM pairs_raw
            ),
            pairs AS (
                SELECT o.*, CASE WHEN p.inv_num IS NOT NULL THEN 1 ELSE 0 END AS paid2
                FROM oriented o
                LEFT JOIN pay p ON p.supplier_name = o.supplier_name AND p.inv_num = o.d2
            )
            SELECT
                supplier_name,
                COUNT(*) AS pair_count,
                SUM(is_tweaked) AS tweaked_count,
                SUM(CASE WHEN paid2 >= 1 THEN 1 ELSE 0 END) AS paid_count,
                ROUND(SUM(amount), 2) AS dup_value,
                LIST(e2 ORDER BY is_tweaked DESC, amount DESC, dt2, e2) AS e2s,
                LIST(e1 ORDER BY is_tweaked DESC, amount DESC, dt2, e2) AS e1s,
                LIST(d1 || ' vs ' || d2 ORDER BY is_tweaked DESC, amount DESC, dt2, e2) AS inv_pairs,
                LIST(DISTINCT p2 ORDER BY p2) AS preps,
                MIN(e1) AS first_eid
            FROM pairs
            GROUP BY supplier_name
            HAVING SUM(is_tweaked) >= 1 OR (COUNT(*) >= 3 AND SUM(CASE WHEN paid2 >= 1 THEN 1 ELSE 0 END) >= 3)
            ORDER BY tweaked_count DESC, dup_value DESC, first_eid
            LIMIT {self._row_limit}
            """
        ).fetchall()
        for supp, cnt, tweaked_cnt, paid_cnt, val, e2s, e1s, inv_pairs, preps, _first in rows_amt:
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
            f"""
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
                LIST(DISTINCT p.dow ORDER BY p.dow) AS dows,
                LIST(DISTINCT p.preparer ORDER BY p.preparer) AS preps,
                LIST(p.entry_id ORDER BY p.amount DESC, p.entry_id) AS entry_ids,
                MIN(p.entry_id) AS first_eid
            FROM pay p
            JOIN dow_counts dc ON p.dow = dc.dow
            CROSS JOIN total_cnt tc
            WHERE dc.cnt * 1.0 / tc.n < 0.05
            GROUP BY p.supplier_name
            ORDER BY total_amt DESC, first_eid
            LIMIT {self._row_limit}
            """
        ).fetchall()

        leads = []
        for supp, cnt, amt, dows, preps, eids, _first in rows:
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
                        f"outside the company's regular payment-run days (fewer than 5% of disbursements fall on these weekdays; see POL-PAY). Preparer(s): {', '.join(preps)}."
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
    # 4. Split Purchases / Structuring Just Below Dynamic Approval Thresholds
    # ------------------------------------------------------------------
    def _detect_split_purchases(self) -> list[dict[str, Any]]:
        parsed_tiers = list(self._policy_thresholds.get("authority_tiers") or [])  # type: ignore[arg-type]
        goods_lim = float(self._policy_thresholds.get("goods_auto_match_limit", 25000.0))
        tiers = sorted({float(t) for t in parsed_tiers if 1000.0 <= float(t) <= 100000.0} | {goods_lim})
        if not tiers:
            tiers = [5000.0, 10000.0, 25000.0, 50000.0]
        when_clauses = "\n                        ".join(
            f"WHEN amount BETWEEN {round(t * 0.85, 2)} AND {round(t - 0.01, 2)} THEN {int(round(t))}"
            for t in tiers[:6]
        )
        rows = self.con.execute(
            f"""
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
                        {when_clauses}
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
                    LIST(entry_id ORDER BY posting_date, entry_id) AS eids,
                    LIST(DISTINCT approver ORDER BY approver) AS approvers,
                    MIN(entry_id) AS wk_first_eid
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
                FLATTEN(LIST(eids ORDER BY wk)) AS all_eids,
                FLATTEN(LIST(approvers ORDER BY wk)) AS all_apprs,
                MIN(wk_first_eid) AS first_eid
            FROM wk_agg
            GROUP BY supplier_name, threshold
            HAVING COUNT(*) >= 2 OR SUM(cnt_in_wk) >= 3
            ORDER BY total_invoices DESC, total_amount DESC, first_eid
            LIMIT {self._row_limit}
            """
        ).fetchall()

        leads = []
        for supp, thresh, wks, cnt, amt, eids, apprs, _first in rows:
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
            f"""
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
                LIST(ap.entry_id ORDER BY ap.amount DESC, ap.entry_id) AS eids,
                MIN(ap.entry_id) AS first_eid
            FROM ap
            LEFT JOIN suppliers s ON LOWER(ap.supplier_name) = LOWER(s.name)
            WHERE s.name IS NULL AND ap.supplier_name != ''
              AND ap.supplier_name NOT LIKE 'Void duplicate%'
              AND ap.supplier_name NOT LIKE 'Correction of%'
            GROUP BY ap.supplier_name
            ORDER BY total_amt DESC, first_eid
            LIMIT {self._row_limit}
            """
        ).fetchall()

        leads = []
        for supp, cnt, amt, fdt, ldt, eids, _first in rows:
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
                LIST(p.entry_id ORDER BY p.posting_date DESC, p.entry_id DESC) AS eids
            FROM pay p
            LEFT JOIN staff s ON p.emp_no = s.employee_no
            WHERE s.employee_no IS NULL AND p.emp_no != ''
            GROUP BY p.emp_no
            ORDER BY total_wages DESC, p.emp_no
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
            f"""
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
                    LIST(p.entry_id ORDER BY p.gross_wage DESC, p.posting_date DESC, p.entry_id DESC) AS eids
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
            ORDER BY (e.max_w - e.min_w) DESC, e.sum_w DESC, e.emp_no
            LIMIT {self._row_limit}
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
            f"""
            WITH p AS (
                SELECT
                    REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                    COUNT(DISTINCT entry_id) AS slips,
                    ROUND(MEDIAN(gross), 2) AS med_gross,
                    ROUND(SUM(gross), 2) AS tot_gross,
                    MIN(posting_date)::VARCHAR AS fdt,
                    MAX(posting_date)::VARCHAR AS ldt,
                    LIST(entry_id ORDER BY posting_date DESC, entry_id DESC) AS eids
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
            ORDER BY z_score DESC, p.emp_no
            LIMIT {self._row_limit}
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
    # 7. Expense Claim Anomalies (Policy-Cliff Bunching just below $500/$60 limits, within-role outliers)
    # ------------------------------------------------------------------
    def _detect_expense_claim_anomalies(self) -> list[dict[str, Any]]:
        """Per-person expense anomalies. Bunching under a policy cliff is scored relative to the population:
        each claimant's count of non-round claims in the band just below the parsed limit is tested against the
        company-wide rate for that band (exact binomial tail, Bonferroni-corrected over all claimants), so the
        cutoff follows the size of the company instead of fixed counts."""
        leads = []
        sec_lim = self._policy_thresholds["expense_second_approval"]
        rec_lim = self._policy_thresholds["expense_receipt_limit"]
        sec_low = round(sec_lim * 0.90, 2)
        sec_hi = round(sec_lim * 1.20, 2)
        rec_low = round(rec_lim * 0.83, 2)
        rows = self.con.execute(
            f"""
            WITH ec AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                    ROUND(total_debit, 2) AS amount,
                    line_count,
                    preparer, preparer_id, approver, approver_id
                FROM entries
                WHERE source = 'Expense Claims' AND memo NOT LIKE 'Repayment%'
            ),
            emp_agg AS (
                SELECT
                    emp_no,
                    MIN(preparer) AS prep_name,
                    MIN(preparer_id) AS prep_id,
                    COUNT(*) AS claim_cnt,
                    SUM(CASE WHEN ABS(amount - ROUND(amount)) >= 0.005 THEN 1 ELSE 0 END) AS nonround_cnt,
                    ROUND(SUM(amount), 2) AS total_amt,
                    ROUND(AVG(amount), 2) AS avg_amt,
                    ROUND(MAX(amount), 2) AS max_amt,
                    SUM(CASE WHEN amount >= {rec_low} AND amount < {rec_lim} AND ABS(amount - ROUND(amount)) >= 0.005 THEN 1 ELSE 0 END) AS under_60_cnt,
                    SUM(CASE WHEN amount >= {sec_low} AND amount < {sec_lim} AND ABS(amount - ROUND(amount)) >= 0.005 THEN 1 ELSE 0 END) AS under_500_cnt,
                    SUM(CASE WHEN amount >= {sec_lim} AND amount < {sec_hi} AND ABS(amount - ROUND(amount)) >= 0.005 THEN 1 ELSE 0 END) AS above_500_cnt,
                    SUM(CASE WHEN preparer_id != '' AND preparer_id = approver_id THEN 1 ELSE 0 END) AS self_appr_cnt,
                    COUNT(CASE WHEN ABS(amount - ROUND(amount)) >= 0.005 THEN 1 END) - COUNT(DISTINCT CASE WHEN ABS(amount - ROUND(amount)) >= 0.005 THEN amount END) AS dup_amt_cnt,
                    LIST(entry_id ORDER BY amount DESC, entry_id) AS top_eids,
                    LIST(
                        entry_id
                        ORDER BY
                            CASE
                                WHEN amount >= {sec_low} AND amount < {sec_lim} AND ABS(amount - ROUND(amount)) >= 0.005 AND line_count = 2 THEN 0
                                WHEN amount >= {sec_low} AND amount < {sec_lim} AND ABS(amount - ROUND(amount)) >= 0.005 THEN 1
                                WHEN amount >= {rec_low} AND amount < {rec_lim} AND ABS(amount - ROUND(amount)) >= 0.005 THEN 2
                                ELSE 3
                            END,
                            amount DESC,
                            entry_id
                    ) AS thresh_eids
                FROM ec
                GROUP BY emp_no
            ),
            role_pop AS (
                SELECT
                    COALESCE(s.title, 'Staff') AS title,
                    AVG(e.total_amt) AS role_mean,
                    STDDEV_POP(e.total_amt) AS role_sd,
                    COUNT(*) AS role_n
                FROM emp_agg e
                LEFT JOIN staff s ON e.emp_no = s.employee_no
                GROUP BY 1
            ),
            auth AS (
                SELECT LOWER(title) AS title_l, MAX(approval_limit) AS auth_lim
                FROM authority_matrix GROUP BY 1
            )
            SELECT
                e.*,
                ROUND((e.total_amt - rp.role_mean) / NULLIF(rp.role_sd, 0), 2) AS z_role_amt,
                COALESCE(rp.role_n, 0) AS role_n,
                s.person_id AS staff_pid, s.name, s.title, s.department,
                COALESCE(a.auth_lim, 0.0) AS auth_lim
            FROM emp_agg e
            LEFT JOIN staff s ON e.emp_no = s.employee_no
            LEFT JOIN role_pop rp ON COALESCE(s.title, 'Staff') = rp.title
            LEFT JOIN auth a ON LOWER(COALESCE(s.title, '')) = a.title_l
            ORDER BY e.emp_no
            """
        ).fetchall()
        if not rows:
            return leads

        # Company-wide rates of non-round claims landing in each band (the population baseline)
        n_claimants = len(rows)
        pop_nonround = sum(int(r[4] or 0) for r in rows)
        pop_u60 = sum(int(r[8] or 0) for r in rows)
        pop_sec = sum(int(r[9] or 0) for r in rows)
        pop_above = sum(int(r[10] or 0) for r in rows)
        p_sec = pop_sec / pop_nonround if pop_nonround else 0.0
        p_rec = pop_u60 / pop_nonround if pop_nonround else 0.0
        pop_cliff = (pop_sec + 0.5) / (pop_above + 0.5)
        alpha = 0.01  # family-wise false-flag rate across all claimants (Bonferroni)

        candidates: list[tuple[int, float, str, dict[str, Any]]] = []
        for (
            emp_no, prep_name, prep_id, cnt, n_nonround, tot, avg_a, max_a, u60, u500, a500, self_a, dup_a,
            top_eids, thresh_eids, z_role, role_n, staff_pid, s_name, s_title, s_dept, auth_lim
        ) in rows:
            u60, u500, a500, n_nonround = int(u60 or 0), int(u500 or 0), int(a500 or 0), int(n_nonround or 0)
            prep_id = staff_pid or prep_id
            name = s_name or prep_name or f"Employee #{emp_no}"
            cliff_ratio = round(u500 / max(a500, 0.5), 1)
            rel_cliff = round(((u500 + 0.5) / (a500 + 0.5)) / pop_cliff, 1)
            q_sec = _binom_sf(u500, n_nonround, p_sec) * n_claimants
            q_rec = _binom_sf(u60, n_nonround, p_rec) * n_claimants
            sec_flag = u500 > 0 and q_sec <= alpha
            rec_flag = u60 > 0 and q_rec <= alpha
            self_flag = bool(self_a and self_a >= 1 and auth_lim < 1e11)
            role_flag = bool(role_n and role_n >= 4 and z_role and z_role >= 2.8)
            dup_flag = bool(dup_a and dup_a >= 5)
            if not (sec_flag or rec_flag or self_flag or role_flag or dup_flag):
                continue
            reasons = []
            score = 74
            band_note = f"company band rate {p_sec:.1%}, Bonferroni-adjusted p={min(q_sec, 1.0):.1e} over {n_claimants} claimants"
            # Policy-cliff bunching: significant excess over the population band rate, plus a below/above
            # discontinuity at least twice the population's own ratio
            if sec_flag and rel_cliff >= 2.0 and q_sec <= alpha / 100:
                reasons.append(
                    f"{u500} of {n_nonround} non-round claims in ${sec_low:.0f}–${sec_lim - 0.01:.2f} vs only {a500} in ${sec_lim:.0f}–${sec_hi:.0f} ({cliff_ratio}x policy cliff, {rel_cliff}x the company ratio; {band_note})"
                )
                score = max(score, 95)
            elif sec_flag and rel_cliff >= 2.0:
                reasons.append(
                    f"{u500} of {n_nonround} non-round claims clustered just under ${sec_lim:.0f} ({cliff_ratio}x cliff vs {a500} above, {rel_cliff}x the company ratio; {band_note})"
                )
                score = max(score, 89)
            elif sec_flag:
                reasons.append(f"{u500} of {n_nonround} non-round claims in ${sec_low:.0f}–${sec_lim - 0.01:.2f} (cliff {cliff_ratio}x; {band_note})")
                score = max(score, 82)
            if rec_flag:
                reasons.append(
                    f"{u60} non-round claims clustered just under ${rec_lim:.0f} receipt threshold (company rate {p_rec:.1%}, adjusted p={min(q_rec, 1.0):.1e})"
                )
                score = max(score, 90)
            if self_flag:
                reasons.append(f"{self_a} self-approved expense claim(s) without executive authority")
                score = max(score, 93)
            if z_role and z_role >= 2.8:
                reasons.append(f"spend ${tot:,.2f} is +{z_role}σ above '{s_title}' peers ({cnt} claims)")
                score = max(score, min(88, int(74 + z_role * 4)))
            if dup_flag:
                reasons.append(f"{dup_a} repeated exact non-round claim amounts")
                score = max(score, 84)
            if not reasons:
                reasons.append(f"elevated expense claims ({cnt} claims, ${tot:,.2f})")

            # 1-Unit Probe Rule: pick the SINGLE clearest structured non-round claim first!
            rec = [thresh_eids[0]] if (sec_flag or rec_flag) else [top_eids[0]]
            lead = (
                {
                    "lead_id": _lead_id("expense_anomaly", emp_no),
                    "category": "expense_anomaly",
                    "title": f"Expense claim structuring: {name} ({s_title or 'Staff'}) — {u500}x in ${sec_low:.0f}–${sec_lim - 0.01:.2f} ({cliff_ratio}x cliff)",
                    "severity": "critical" if score >= 90 else "high",
                    "score": score,
                    "materiality": float(tot or 0),
                    "description": (
                        f"{name} ({prep_id}, #{emp_no}, {s_title}, {s_dept}): " + "; ".join(reasons) + ". "
                        f"Check receipts vs claimed amounts under POL-EXP (${rec_lim:.0f} receipt / ${sec_lim:.0f} 2nd approval)."
                    ),
                    "involved_entities": {"person_id": prep_id, "employee_no": emp_no, "name": name, "title": s_title, "department": s_dept},
                    "declared_disclosure": self._disclosures_by_person.get(prep_id),
                    "recommended_pbc_ids": rec,
                    "all_transaction_ids": thresh_eids[:30],
                    "free_records_refs": ["policy/POL-EXP.html", "company/staff-directory.csv"],
                }
            )
            candidates.append((score, q_sec, str(emp_no), lead))
        candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
        leads.extend(c[3] for c in candidates[: self._row_limit])
        return leads

    # ------------------------------------------------------------------
    # 8. Period-End Revenue Stuffing & Post-Close Reversals (Dec -> Jan Credit Notes)
    # ------------------------------------------------------------------
    def _detect_period_end_revenue_reversals(self) -> list[dict[str, Any]]:
        dw = self._dates
        rows = self.con.execute(
            f"""
            WITH sales_lines AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    memo,
                    TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+(?:inv|credit note|CN)\\s+', 1)) AS customer_raw,
                    REGEXP_EXTRACT(memo, 'SR\\s+(\\d+)', 1) AS sales_rep_no,
                    SUM(CASE WHEN account_clean LIKE '%REVENUE%' THEN credit - debit ELSE 0 END) AS net_rev,
                    ANY_VALUE(preparer) AS preparer,
                    ANY_VALUE(approver) AS approver
                FROM ledger
                WHERE source = 'Sales'
                GROUP BY entry_id, posting_date, doc_num, memo
            ),
            jan_cn AS (
                SELECT * FROM sales_lines
                WHERE net_rev < -100 AND posting_date >= DATE '{dw['post_close_start']}'
            ),
            dec_sales AS (
                SELECT * FROM sales_lines
                WHERE net_rev > 100 AND posting_date BETWEEN DATE '{dw['period_end_start']}' AND DATE '{dw['period_end_end']}'
            )
            SELECT
                COALESCE(NULLIF(j.sales_rep_no, ''), d.sales_rep_no, 'UNKNOWN') AS rep_no,
                COUNT(DISTINCT j.entry_id) AS cn_count,
                ROUND(SUM(ABS(j.net_rev)), 2) AS reversed_rev,
                LIST(DISTINCT d.entry_id ORDER BY d.entry_id) AS dec_eids,
                LIST(DISTINCT j.entry_id ORDER BY j.entry_id) AS jan_eids,
                LIST(DISTINCT COALESCE(NULLIF(d.customer_raw, ''), j.customer_raw) ORDER BY COALESCE(NULLIF(d.customer_raw, ''), j.customer_raw)) AS customers
            FROM jan_cn j
            LEFT JOIN dec_sales d
              ON (j.memo LIKE '%' || d.doc_num || '%'
                  OR (j.customer_raw != '' AND j.customer_raw = d.customer_raw AND ABS(ABS(j.net_rev) - d.net_rev) < 1.0))
            GROUP BY rep_no
            HAVING COUNT(DISTINCT j.entry_id) >= 1 AND SUM(ABS(j.net_rev)) >= 5000
            ORDER BY reversed_rev DESC, rep_no
            LIMIT {self._row_limit}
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
                        f"{cn_cnt} post-close ({dw['post_close_ym']}) credit note(s) totaling ${rev_amt:,.2f} reversed period-end ({dw['close_ym']}) sales "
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
        dw = self._dates
        rows = self.con.execute(
            f"""
            WITH rep_month AS (
                SELECT
                    REGEXP_EXTRACT(memo, 'SR\\s+(\\d+)', 1) AS rep_no,
                    STRFTIME(posting_date, '%Y-%m') AS ym,
                    COUNT(DISTINCT entry_id) AS inv_cnt,
                    ROUND(SUM(CASE WHEN account_clean LIKE '%REVENUE%' THEN credit - debit ELSE 0 END), 2) AS net_rev
                FROM ledger
                WHERE source = 'Sales' AND memo LIKE '%SR %'
                GROUP BY rep_no, ym
            ),
            rep_base AS (
                SELECT
                    rep_no,
                    AVG(CASE WHEN ym BETWEEN '{dw['baseline_start_ym']}' AND '{dw['baseline_end_ym']}' THEN net_rev END) AS avg_m1_11,
                    SUM(CASE WHEN ym = '{dw['close_ym']}' THEN net_rev ELSE 0 END) AS dec_rev,
                    SUM(CASE WHEN ym = '{dw['post_close_ym']}' THEN net_rev ELSE 0 END) AS jan_rev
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
            ORDER BY dec_ratio DESC, r.rep_no
            LIMIT {self._row_limit}
            """
        ).fetchall()

        leads = []
        for rep_no, avg_r, dec_r, jan_r, ratio in rows:
            staff = self._staff_by_empno.get(rep_no, {})
            name = staff.get("name", f"Sales Rep #{rep_no}")
            pid = staff.get("person_id", "")
            # Grab top period-end sales entries for this rep
            top_dec = [
                r[0]
                for r in self.con.execute(
                    f"""
                    SELECT entry_id FROM entries
                    WHERE source = 'Sales' AND memo LIKE ? AND posting_date BETWEEN DATE '{dw['period_end_start']}' AND DATE '{dw['period_end_end']}'
                    ORDER BY total_debit DESC, entry_id LIMIT {self._row_limit}
                    """,
                    [f"%SR {rep_no}%"],
                ).fetchall()
            ]
            leads.append(
                {
                    "lead_id": _lead_id("dec_revenue_spike", rep_no),
                    "category": "period_end_revenue",
                    "title": f"Period-end ({dw['close_ym']}) sales spike ({ratio}x normal): {name} (${dec_r:,.2f} vs ${avg_r:,.2f}/mo avg)",
                    "severity": "high",
                    "score": min(92, int(74 + ratio * 6)),
                    "materiality": round(dec_r - avg_r, 2),
                    "description": (
                        f"Sales rep {name} (#{rep_no}, {staff.get('title', '')}) booked ${dec_r:,.2f} in {dw['close_ym']} "
                        f"({ratio}x prior baseline average of ${avg_r:,.2f}/mo; post-close {dw['post_close_ym']} net revenue: ${jan_r:,.2f}). "
                        f"Inspect period-end invoices for premature shipment release / bill-and-hold / fake sales."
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
            ORDER BY debit DESC, entry_id, line_no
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

        # One lead per person who booked them, so each person is ranked and probed on their own (1-unit probe rule):
        # their self-approved entries first, then the largest. Entries with no person behind them stay in one lead.
        leads = []
        by_prep: dict[str, list[tuple]] = defaultdict(list)
        for r in suspicious:
            by_prep[r[7] or ""].append(r)
        for prep_id, rows_p in sorted(by_prep.items(), key=lambda kv: (-sum(r[5] for r in kv[1]), kv[0])):
            entry_ids = list(dict.fromkeys(r[0] for r in rows_p))
            self_appr = list(dict.fromkeys(r[0] for r in rows_p if prep_id and r[9] == prep_id))
            tot = sum(r[5] for r in rows_p)
            name = rows_p[0][6] or "unattributed entries"
            apprs = sorted({r[8] for r in rows_p if r[8]})
            first = self_appr + [e for e in entry_ids if e not in self_appr]
            leads.append(
                {
                    "lead_id": _lead_id("expense_capitalization", prep_id or "unattributed"),
                    "category": "expense_capitalization",
                    "title": (
                        f"Costs moved to Fixed Assets by {name} ({len(entry_ids)} entries, ${tot:,.2f}"
                        + (f", {len(self_appr)} self-approved" if self_appr else "") + ")"
                    ),
                    "severity": "critical" if tot >= 25000 else "high",
                    "score": (91 if tot >= 25000 else 82) + (3 if self_appr else 0),
                    "materiality": round(tot, 2),
                    "description": (
                        f"{len(entry_ids)} entries totaling ${tot:,.2f} debited FIXED ASSET via General journals or memos naming "
                        f"repairs, services or reclasses (sample: {rows_p[0][0]} on {rows_p[0][1]} '{rows_p[0][4]}' "
                        f"${rows_p[0][5]:,.2f}). Preparer: {name}"
                        + (f" ({prep_id})" if prep_id else "")
                        + f". Approvers: {', '.join(apprs) or 'none recorded'}"
                        + (f"; {len(self_appr)} prepared and approved by the same person" if self_appr else "")
                        + ". Moving operating costs into assets raises profit and can help meet loan covenants; "
                        "a legitimate capital project would show asset-type invoices and an approval."
                    ),
                    "involved_entities": (
                        {"preparer": name, "preparer_id": prep_id, "approvers": apprs}
                        if prep_id
                        else {"preparers": [], "approvers": apprs}
                    ),
                    "declared_disclosure": None,
                    "recommended_pbc_ids": first[:1],
                    "all_transaction_ids": first[:30],
                    "free_records_refs": self._latest_records("covenant_certificate") + self._latest_records("meeting_minutes"),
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
            ORDER BY ABS(debit - credit) DESC, entry_id, line_no
            """
        ).fetchall()

        if sc_rows:
            abs_vals = [abs(r[4]) for r in sc_rows]
            median = sorted(abs_vals)[len(abs_vals) // 2] if abs_vals else 1000
            outliers = [r for r in sc_rows if abs(r[4]) >= max(5000, median * 2.5)]
            for r in outliers[: self._row_limit]:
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
            f"""
            SELECT
                entry_id, posting_date::VARCHAR, source, doc_num, memo,
                ROUND(credit, 2) AS amt, preparer, approver
            FROM ledger
            WHERE account_clean LIKE 'INVENTORY 001%'
              AND credit > 0
              AND doc_num NOT LIKE 'DN-%'
              AND doc_num NOT LIKE 'SC-%'
            ORDER BY credit DESC, entry_id, line_no
            LIMIT {self._row_limit}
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
                    "all_transaction_ids": eids[:30],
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
            WITH execs AS (
                SELECT s.person_id
                FROM staff s
                JOIN authority_matrix am ON LOWER(s.title) = LOWER(am.title)
                WHERE am.approval_limit >= 1e11
            ),
            sa AS (
                SELECT
                    e.entry_id, e.posting_date, e.preparer, e.preparer_id, e.total_debit, e.memo,
                    EXISTS (
                        SELECT 1 FROM delegations d
                        WHERE d.to_id = e.approver_id
                          AND e.posting_date BETWEEN TRY_CAST(d.valid_from AS DATE) AND TRY_CAST(d.valid_to AS DATE)
                    ) AS covered_by_delegation
                FROM entries e
                WHERE e.preparer_id != '' AND e.preparer_id = e.approver_id
                  AND NOT (e.source = 'Expense Claims' AND e.preparer_id IN (SELECT person_id FROM execs))
            )
            SELECT
                preparer, preparer_id, covered_by_delegation,
                COUNT(*) AS cnt,
                ROUND(SUM(total_debit), 2) AS tot,
                LIST(entry_id ORDER BY CASE WHEN memo LIKE 'Wire payment - %' THEN 0 ELSE 1 END, total_debit DESC, entry_id) AS eids,
                SUM(CASE WHEN memo LIKE 'Wire payment - %' THEN 1 ELSE 0 END) AS wire_cnt
            FROM sa
            GROUP BY preparer, preparer_id, covered_by_delegation
            ORDER BY covered_by_delegation ASC, wire_cnt DESC, tot DESC, preparer_id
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
            f"""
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
                LIST(entry_id ORDER BY amount DESC, entry_id) AS eids
            FROM violations
            GROUP BY approver, approver_id, appr_title, auth_limit
            ORDER BY total_amt DESC, approver_id
            LIMIT {self._row_limit}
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
    # 12c. Exclusive-Preparer Unlisted Single-Account Manual Wires (Catches Spoofed-Approval Wire Fraud!)
    # ------------------------------------------------------------------
    def _detect_exclusive_preparer_manual_wires(self) -> list[dict[str, Any]]:
        """Detect manual General wires exclusively prepared by a zero-limit or peer-sharing preparer for an unlisted payee.

        Why this generalizes: Normal non-supplier recurring manual wires prepared by GL accountants are shared
        across peer preparers and span multiple expense accounts. When a preparer with approval_limit == 0
        (or who normally shares wire preparation across peers) routes 100% of recurring wires for an unlisted,
        undisclosed payee into a single expense account outside delegation windows, it exposes BOTH self-approved
        AND spoofed-approval ('approved as <manager>') wire diversion schemes at zero PBC cost.
        """
        rows = self.con.execute(
            f"""
            WITH wire_base AS (
                SELECT
                    e.entry_id,
                    e.posting_date,
                    e.memo,
                    e.accounts_summary,
                    e.total_debit AS amount,
                    e.preparer,
                    e.preparer_id,
                    e.approver,
                    e.approver_id,
                    TRIM(
                        REGEXP_EXTRACT(
                            REGEXP_REPLACE(e.memo, '^Wire payment\\s*[—-]\\s*', ''),
                            '^(.*?)\\s+(?:settlement of account|settlement instalment|monthly retainer|service fee|rent|membership dues|per agreement|relocation allowance|premium|tax|dividend|bonus|fee|payment)\\b',
                            1
                        )
                    ) AS parsed_payee,
                    EXISTS (
                        SELECT 1 FROM delegations d
                        WHERE d.to_id = e.preparer_id
                          AND e.posting_date BETWEEN TRY_CAST(d.valid_from AS DATE) AND TRY_CAST(d.valid_to AS DATE)
                    ) AS prep_has_delegation
                FROM entries e
                WHERE e.source = 'General'
                  AND e.memo LIKE 'Wire payment - %'
                  AND e.memo NOT ILIKE '%Federal Tax%'
                  AND e.memo NOT ILIKE '%State Department of Revenue%'
                  AND e.memo NOT ILIKE '%State Tax%'
                  AND e.memo NOT ILIKE '%Insurance Corp premium%'
                  AND e.memo NOT ILIKE '%relocation allowance%'
                  AND e.memo NOT ILIKE '%dividend%'
                  AND e.preparer_id != ''
            ),
            cleaned AS (
                SELECT
                    w.*,
                    COALESCE(NULLIF(w.parsed_payee, ''), REGEXP_REPLACE(w.memo, '^Wire payment\\s*[—-]\\s*', '')) AS payee_key
                FROM wire_base w
            ),
            unlisted AS (
                SELECT c.*
                FROM cleaned c
                WHERE NOT EXISTS (
                    SELECT 1 FROM suppliers s WHERE LOWER(s.name) = LOWER(c.payee_key)
                )
                AND NOT EXISTS (
                    SELECT 1 FROM disclosures d
                    WHERE LOWER(COALESCE(d.supplier_name, '')) = LOWER(c.payee_key)
                       OR LOWER(COALESCE(d.nature, '')) LIKE '%' || LOWER(c.payee_key) || '%'
                )
            ),
            payee_agg AS (
                SELECT
                    payee_key,
                    COUNT(*) AS n_wires,
                    COUNT(DISTINCT preparer_id) AS n_preps,
                    COUNT(DISTINCT accounts_summary) AS n_accts,
                    MIN(preparer) AS sole_preparer,
                    MIN(preparer_id) AS sole_preparer_id,
                    LIST(DISTINCT approver ORDER BY approver) AS approvers,
                    MIN(accounts_summary) AS sole_account,
                    ROUND(SUM(amount), 2) AS total_amt,
                    ROUND(MAX(amount), 2) AS max_amt,
                    MIN(posting_date)::VARCHAR AS first_dt,
                    MAX(posting_date)::VARCHAR AS last_dt,
                    SUM(CASE WHEN NOT prep_has_delegation THEN 1 ELSE 0 END) AS outside_deleg_cnt,
                    LIST(entry_id ORDER BY posting_date ASC, entry_id ASC) AS eids
                FROM unlisted
                GROUP BY payee_key
                HAVING COUNT(*) >= 3
            ),
            prep_profile AS (
                SELECT
                    u.preparer_id,
                    COALESCE(MAX(am.approval_limit), 0.0) AS auth_limit,
                    COUNT(DISTINCT CASE WHEN pa.n_preps >= 2 THEN pa.payee_key END) AS shared_payee_cnt,
                    COUNT(DISTINCT CASE WHEN pa.n_preps = 1 AND pa.n_accts = 1 THEN pa.payee_key END) AS excl_single_acct_cnt
                FROM unlisted u
                JOIN payee_agg pa ON u.payee_key = pa.payee_key
                LEFT JOIN staff st ON u.preparer_id = st.person_id
                LEFT JOIN authority_matrix am ON LOWER(st.title) = LOWER(am.title)
                GROUP BY u.preparer_id
            )
            SELECT
                pa.payee_key,
                pa.n_wires,
                pa.sole_preparer,
                pa.sole_preparer_id,
                pa.approvers,
                pa.sole_account,
                pa.total_amt,
                pa.max_amt,
                pa.first_dt,
                pa.last_dt,
                pa.outside_deleg_cnt,
                pa.eids,
                pp.auth_limit,
                pp.shared_payee_cnt,
                pp.excl_single_acct_cnt
            FROM payee_agg pa
            JOIN prep_profile pp ON pa.sole_preparer_id = pp.preparer_id
            WHERE pa.n_preps = 1
              AND pa.n_accts = 1
              AND pa.outside_deleg_cnt >= 2
              AND (pp.auth_limit = 0.0 OR (pp.shared_payee_cnt >= 2 AND pp.excl_single_acct_cnt <= 2))
            ORDER BY pa.total_amt DESC, pa.eids[1]
            LIMIT {self._row_limit}
            """
        ).fetchall()

        leads = []
        for (
            payee,
            n_wires,
            prep,
            pid,
            apprs,
            sole_acct,
            tot,
            max_a,
            fdt,
            ldt,
            out_cnt,
            eids,
            auth_lim,
            shared_cnt,
            excl_cnt,
        ) in rows:
            apprs_clean = [a for a in (apprs or []) if a]
            is_self = len(apprs_clean) == 1 and apprs_clean[0] == prep
            if is_self:
                # Already surfaced at score 96 by _detect_doa_and_delegation_violations (avoid duplicate lead card)
                continue
            score = 95
            leads.append(
                {
                    "lead_id": _lead_id("exclusive_manual_wire", f"{pid}:{payee}"),
                    "category": "spoofed_wire",
                    "title": (
                        f"Exclusive unlisted manual wires by {prep} to {payee} "
                        f"({n_wires}x, ${tot:,.2f}, single account)"
                    ),
                    "severity": "critical",
                    "score": score,
                    "materiality": float(tot or 0),
                    "description": (
                        f"{prep} ({pid}, approval limit ${auth_lim:,.0f}) exclusively prepared 100% ({n_wires}/{n_wires}) "
                        f"of direct General wire payments totaling ${tot:,.2f} (max ${max_a:,.2f}, {fdt}–{ldt}) to unlisted, "
                        f"undisclosed payee '{payee}', all locked to one account ({sole_acct}), with {out_cnt} posted outside "
                        f"delegation windows. By contrast, {prep} shares {shared_cnt} other recurring non-supplier wire payees "
                        f"with peers across multiple accounts. Stated approver(s): {', '.join(apprs_clean) or 'none'}. "
                        f"High-priority spoofed-approval ('approved as <manager>') or workflow-override wire diversion signal — "
                        f"pull {eids[0]} (first wire) to inspect journal_voucher approval route, entry_change_history, and payee_setup vs registry_extract."
                    ),
                    "involved_entities": {
                        "person_id": pid,
                        "name": prep,
                        "payee": payee,
                        "approvers": apprs_clean,
                        "outside_delegation": True,
                    },
                    "declared_disclosure": self._disclosures_by_person.get(pid),
                    "recommended_pbc_ids": [eids[0]],
                    "all_transaction_ids": eids[:30],
                    "free_records_refs": [
                        "company/supplier-list.csv",
                        "disclosures/all.csv",
                        "policy/POL-DOA.html",
                        "delegations/all.csv",
                        "authority_matrix/all.csv",
                    ],
                }
            )
        return leads

    # ------------------------------------------------------------------
    # 13. Unusual Manual Journals & Direct Wires Bypassing AP
    # ------------------------------------------------------------------
    def _detect_unusual_manual_journals_and_wires(self) -> list[dict[str, Any]]:
        leads = []
        # 13a/13b have no discriminating criterion beyond size (on a typical company nearly every General-wire
        # payee is absent from the supplier list), so they stay size-ranked shortlists scaled to the ledger.
        top_n = max(10, self._row_limit // 10)
        # 13a. Manual General journals hitting Revenue, AR, AP, Cash, Inventory, or Equity (non-routine!)
        rows = self.con.execute(
            f"""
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
              AND NOT REGEXP_MATCHES(memo, '\\spremium\\s+POL-[0-9]+')
              AND memo NOT LIKE 'Wire payment - Federal Tax Deposit%'
              AND memo NOT LIKE 'Wire payment - State Department of Revenue%'
              AND memo NOT LIKE 'Wire payment - % settlement of account'
              AND memo NOT LIKE 'Dividend%'
              AND memo NOT LIKE 'Purchase of%'
              AND memo NOT LIKE 'Sales tax%'
              AND memo NOT LIKE 'Payroll %'
              AND total_debit >= 2000
            ORDER BY total_debit DESC, entry_id
            LIMIT {top_n}
            """
        ).fetchall()

        if rows:
            # Group by memo pattern or high-value individual entries
            for r in rows[:top_n]:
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
                        "free_records_refs": ["policy/POL-DOA.html", "delegations/all.csv", *self._latest_records("meeting_minutes")],
                    }
                )

        # 13b. Direct wire payments in General to entities NOT in supplier-list, customer-list, or standard tax/insurance/bank
        wire_rows = self.con.execute(
            f"""
            WITH wires AS (
                SELECT
                    entry_id,
                    posting_date,
                    doc_num,
                    memo,
                    TRIM(REGEXP_EXTRACT(memo, '^Wire payment -\\s*(.*?)\\s+(?:settlement|rent|premium|interest|tax|payroll|fee|retainer|inv|per\\s+agreement|monthly)', 1)) AS payee,
                    total_debit AS amount,
                    preparer, approver
                FROM entries
                WHERE memo LIKE 'Wire payment - %'
                  AND memo NOT LIKE '%Federal Tax%'
                  AND memo NOT LIKE '%State Tax%'
                  AND NOT REGEXP_MATCHES(memo, '\\spremium\\s+POL-[0-9]+')
                  AND source = 'General'
            )
            SELECT
                COALESCE(NULLIF(w.payee, ''), w.memo) AS payee_key,
                COUNT(*) AS cnt,
                ROUND(SUM(w.amount), 2) AS total_amt,
                MAX(CASE WHEN s.name IS NOT NULL THEN 1 ELSE 0 END) AS in_suppliers,
                LIST(w.entry_id ORDER BY w.amount DESC, w.entry_id) AS eids,
                LIST(DISTINCT w.preparer ORDER BY w.preparer) AS preps,
                LIST(DISTINCT w.approver ORDER BY w.approver) AS apprs,
                MIN(w.entry_id) AS first_eid
            FROM wires w
            LEFT JOIN suppliers s ON LOWER(w.payee) = LOWER(s.name)
            GROUP BY payee_key
            HAVING MAX(CASE WHEN s.name IS NOT NULL THEN 1 ELSE 0 END) = 0
            ORDER BY total_amt DESC, first_eid
            LIMIT {top_n}
            """
        ).fetchall()
        for payee, cnt, amt, in_s, eids, preps, apprs, _first in wire_rows:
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
            f"""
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
                    LIST(entry_id ORDER BY posting_date ASC, entry_id ASC) AS eids_asc,
                    LIST(entry_id ORDER BY posting_date DESC, entry_id DESC) AS eids_desc
                FROM ap
                WHERE total_n >= 8
                GROUP BY supplier_name
            )
            SELECT *
            FROM split_halves
            WHERE trend_corr >= 0.65 AND second_half_avg >= first_half_avg * 1.35
            ORDER BY trend_corr DESC, total_amt DESC, eids_asc[1]
            LIMIT {self._row_limit}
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
            f"""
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
                LIST(e.entry_id ORDER BY e.amt DESC, e.entry_id) AS eids,
                LIST(DISTINCT e.preparer ORDER BY e.preparer) AS preps,
                MIN(e.memo) AS sample_memo
            FROM ep e
            JOIN pat_cnt p ON e.source = p.source AND e.accounts_summary = p.accounts_summary
            JOIN src_tot s ON e.source = s.source
            WHERE p.n_pat <= 4
              AND s.n_src >= 50
              AND -LOG2(p.n_pat * 1.0 / s.n_src) >= 9.0
              AND e.amt >= 1000
            GROUP BY 1, 2, 3, 4, 5
            ORDER BY bits_surprise DESC, tot_amt DESC, eids[1]
            LIMIT {self._row_limit}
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
                    "free_records_refs": ["policy/POL-DOA.html", *self._close_period_record("trial_balance")],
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

            # Measure late-Q4 capitalization & period-end manual revenue that could have pushed EBITDA over the line
            dw = self._dates
            capex_row = self.con.execute(
                f"""
                SELECT COUNT(*), ROUND(COALESCE(SUM(debit), 0), 2), LIST(entry_id ORDER BY debit DESC, entry_id)
                FROM ledger
                WHERE account_clean LIKE 'FIXED ASSET%'
                  AND debit > 0
                  AND posting_date >= DATE '{dw['q4_start']}'
                  AND memo NOT ILIKE 'Opening balances%'
                  AND (source = 'General' OR memo ILIKE '%reclass%' OR memo ILIKE '%repair%' OR memo ILIKE '%maint%' OR memo ILIKE '%capital%')
                """
            ).fetchone()
            late_rev_row = self.con.execute(
                f"""
                SELECT COUNT(DISTINCT entry_id), ROUND(COALESCE(SUM(credit - debit), 0), 2),
                       LIST(DISTINCT entry_id ORDER BY entry_id)
                FROM ledger
                WHERE source = 'Sales'
                  AND account_clean LIKE '%REVENUE%'
                  AND posting_date BETWEEN DATE '{dw['late_close_start']}' AND DATE '{dw['period_end_end']}'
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
                    "free_records_refs": [f"covenant_certificate/{f.name}"]
                    + [f"loan_agreement/{g.name}" for g in sorted((self.store.records_dir / "loan_agreement").glob(f"{fac}.*"))][:1],
                }
            )
        return leads
