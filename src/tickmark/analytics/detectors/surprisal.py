"""Detector D17: Rare (Source, Dr, Cr) Accounting-Signature Surprisal Catch-All for novel schemes."""

from __future__ import annotations

import math

from tickmark.analytics.detectors.registry import RawSignal
from tickmark.parsers.policy_extractor import CompanyBaseline
from tickmark.storage.duckdb_store import DuckDBStore


def detect_d17_rare_signature_surprisal(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D17: Empirical information surprisal I(s) = -log2((c(s)+0.5)/(N+0.5*|S|)) >= 10 bits & material."""
    tot_row = db.fetchone_dict(
        "SELECT COUNT(*) AS n, COUNT(DISTINCT acct_signature) AS s FROM ledger_entries WHERE NOT is_neutralized"
    )
    if not tot_row or int(tot_row["n"]) == 0:
        return []
    n_total = float(tot_row["n"])
    n_sigs = float(tot_row["s"])

    rows = db.fetchall_dicts(
        """
        WITH src_p90 AS (
          SELECT source, quantile_cont(CAST(gross_amount AS DOUBLE), 0.90) AS p90_amt
          FROM ledger_entries
          WHERE NOT is_neutralized
          GROUP BY source
        ),
        sig_counts AS (
          SELECT
            le.acct_signature,
            le.source,
            COUNT(*)::INTEGER AS cnt,
            SUM(le.gross_amount) AS total_amt,
            MAX(CAST(le.gross_amount AS DOUBLE)) AS max_amt,
            arg_max(le.entry_number, le.gross_amount) AS best_entry,
            arg_max(le.counterparty_id, le.gross_amount) AS top_cp,
            arg_max(le.counterparty_name, le.gross_amount) AS top_cp_name,
            list(le.entry_number ORDER BY le.gross_amount DESC)[1:15] AS entries,
            list(DISTINCT le.memo)[1:3] AS sample_memos
          FROM ledger_entries le
          WHERE NOT le.is_neutralized
            AND lower(le.memo) NOT LIKE '%dividend%'
            AND lower(le.memo) NOT LIKE '%purchase of%'
            AND lower(le.memo) NOT LIKE '%property tax%'
          GROUP BY le.acct_signature, le.source
        )
        SELECT sc.*, sp.p90_amt
        FROM sig_counts sc
        JOIN src_p90 sp ON sc.source = sp.source
        WHERE sc.cnt <= GREATEST(15, CAST(? * 0.001 AS INTEGER))
          AND sc.max_amt >= GREATEST(5000.0, COALESCE(sp.p90_amt, 5000.0))
        ORDER BY sc.cnt ASC, sc.total_amt DESC
        LIMIT 25
        """,
        [int(n_total)],
    )

    signals: list[RawSignal] = []
    for r in rows:
        cnt = int(r["cnt"])
        prob = (cnt + 0.5) / (n_total + 0.5 * n_sigs)
        surprisal_bits = -math.log2(prob)
        if surprisal_bits >= 9.5:
            p_val = float(min(max(prob * 2.0, 1e-6), 0.05))
            signals.append(
                RawSignal(
                    detector_id="D17",
                    scheme_family="D17_RARE_SIGNATURE_SURPRISAL",
                    entity_type="signature",
                    entity_id=f"sig:{r['source']}:{r['top_cp']}",
                    entity_label=f"{r['top_cp_name']} [{r['source']}]",
                    entry_number=r["best_entry"],
                    p_value=p_val,
                    effect_size=round(surprisal_bits, 2),
                    dollar_exposure=float(r["total_amt"]),
                    summary=(
                        f"Rare accounting signature ({cnt} entries, I={surprisal_bits:.1f} bits, "
                        f"${float(r['total_amt']):,.2f}): {r['acct_signature'][:95]}"
                    ),
                    evidence={
                        "signature": r["acct_signature"],
                        "count": cnt,
                        "surprisal_bits": round(surprisal_bits, 2),
                        "sample_memos": list(r["sample_memos"]),
                    },
                    related_entries=list(r["entries"]),
                )
            )
    return signals
