"""ClickHouse Real-Time Forensic OLAP & AI Agent Observability Engine (chDB + ClickHouse Cloud).

Built for the ClickHouse side challenge ("Best Build on ClickHouse"):
- **Default local mode (zero Docker / zero config)**: Runs real embedded ClickHouse C++ OLAP
  via `chdb` directly on `data/<dataset>/ledger.csv` (or `ledger.csv.gz`) plus an embedded
  persistent ClickHouse `MergeTree` observability database at `data/clickhouse_telemetry/`.
- **Optional ClickHouse Cloud mirror**: when `CLICKHOUSE_HOST` and `CLICKHOUSE_PASSWORD` are set in `.env`,
  every telemetry row is also written to ClickHouse Cloud over HTTPS (`:8443`, table `audit_telemetry`).
  Ledger analytics and the SQL explorer always run locally in chDB.

Forensic capabilities powered by ClickHouse SQL:
1. Sub-second OLAP ledger profiling (exact quantiles `quantileExact`, `uniqExact`, `countIf`, `sumIf`).
2. Benford's Law first-digit divergence (`chi-squared` + Mean Absolute Deviation) + anomalous accounts.
3. Channel / source amount distributions (P50 / P95 / P99 / Max, auto-matched vs manual approval rates).
4. Monthly operational velocity & weekend / round-dollar anomaly time-series.
5. Real-time AI & audit agent telemetry (`audit_telemetry` MergeTree table: scan latency P50/P95,
   PBC unit spend vs cache savings, preflight safety checks, AI extraction calls).
6. Safe read-only interactive ClickHouse SQL runner (`SELECT` / `WITH` only, strictly sanitized).
"""
from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from backend.config import settings

log = logging.getLogger(__name__)

try:
    import chdb  # type: ignore[import-not-found]
    import chdb.session as chdb_session  # type: ignore[import-not-found]

    CHDB_AVAILABLE = True
    CHDB_VERSION = ".".join(str(x) for x in getattr(chdb, "chdb_version", ())) or getattr(chdb, "__version__", "unknown")
except ImportError:
    chdb = None  # type: ignore[assignment]
    chdb_session = None  # type: ignore[assignment]
    CHDB_AVAILABLE = False
    CHDB_VERSION = None

_SESSION_LOCK = threading.RLock()
_OBS_SESSION: Any = None
_OLAP_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}

# Theoretical Benford first-digit probabilities (digits 1..9)
BENFORD_EXPECTED = {d: math.log10(1.0 + 1.0 / d) for d in range(1, 10)}

# Strictly forbid mutating or external-I/O SQL constructs in the interactive read-only SQL explorer
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|ATTACH|DETACH|RENAME|KILL|SYSTEM|"
    r"GRANT|REVOKE|SET|OPTIMIZE|EXCHANGE|MOVE|WATCH|LIVE|INTO\s+OUTFILE|"
    r"file|url|remote|remoteSecure|s3|s3Cluster|hdfs|jdbc|odbc|mysql|postgresql|mongodb|input|executable|"
    r"information_schema)\b",
    re.I,
)
# Syntax that can hide keywords from the check above or move data out of the query: comments, per-query SETTINGS,
# output FORMAT clauses and INTO OUTFILE / FROM INFILE (comment tricks such as INTO/**/OUTFILE got through before).
_BLOCKED_SYNTAX_RE = re.compile(r"/\*|\*/|--|#|\b(OUTFILE|INFILE|SETTINGS)\b|\bFORMAT\s+[A-Za-z]", re.I)
# Every ClickHouse table function reads or writes something outside the query (files, sqlite, URLs, sockets, other
# tables) except these pure generators. The full list is read from chDB itself, so new versions stay covered.
_TABLE_FN_ALLOW = {"numbers", "numbers_mt", "zeros", "zeros_mt", "generate_series", "generateseries", "values",
                   "format", "null", "primes", "view"}
_TABLE_FN_BLOCK: set[str] | None = None

PRESET_QUERIES: list[dict[str, str]] = [
    {
        "id": "source_quantiles",
        "label": "Amount Quantiles by Source (P50 / P95 / Max)",
        "sql": (
            'SELECT toString("Source") AS source, count() AS lines, uniqExact("Entry number") AS entries, '
            'round(quantileExact(0.50)(toFloat64OrZero(toString("Debit"))), 2) AS p50_debit, '
            'round(quantileExact(0.95)(toFloat64OrZero(toString("Debit"))), 2) AS p95_debit, '
            'round(max(toFloat64OrZero(toString("Debit"))), 2) AS max_debit '
            'FROM ledger WHERE toFloat64OrZero(toString("Debit")) > 0 '
            'GROUP BY source ORDER BY entries DESC LIMIT 20'
        ),
    },
    {
        "id": "self_approvals",
        "label": "Self-Approved Entries by Preparer",
        "sql": (
            'SELECT toString("Preparer") AS preparer, toString("Preparer ID") AS person_id, '
            'uniqExact("Entry number") AS self_approved_entries, '
            'round(sum(toFloat64OrZero(toString("Debit"))), 2) AS total_debit '
            'FROM ledger '
            'WHERE coalesce(toString("Preparer ID"), \'\') != \'\' '
            'AND coalesce(toString("Preparer ID"), \'\') = coalesce(toString("Approver ID"), \'\') '
            'GROUP BY preparer, person_id ORDER BY self_approved_entries DESC LIMIT 20'
        ),
    },
    {
        "id": "top_manual_accounts",
        "label": "Top Manual-Prepared Accounts by Volume",
        "sql": (
            'SELECT toString("Account") AS account, uniqExact("Entry number") AS entries, '
            'uniqExact("Preparer ID") AS distinct_preparers, '
            'round(sum(toFloat64OrZero(toString("Debit"))), 2) AS total_debit '
            'FROM ledger WHERE coalesce(toString("Preparer ID"), \'\') != \'\' AND toFloat64OrZero(toString("Debit")) > 0 '
            'GROUP BY account ORDER BY total_debit DESC LIMIT 20'
        ),
    },
    {
        "id": "expense_cliff",
        "label": "Expense Claims Distribution ($100 Buckets)",
        "sql": (
            'SELECT floor(entry_amt / 100) * 100 AS bucket_usd, count() AS claims, '
            'round(sum(entry_amt), 2) AS total_usd '
            'FROM (SELECT "Entry number" AS eid, sum(toFloat64OrZero(toString("Debit"))) AS entry_amt '
            'FROM ledger WHERE toString("Source") = \'Expense Claims\' GROUP BY eid) '
            'WHERE entry_amt BETWEEN 100 AND 999.99 '
            'GROUP BY bucket_usd ORDER BY bucket_usd ASC'
        ),
    },
]


def _cloud_configured() -> bool:
    host = (settings.clickhouse_host or "").strip()
    return bool(host and host not in ("localhost", "127.0.0.1") and settings.clickhouse_password)


def _cloud_base_url() -> str:
    host = settings.clickhouse_host.strip()
    if host.startswith("http://") or host.startswith("https://"):
        return host.rstrip("/")
    scheme = "https" if settings.clickhouse_secure else "http"
    return f"{scheme}://{host}:{settings.clickhouse_port}"


def _cloud_query_json(sql: str) -> dict[str, Any]:
    url = f"{_cloud_base_url()}/"
    params = {"database": settings.clickhouse_database, "default_format": "JSON"}
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            url,
            params=params,
            content=sql.encode("utf-8"),
            auth=(settings.clickhouse_user, settings.clickhouse_password),
        )
        resp.raise_for_status()
        if not resp.text.strip():
            return {"data": [], "meta": [], "statistics": {}}
        return resp.json()


def _resolve_ledger_file(dataset: str) -> Path | None:
    ds_dir = settings.data_dir / dataset
    for candidate in (
        ds_dir / "ledger.csv",
        ds_dir / "ledger.csv.gz",
        ds_dir / "raw" / "ledger.csv.gz",
    ):
        if candidate.exists():
            return candidate
    return None


def _file_table_expr(path: Path) -> str:
    safe_path = path.resolve().as_posix().replace("'", "\\'")
    return f"file('{safe_path}', CSVWithNames)"


def _chdb_query_json(sql: str) -> dict[str, Any]:
    if not CHDB_AVAILABLE or chdb is None:
        raise RuntimeError("chdb is not installed")
    with _SESSION_LOCK:
        sess = _get_obs_session()
        raw = str(sess.query(sql, "JSON")) if sess is not None else str(chdb.query(sql, "JSON"))
    if not raw.strip():
        return {"data": [], "meta": [], "statistics": {}}
    return json.loads(raw)


def _get_obs_session() -> Any:
    """Singleton persistent chDB MergeTree session for real-time agent/audit observability."""
    global _OBS_SESSION
    if not CHDB_AVAILABLE or chdb_session is None:
        return None
    with _SESSION_LOCK:
        if _OBS_SESSION is not None:
            return _OBS_SESSION
        obs_dir = settings.data_dir / "clickhouse_telemetry"
        obs_dir.mkdir(parents=True, exist_ok=True)
        sess = chdb_session.Session(str(obs_dir))
        sess.query("CREATE DATABASE IF NOT EXISTS fp_obs")
        sess.query(
            """
            CREATE TABLE IF NOT EXISTS fp_obs.audit_telemetry (
                ts DateTime64(3, 'UTC'),
                dataset LowCardinality(String),
                event_type LowCardinality(String),
                actor String,
                elapsed_ms Float64,
                units_delta Int32,
                cache_hit UInt8,
                detail String
            ) ENGINE = MergeTree()
            ORDER BY (dataset, event_type, ts)
            """
        )
        _OBS_SESSION = sess
        return _OBS_SESSION


def _sql_quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def log_telemetry_event(
    *,
    dataset: str,
    event_type: str,
    actor: str = "system",
    elapsed_ms: float = 0.0,
    units_delta: int = 0,
    cache_hit: bool = False,
    detail: str = "",
) -> None:
    """Append a real-time audit/agent telemetry event into ClickHouse MergeTree (best-effort, non-blocking)."""
    if not CHDB_AVAILABLE:
        return
    ts_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    insert_sql = (
        "INSERT INTO fp_obs.audit_telemetry "
        "(ts, dataset, event_type, actor, elapsed_ms, units_delta, cache_hit, detail) VALUES ("
        f"{_sql_quote(ts_str)}, {_sql_quote(dataset)}, {_sql_quote(event_type)}, "
        f"{_sql_quote(actor[:80])}, {float(elapsed_ms):.2f}, {int(units_delta)}, "
        f"{1 if cache_hit else 0}, {_sql_quote(detail[:240])})"
    )
    try:
        with _SESSION_LOCK:
            sess = _get_obs_session()
            if sess is not None:
                sess.query(insert_sql)
    except Exception as exc:  # noqa: BLE001
        log.debug("ClickHouse chDB telemetry insert skipped: %s", exc)
    if _cloud_configured():
        # Mirror the same row to ClickHouse Cloud in the background, so a slow network never delays a request.
        threading.Thread(target=_mirror_to_cloud, args=(insert_sql.replace("fp_obs.audit_telemetry",
                         "audit_telemetry", 1),), daemon=True).start()


_CLOUD_TABLE_READY = False


def _mirror_to_cloud(insert_sql: str) -> None:
    """Create the telemetry table on ClickHouse Cloud once, then insert one row (best effort, logged on failure)."""
    global _CLOUD_TABLE_READY
    try:
        if not _CLOUD_TABLE_READY:
            _cloud_query_json(
                "CREATE TABLE IF NOT EXISTS audit_telemetry (ts DateTime64(3, 'UTC'), dataset LowCardinality(String),"
                " event_type LowCardinality(String), actor String, elapsed_ms Float64, units_delta Int32,"
                " cache_hit UInt8, detail String) ENGINE = MergeTree() ORDER BY (dataset, event_type, ts)")
            _CLOUD_TABLE_READY = True
        _cloud_query_json(insert_sql)
    except Exception as exc:  # noqa: BLE001
        log.warning("ClickHouse Cloud telemetry mirror failed: %s", exc)


def get_telemetry_summary(dataset: str | None = None) -> dict[str, Any]:
    """Query real-time agent/audit observability metrics from ClickHouse MergeTree."""
    if not CHDB_AVAILABLE:
        return {"available": False, "total_events": 0, "by_event_type": [], "recent_events": []}
    where = f"WHERE dataset = {_sql_quote(dataset)}" if dataset else ""
    try:
        with _SESSION_LOCK:
            sess = _get_obs_session()
            if sess is None:
                return {"available": False, "total_events": 0, "by_event_type": [], "recent_events": []}
            agg_raw = str(
                sess.query(
                    f"""
                    SELECT
                        event_type,
                        count() AS events,
                        round(quantile(0.5)(elapsed_ms), 1) AS p50_ms,
                        round(quantile(0.95)(elapsed_ms), 1) AS p95_ms,
                        sum(units_delta) AS metered_units,
                        countIf(cache_hit = 1) AS cache_hits
                    FROM fp_obs.audit_telemetry
                    {where}
                    GROUP BY event_type
                    ORDER BY events DESC
                    """,
                    "JSON",
                )
            )
            rec_raw = str(
                sess.query(
                    f"""
                    SELECT
                        toString(ts) AS ts,
                        dataset,
                        event_type,
                        actor,
                        round(elapsed_ms, 1) AS elapsed_ms,
                        units_delta,
                        cache_hit,
                        detail
                    FROM fp_obs.audit_telemetry
                    {where}
                    ORDER BY ts DESC
                    LIMIT 15
                    """,
                    "JSON",
                )
            )
        agg = json.loads(agg_raw).get("data", []) if agg_raw.strip() else []
        recent = json.loads(rec_raw).get("data", []) if rec_raw.strip() else []
        total_events = sum(int(r.get("events", 0)) for r in agg)
        total_cache_hits = sum(int(r.get("cache_hits", 0)) for r in agg)
        total_units = sum(int(r.get("metered_units", 0)) for r in agg)
        return {
            "available": True,
            "engine": "chDB MergeTree",
            "total_events": total_events,
            "total_cache_hits": total_cache_hits,
            "total_units_logged": total_units,
            "by_event_type": agg,
            "recent_events": recent,
        }
    except Exception as exc:  # noqa: BLE001
        log.debug("ClickHouse telemetry query error: %s", exc)
        return {"available": False, "total_events": 0, "by_event_type": [], "recent_events": [], "error": str(exc)}


def get_clickhouse_status() -> dict[str, Any]:
    cloud = _cloud_configured()
    return {
        "available": CHDB_AVAILABLE or cloud,
        "mode": "cloud+chdb" if (cloud and CHDB_AVAILABLE) else ("cloud" if cloud else ("chdb" if CHDB_AVAILABLE else "unavailable")),
        # What Cloud is actually used for: telemetry rows are mirrored there; ledger analytics always run in chDB.
        "cloud_used_for": ["telemetry_mirror"] if cloud else [],
        "chdb_installed": CHDB_AVAILABLE,
        "chdb_version": CHDB_VERSION,
        "cloud_configured": cloud,
        "cloud_host": settings.clickhouse_host if cloud else None,
        "telemetry_engine": "MergeTree (fp_obs.audit_telemetry)" if CHDB_AVAILABLE else None,
    }


def get_forensic_olap(dataset: str, *, refresh: bool = False) -> dict[str, Any]:
    """Run real ClickHouse SQL OLAP forensic analytics directly on the dataset ledger."""
    if not CHDB_AVAILABLE:
        return {"available": False, "dataset": dataset, "error": "chdb is not installed"}

    ledger_file = _resolve_ledger_file(dataset)
    if not ledger_file:
        return {"available": False, "dataset": dataset, "error": f"Ledger file not found for '{dataset}'"}

    mtime = ledger_file.stat().st_mtime
    cached = _OLAP_CACHE.get(dataset)
    if cached and not refresh and cached[0] == mtime:
        return {**cached[1], "telemetry": get_telemetry_summary(dataset)}

    src = _file_table_expr(ledger_file)
    t0 = time.perf_counter()

    # 1. Core scale & throughput profile
    core_res = _chdb_query_json(
        f"""
        WITH base AS (
            SELECT
                toString("Entry number") AS eid,
                toString("Account") AS acct,
                toString("Source") AS src_name,
                coalesce(toString("Preparer ID"), '') AS prep_id,
                coalesce(toString("Approver ID"), '') AS appr_id,
                toFloat64OrZero(toString("Debit")) AS debit_val
            FROM {src}
        )
        SELECT
            count() AS total_lines,
            uniqExact(eid) AS total_entries,
            uniqExact(acct) AS distinct_accounts,
            uniqExact(src_name) AS distinct_sources,
            uniqExactIf(prep_id, prep_id != '') AS distinct_human_preparers,
            round(sum(debit_val), 2) AS total_debits,
            round(quantileExact(0.50)(debit_val), 2) AS median_line_debit,
            round(quantileExact(0.95)(debit_val), 2) AS p95_line_debit,
            round(quantileExact(0.99)(debit_val), 2) AS p99_line_debit,
            round(max(debit_val), 2) AS max_line_debit,
            uniqExactIf(eid, prep_id != '' AND prep_id = appr_id) AS self_approved_entries
        FROM base
        WHERE debit_val > 0
        """
    )

    # 2. Per-source ClickHouse quantiles & control-bypass density
    sources_res = _chdb_query_json(
        f"""
        WITH base AS (
            SELECT
                toString("Entry number") AS eid,
                toString("Source") AS source,
                coalesce(toString("Preparer ID"), '') AS prep_id,
                coalesce(toString("Approver"), '') AS appr_name,
                coalesce(toString("Approver ID"), '') AS appr_id,
                toFloat64OrZero(toString("Debit")) AS debit_val
            FROM {src}
        )
        SELECT
            source,
            count() AS lines,
            uniqExact(eid) AS entries,
            uniqExactIf(prep_id, prep_id != '') AS human_preparers,
            uniqExactIf(eid, appr_name = '') AS unapproved_entries,
            uniqExactIf(eid, prep_id != '' AND prep_id = appr_id) AS self_approved_entries,
            round(sum(debit_val), 2) AS total_debit,
            round(quantileExact(0.50)(debit_val), 2) AS p50_debit,
            round(quantileExact(0.95)(debit_val), 2) AS p95_debit,
            round(max(debit_val), 2) AS max_debit
        FROM base
        WHERE debit_val > 0
        GROUP BY source
        ORDER BY total_debit DESC
        LIMIT 16
        """
    )

    # 3. Benford's Law first-digit analysis in ClickHouse SQL
    benford_res = _chdb_query_json(
        f"""
        WITH entries_agg AS (
            SELECT
                toString("Entry number") AS eid,
                sum(toFloat64OrZero(toString("Debit"))) AS amt
            FROM {src}
            GROUP BY eid
            HAVING amt >= 10
        )
        SELECT
            toUInt8OrZero(substring(replaceRegexpOne(toString(amt), '^0+\\.?', ''), 1, 1)) AS digit,
            count() AS cnt
        FROM entries_agg
        WHERE digit BETWEEN 1 AND 9
        GROUP BY digit
        ORDER BY digit ASC
        """
    )

    # 4. Top preparers by volume & manual override rate (non-SYSTEM)
    preparers_res = _chdb_query_json(
        f"""
        WITH base AS (
            SELECT
                toString("Entry number") AS eid,
                coalesce(toString("Preparer"), '') AS preparer,
                coalesce(toString("Preparer ID"), '') AS person_id,
                coalesce(toString("Approver ID"), '') AS appr_id,
                toString("Source") AS src_name,
                toFloat64OrZero(toString("Debit")) AS debit_val
            FROM {src}
        )
        SELECT
            preparer,
            person_id,
            uniqExact(eid) AS entries,
            uniqExact(src_name) AS sources_touched,
            uniqExactIf(eid, person_id = appr_id) AS self_approved,
            round(sum(debit_val), 2) AS total_debit,
            round(quantileExact(0.95)(debit_val), 2) AS p95_debit
        FROM base
        WHERE person_id != '' AND debit_val > 0
        GROUP BY preparer, person_id
        ORDER BY total_debit DESC
        LIMIT 12
        """
    )

    # 5. Monthly velocity & round-dollar anomalies in ClickHouse SQL
    monthly_res = _chdb_query_json(
        f"""
        WITH per_entry AS (
            SELECT
                toString("Entry number") AS eid,
                any(toString("Posting date")) AS dt_raw,
                sum(toFloat64OrZero(toString("Debit"))) AS amt
            FROM {src}
            GROUP BY eid
        ),
        parsed AS (
            SELECT
                eid,
                coalesce(parseDateTimeBestEffortOrNull(dt_raw), toDateTime('1970-01-01 00:00:00')) AS dt,
                amt
            FROM per_entry
        )
        SELECT
            formatDateTime(toStartOfMonth(dt), '%Y-%m') AS month,
            count() AS entries,
            round(sum(amt), 2) AS total_debit,
            countIf(toDayOfWeek(dt) IN (6, 7)) AS weekend_entries,
            countIf(amt >= 100 AND (amt - floor(amt)) = 0 AND toInt64(amt) % 100 = 0) AS round_hundred_entries
        FROM parsed
        WHERE dt > toDateTime('2000-01-01 00:00:00')
        GROUP BY month
        ORDER BY month ASC
        """
    )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    core_row = (core_res.get("data") or [{}])[0]
    core_stats = core_res.get("statistics") or {}
    rows_read = int(core_stats.get("rows_read") or core_row.get("total_lines") or 0)
    bytes_read = int(core_stats.get("bytes_read") or 0)
    throughput_rps = int(rows_read / max(float(core_stats.get("elapsed") or 0.001), 0.001))

    # Compute Benford chi-squared & MAD
    benford_rows = benford_res.get("data") or []
    benford_total = sum(int(r["cnt"]) for r in benford_rows) or 1
    benford_digits = []
    chi_sq = 0.0
    mad_sum = 0.0
    by_digit = {int(r["digit"]): int(r["cnt"]) for r in benford_rows}
    for d in range(1, 10):
        obs_cnt = by_digit.get(d, 0)
        obs_pct = obs_cnt / benford_total
        exp_pct = BENFORD_EXPECTED[d]
        exp_cnt = exp_pct * benford_total
        chi_sq += ((obs_cnt - exp_cnt) ** 2) / max(exp_cnt, 1.0)
        mad_sum += abs(obs_pct - exp_pct)
        benford_digits.append(
            {
                "digit": d,
                "count": obs_cnt,
                "observed_pct": round(obs_pct * 100.0, 2),
                "expected_pct": round(exp_pct * 100.0, 2),
                "delta_pct": round((obs_pct - exp_pct) * 100.0, 2),
            }
        )
    benford_mad = round(mad_sum / 9.0, 4)

    result = {
        "available": True,
        "dataset": dataset,
        "engine": get_clickhouse_status(),
        "elapsed_ms": elapsed_ms,
        "query_stats": {
            "rows_read": rows_read,
            "bytes_read": bytes_read,
            "throughput_rows_per_sec": throughput_rps,
            "ledger_file": ledger_file.name,
        },
        "core": core_row,
        "sources": sources_res.get("data") or [],
        "benford": {
            "sample_entries": benford_total,
            "chi_squared": round(chi_sq, 2),
            "mad": benford_mad,
            "conformity": (
                "Close conformity"
                if benford_mad < 0.006
                else ("Acceptable conformity" if benford_mad < 0.012 else ("Marginal conformity" if benford_mad < 0.015 else "Nonconforming (investigate)"))
            ),
            "digits": benford_digits,
        },
        "top_preparers": preparers_res.get("data") or [],
        "monthly": monthly_res.get("data") or [],
        "preset_queries": PRESET_QUERIES,
    }

    _OLAP_CACHE[dataset] = (mtime, result)
    log_telemetry_event(
        dataset=dataset,
        event_type="clickhouse_olap",
        elapsed_ms=elapsed_ms,
        cache_hit=False,
        detail=f"chDB scanned {rows_read:,} rows ({throughput_rps:,} rows/s), Benford MAD={benford_mad}",
    )
    return {**result, "telemetry": get_telemetry_summary(dataset)}


def _blocked_table_functions() -> set[str]:
    """Names of every table function chDB knows, minus the pure generators in _TABLE_FN_ALLOW (cached)."""
    global _TABLE_FN_BLOCK
    if _TABLE_FN_BLOCK is None:
        rows = _chdb_query_json("SELECT name FROM system.table_functions").get("data", [])
        _TABLE_FN_BLOCK = {str(r["name"]).lower() for r in rows} - _TABLE_FN_ALLOW
    return _TABLE_FN_BLOCK


def run_readonly_sql(dataset: str, sql: str, *, actor: str = "auditor") -> dict[str, Any]:
    """Execute a strictly read-only ClickHouse SELECT/WITH query over `ledger` via chDB."""
    if not CHDB_AVAILABLE:
        raise RuntimeError("chdb is not installed")
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL query is empty")
    if ";" in cleaned:
        raise ValueError("Multiple SQL statements are not allowed")
    upper_start = cleaned.lstrip("(").upper()
    if not (upper_start.startswith("SELECT") or upper_start.startswith("WITH")):
        raise ValueError("Only read-only SELECT / WITH queries are permitted")
    if _FORBIDDEN_SQL_RE.search(cleaned):
        raise ValueError("Query contains a disallowed keyword or external table function")
    if _BLOCKED_SYNTAX_RE.search(cleaned):
        raise ValueError("Comments, SETTINGS, FORMAT and INTO OUTFILE are not allowed")
    called = {m.lower() for m in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.sub(r'[`"]', "", cleaned))}
    if called & _blocked_table_functions():
        raise ValueError("Table functions are not allowed; query the `ledger` table")

    ledger_file = _resolve_ledger_file(dataset)
    if not ledger_file:
        raise FileNotFoundError(f"Ledger file not found for dataset '{dataset}'")

    # Rewrite `FROM ledger` / `JOIN ledger` safely to ClickHouse's vectorized file() table
    src = _file_table_expr(ledger_file)
    rewritten = re.sub(r"\b(FROM|JOIN)\s+ledger\b", rf"\1 {src}", cleaned, flags=re.I)
    if "LIMIT" not in rewritten.upper():
        rewritten = f"{rewritten} LIMIT 100"

    t0 = time.perf_counter()
    res = _chdb_query_json(rewritten)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    rows = (res.get("data") or [])[:100]
    columns = [m["name"] for m in (res.get("meta") or [])]
    stats = res.get("statistics") or {}

    log_telemetry_event(
        dataset=dataset,
        event_type="clickhouse_sql",
        actor=actor,
        elapsed_ms=elapsed_ms,
        detail=cleaned[:160],
    )
    return {
        "dataset": dataset,
        "engine": f"ClickHouse chDB {CHDB_VERSION}",
        "elapsed_ms": elapsed_ms,
        "rows_read": int(stats.get("rows_read") or 0),
        "bytes_read": int(stats.get("bytes_read") or 0),
        "row_count": len(rows),
        "columns": columns,
        "rows": rows,
    }
