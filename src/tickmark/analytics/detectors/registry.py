"""Base detector schema and full detector suite orchestrator."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from tickmark.parsers.policy_extractor import CompanyBaseline
from tickmark.storage.duckdb_store import DuckDBStore


@dataclass
class RawSignal:
    detector_id: str
    scheme_family: str
    entity_type: str       # 'supplier' | 'customer' | 'employee' | 'direct_wire' | 'site' | 'signature' | 'covenant'
    entity_id: str
    entity_label: str
    entry_number: str      # Primary GJ-* candidate (optimal b=1 first probe!)
    p_value: float
    effect_size: float
    dollar_exposure: float
    summary: str
    evidence: dict[str, Any] = field(default_factory=dict)
    related_entries: list[str] = field(default_factory=list)


DetectorFn = Callable[[DuckDBStore, CompanyBaseline], list[RawSignal]]


def load_company_baseline(db: DuckDBStore) -> CompanyBaseline:
    row = db.fetchone_dict("SELECT val_json FROM baseline_meta WHERE key = 'company_baseline'")
    if not row:
        return CompanyBaseline()
    return CompanyBaseline.model_validate_json(row["val_json"])


def run_all_detectors(db: DuckDBStore) -> list[RawSignal]:
    from tickmark.analytics.detectors.ap_proc import (
        detect_d01_related_supplier,
        detect_d02_duplicate_invoices,
        detect_d03_vendor_bank_hijack,
        detect_d04_ghost_direct_wire,
        detect_d05_doa_split_po,
        detect_d06_price_drift,
    )
    from tickmark.analytics.detectors.expense_payroll import (
        detect_d07_expense_anomalies,
        detect_d08_payroll_anomalies,
    )
    from tickmark.analytics.detectors.gl_treasury_sched import (
        detect_d11_opex_capitalization,
        detect_d12_undelegated_unreversed_gl,
        detect_d13_covenant_stress,
        detect_d14_round_tripping,
        detect_d15_schedule_discrepancies,
        detect_d16_sod_concentration,
    )
    from tickmark.analytics.detectors.revenue_inv import (
        detect_d09_revenue_cutoff,
        detect_d10_stock_count_anomalies,
    )
    from tickmark.analytics.detectors.surprisal import detect_d17_rare_signature_surprisal

    baseline = load_company_baseline(db)
    detectors: list[DetectorFn] = [
        detect_d01_related_supplier,
        detect_d02_duplicate_invoices,
        detect_d03_vendor_bank_hijack,
        detect_d04_ghost_direct_wire,
        detect_d05_doa_split_po,
        detect_d06_price_drift,
        detect_d07_expense_anomalies,
        detect_d08_payroll_anomalies,
        detect_d09_revenue_cutoff,
        detect_d10_stock_count_anomalies,
        detect_d11_opex_capitalization,
        detect_d12_undelegated_unreversed_gl,
        detect_d14_round_tripping,
        detect_d15_schedule_discrepancies,
        detect_d16_sod_concentration,
        detect_d17_rare_signature_surprisal,
    ]

    signals: list[RawSignal] = []
    for fn in detectors:
        signals.extend(fn(db, baseline))

    # Persist raw signals before D13 Covenant Stress Test so D13 can measure impact of D09-D12
    db.execute("DROP TABLE IF EXISTS raw_signals")
    db.execute(
        """
        CREATE TABLE raw_signals (
          signal_id VARCHAR,
          detector_id VARCHAR,
          scheme_family VARCHAR,
          entity_type VARCHAR,
          entity_id VARCHAR,
          entity_label VARCHAR,
          entry_number VARCHAR,
          p_value DOUBLE,
          effect_size DOUBLE,
          dollar_exposure DECIMAL(18,2),
          summary VARCHAR,
          evidence_json VARCHAR,
          related_entries_json VARCHAR
        )
        """
    )

    def _insert(batch: list[RawSignal]) -> None:
        rows = [
            (
                f"sig-{uuid.uuid4().hex[:12]}",
                s.detector_id,
                s.scheme_family,
                s.entity_type,
                s.entity_id,
                s.entity_label,
                s.entry_number,
                float(s.p_value),
                float(s.effect_size),
                round(float(s.dollar_exposure), 2),
                s.summary,
                json.dumps(s.evidence),
                json.dumps(s.related_entries[:50]),
            )
            for s in batch
        ]
        db.executemany("INSERT INTO raw_signals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)

    _insert(signals)
    d13_sigs = detect_d13_covenant_stress(db, baseline)
    if d13_sigs:
        _insert(d13_sigs)
        signals.extend(d13_sigs)

    return signals
