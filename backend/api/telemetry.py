"""Detector telemetry: how each detector and cross-document check reached its result."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from backend.api.common import get_client, get_leads, get_store, validate_dataset
from backend.auth import require_auditor
from backend.evidence_analyzer import EvidenceAnalyzer

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.get("/api/datasets/{dataset}/glassbox")
def get_glassbox_telemetry(dataset: str) -> dict[str, Any]:
    """Returns live DuckDB chart datasets proving visually how leads & smoking guns separate from normal noise."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    client = get_client(ds)
    overview = store.get_company_overview()
    leads = get_leads(ds)
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()

    # Limits come from the company's own policy files (or are inferred from the ledger), never from practice.
    cliffs = store.policy_cliffs()
    exp_lim = float(cliffs["expense_second_approval"])
    goods_lim = float(cliffs["goods_auto_match_limit"])
    band_lo, band_hi = round(exp_lim * 0.9, 2), round(exp_lim * 1.2, 2)

    # 1. Expense structuring cliff (non-round claims in [0.9L, L) vs claims in [L, 1.2L), L = parsed limit)
    expense_cliff = [
        {
            "name": r[0],
            "person_id": r[1],
            "under_500_nonround": int(r[2]),
            "over_500": int(r[3]),
            "total_claims": int(r[4]),
            "total_amount": float(r[5]),
            "sample_entry": r[6],
        }
        for r in store.fetchall(
            """
            WITH ec AS (
                SELECT entry_id, preparer, preparer_id, total_debit AS amt
                FROM entries WHERE source = 'Expense Claims'
            )
            SELECT
                preparer,
                preparer_id,
                SUM(CASE WHEN amt >= ? AND amt < ? AND (amt - FLOOR(amt)) > 0.001 THEN 1 ELSE 0 END) AS u500,
                SUM(CASE WHEN amt >= ? AND amt < ? THEN 1 ELSE 0 END) AS o500,
                COUNT(*) AS tot_cnt,
                ROUND(SUM(amt), 2) AS tot_amt,
                MIN(CASE WHEN amt >= ? AND amt < ? AND (amt - FLOOR(amt)) > 0.001 THEN entry_id END) AS sample_eid
            FROM ec
            GROUP BY preparer, preparer_id
            HAVING SUM(CASE WHEN amt >= ? AND amt < ? AND (amt - FLOOR(amt)) > 0.001 THEN 1 ELSE 0 END) >= 3
            ORDER BY u500 DESC, tot_amt DESC
            LIMIT 10
            """,
            [band_lo, exp_lim, exp_lim, band_hi, band_lo, exp_lim, band_lo, exp_lim],
        )
    ]

    # 2. Ghost payroll scatter (salary z-score vs pay variability in hourly/variable roles)
    payroll_scatter = [
        {
            "employee_no": r[0],
            "person_id": r[1],
            "name": r[2],
            "title": r[3],
            "slips": int(r[4]),
            "variability_ratio": float(r[5]),
            "med_gross": float(r[6]),
            "z_score": float(r[7] or 0.0),
            "sample_entry": r[8],
            "is_flat_outlier": bool(float(r[5]) <= 0.25 and float(r[7] or 0.0) >= 2.5),
        }
        for r in store.fetchall(
            """
            WITH slips AS (
                SELECT entry_id, posting_date, REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                       ROUND(SUM(CASE WHEN account_clean LIKE 'WAGES%' THEN debit ELSE 0 END), 2) AS gross
                FROM ledger WHERE source = 'Payroll'
                GROUP BY 1, 2, 3
            ),
            emp AS (
                SELECT s.emp_no, st.person_id, st.name, st.title,
                       COUNT(*) AS n_slips,
                       ROUND(COUNT(DISTINCT s.gross) * 1.0 / COUNT(*), 3) AS var_ratio,
                       ROUND(MEDIAN(s.gross), 2) AS med_gross,
                       MAX(s.entry_id) AS sample_eid
                FROM slips s JOIN staff st ON s.emp_no = st.employee_no
                GROUP BY 1, 2, 3, 4
                HAVING COUNT(*) >= 3
            ),
            t_stats AS (
                SELECT title, AVG(med_gross) AS avg_g, STDDEV_POP(med_gross) AS sd_g,
                       AVG(CASE WHEN var_ratio >= 0.9 THEN 1.0 ELSE 0.0 END) AS pct_var, COUNT(*) AS n_t
                FROM emp GROUP BY title
            )
            SELECT e.emp_no, e.person_id, e.name, e.title, e.n_slips, e.var_ratio, e.med_gross,
                   ROUND((e.med_gross - t.avg_g) / NULLIF(t.sd_g, 0), 2) AS z_score,
                   e.sample_eid
            FROM emp e JOIN t_stats t ON e.title = t.title
            WHERE t.n_t >= 5 AND t.pct_var >= 0.7
            ORDER BY z_score DESC
            LIMIT 90
            """
        )
    ]

    # 3. Goods 3-way match failures (below the auto-match limit, manually approved) payment lag vs count
    three_way_match = [
        {
            "supplier": r[0],
            "manual_count": int(r[1]),
            "avg_days_to_pay": float(r[2]) if r[2] is not None else 30.0,
            "total_amount": float(r[3]),
            "sample_entry": r[4],
        }
        for r in store.fetchall(
            """
            WITH ap AS (
                SELECT entry_id, posting_date, doc_num,
                       TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) AS supp, total_debit AS amt
                FROM entries
                WHERE source = 'Accounts Payable' AND memo LIKE '% inv %'
                  AND total_debit < ? AND approver != ''
                  AND doc_num NOT LIKE '%R' AND doc_num NOT LIKE '%-1' AND doc_num NOT LIKE '%-A' AND doc_num NOT LIKE '%/2'
                  AND memo NOT LIKE 'Void duplicate%'
            ),
            pay AS (
                SELECT TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supp,
                       TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num,
                       MIN(posting_date) AS pay_dt
                FROM entries WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
                GROUP BY 1, 2
            )
            SELECT a.supp, COUNT(*) AS cnt,
                   ROUND(AVG(DATEDIFF('day', a.posting_date, p.pay_dt)), 1) AS avg_lag,
                   ROUND(SUM(a.amt), 2) AS tot,
                   MIN(a.entry_id) AS sample_eid
            FROM ap a
            JOIN suppliers s ON LOWER(a.supp) = LOWER(s.name)
            LEFT JOIN pay p ON a.supp = p.supp AND a.doc_num = p.inv_num
            WHERE LOWER(COALESCE(s.category, '')) = 'goods'
            GROUP BY a.supp
            ORDER BY avg_lag ASC NULLS LAST, cnt DESC
            LIMIT 16
            """,
            [goods_lim],
        )
    ]

    # 4. Self-approval split: Inside active delegation vs Outside active delegation
    self_approvals = [
        {
            "name": r[0],
            "person_id": r[1],
            "delegated_count": int(r[2]),
            "unauthorized_count": int(r[3]),
            "unauthorized_wires": int(r[4]),
            "unauthorized_amount": float(r[5]),
            "sample_unauthorized": r[6],
        }
        for r in store.fetchall(
            """
            WITH sa AS (
                SELECT e.entry_id, e.preparer, e.preparer_id, e.total_debit, e.memo,
                       EXISTS (
                           SELECT 1 FROM delegations d
                           WHERE d.to_id = e.approver_id
                             AND e.posting_date BETWEEN TRY_CAST(d.valid_from AS DATE) AND TRY_CAST(d.valid_to AS DATE)
                       ) AS in_deleg
                FROM entries e
                WHERE e.preparer_id != '' AND e.preparer_id = e.approver_id
            )
            SELECT
                preparer, preparer_id,
                SUM(CASE WHEN in_deleg THEN 1 ELSE 0 END) AS del_cnt,
                SUM(CASE WHEN NOT in_deleg THEN 1 ELSE 0 END) AS unauth_cnt,
                SUM(CASE WHEN NOT in_deleg AND memo LIKE 'Wire payment - %' THEN 1 ELSE 0 END) AS unauth_wires,
                ROUND(SUM(CASE WHEN NOT in_deleg THEN total_debit ELSE 0 END), 2) AS unauth_amt,
                MIN(CASE WHEN NOT in_deleg THEN entry_id END) AS sample_unauth
            FROM sa
            GROUP BY preparer, preparer_id
            ORDER BY unauth_cnt DESC, del_cnt DESC
            """
        )
    ]

    # 5. Tweaked-suffix duplicate AP invoices (unvoided)
    tweaked_duplicates = [
        {
            "supplier": l["involved_entities"].get("supplier", l["title"]),
            "score": l["score"],
            "materiality": l["materiality"],
            "title": l["title"],
            "sample_entry": (l["recommended_pbc_ids"] or l["all_transaction_ids"] or [""])[0],
            "has_smoking_gun": any(
                tx in {t for sg in graph["smoking_guns"] for t in sg.get("transaction_ids", [])}
                for tx in l.get("all_transaction_ids", [])
            ),
        }
        for l in leads
        if l["category"] == "duplicate_payment"
    ][:10]

    # Detector category breakdown
    cat_counts: dict[str, int] = {}
    for l in leads:
        cat_counts[l["category"]] = cat_counts.get(l["category"], 0) + 1

    cached_tx_cnt = len(client.get_cached_tx_ids())
    confirmed_cnt = 0
    try:
        accs = client.list_accusations().get("accusations", [])
        confirmed_cnt = sum(1 for a in accs if a.get("correct") is True)
    except Exception:
        pass

    return {
        "dataset": ds,
        "funnel": {
            "ledger_lines": overview["total_lines"],
            "ledger_entries": overview["total_entries"],
            "detectors_run": 17,
            "leads_flagged": len(leads),
            "critical_leads": sum(1 for l in leads if l["severity"] == "critical"),
            "pbc_tx_fetched": cached_tx_cnt,
            "pbc_pct_of_entries": round((cached_tx_cnt / max(overview["total_entries"], 1)) * 100, 3),
            "smoking_guns": len(graph["smoking_guns"]),
            "confirmed_cases": confirmed_cnt,
        },
        "detector_breakdown": [
            {"category": k, "count": v}
            for k, v in sorted(cat_counts.items(), key=lambda kv: -kv[1])
        ],
        "charts": {
            "expense_cliff": expense_cliff,
            "payroll_scatter": payroll_scatter,
            "three_way_match": three_way_match,
            "self_approvals": self_approvals,
            "tweaked_duplicates": tweaked_duplicates,
        },
        "smoking_guns": graph["smoking_guns"],
    }
