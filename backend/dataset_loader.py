"""Fast DuckDB dataset loader supporting 1M+ ledger rows and structured/unstructured company records."""
from __future__ import annotations

import copy
import csv
import gzip
import re
import shutil
import threading
import zipfile
from pathlib import Path
from typing import Any

import duckdb
import httpx

from backend.config import settings
from backend.doc_parser import extract_document_content, parse_prefixed_csv


def _parse_amount(raw: str | None) -> float:
    """Parse a money cell such as '250,000.00', 'USD 5,000' or '(1,200.00)'; blank or unparseable -> 0.0."""
    s = (raw or "").strip()
    negative = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    digits = re.sub(r"[^\d.]", "", s)
    try:
        val = float(digits) if digits and digits != "." else 0.0
    except ValueError:
        val = 0.0
    return -val if negative else val


class DatasetStore:
    """Thread-safe manager for a DuckDB database and parsed company records ('practice' or 'final')."""

    _instances: dict[str, "DatasetStore"] = {}
    _instances_lock = threading.Lock()

    @classmethod
    def get(cls, dataset: str = "practice") -> "DatasetStore":
        with cls._instances_lock:
            if dataset not in cls._instances:
                cls._instances[dataset] = cls(dataset)
            return cls._instances[dataset]

    def __init__(self, dataset: str = "practice"):
        self.dataset = dataset
        self.ds_dir = settings.dataset_dir(dataset)
        self.ledger_path = self._resolve_ledger_path()
        self.records_zip = (
            self.ds_dir / "records.zip"
            if (self.ds_dir / "records.zip").exists()
            else (
                self.ds_dir / "raw" / "records.zip"
                if (self.ds_dir / "raw" / "records.zip").exists()
                else self.ds_dir / "records.zip"
            )
        )
        self.records_dir = self.ds_dir / "records"
        self.db_path = self.ds_dir / "ledger.duckdb"
        self._con: duckdb.DuckDBPyConnection | None = None
        self.lock = threading.RLock()
        # get_entry_detail memo: the ledger and reference tables never change after the DuckDB build
        self._detail_cache: dict[str, dict[str, Any]] = {}

    def _resolve_ledger_path(self) -> Path:
        for candidate in (
            self.ds_dir / "ledger.csv.gz",
            self.ds_dir / "raw" / "ledger.csv.gz",
            self.ds_dir / "ledger.csv",
        ):
            if candidate.exists():
                return candidate
        return self.ds_dir / "ledger.csv.gz"

    def ensure_downloaded(self) -> dict[str, Any]:
        """Download ledger.csv.gz and records.zip if not present locally (free, no token needed)."""
        self.ledger_path = self._resolve_ledger_path()
        base = settings.audit_clue_base_url.rstrip("/")
        downloaded = []
        needs_ledger = not self.ledger_path.exists()
        needs_records = not self.records_zip.exists() and not (self.records_dir / "index.csv").exists()
        if (needs_ledger or needs_records) and settings.block_api_requests:
            raise RuntimeError(
                "Blocked outbound Audit Clue API download: Developer Mode 'Block All API Requests' is ON. "
                "Disable it in the ⋮ menu to download dataset files."
            )
        if needs_ledger or needs_records:
            with httpx.Client(timeout=180.0, follow_redirects=True) as client:
                if needs_ledger:
                    r = client.get(f"{base}/api/{self.dataset}/downloads/ledger")
                    r.raise_for_status()
                    self.ledger_path.write_bytes(r.content)
                    downloaded.append("ledger")
                if needs_records:
                    r = client.get(f"{base}/api/{self.dataset}/downloads/records")
                    r.raise_for_status()
                    self.records_zip.write_bytes(r.content)
                    downloaded.append("records")
        if self.records_zip.exists() and not (self.records_dir / "index.csv").exists():
            self.records_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(self.records_zip, "r") as zf:
                zf.extractall(self.records_dir)
        # Keep decompressed ledger.csv alongside ledger.csv.gz so engine.load works on the same folder
        plain_csv = self.ds_dir / "ledger.csv"
        if not plain_csv.exists() and self.ledger_path.exists() and self.ledger_path.suffix == ".gz":
            with gzip.open(self.ledger_path, "rb") as src, plain_csv.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        return {"dataset": self.dataset, "downloaded": downloaded, "ready": self.is_ready()}

    def is_ready(self) -> bool:
        self.ledger_path = self._resolve_ledger_path()
        return self.ledger_path.exists() and (self.records_dir / "index.csv").exists()

    def connect(self) -> duckdb.DuckDBPyConnection:
        with self.lock:
            if self._con is not None:
                return self._con
            if not self.is_ready():
                raise FileNotFoundError(f"Dataset '{self.dataset}' files not found in {self.ds_dir}")

            need_build = not self.db_path.exists()
            con = duckdb.connect(str(self.db_path))
            if not need_build:
                tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
                if "ledger" not in tables or "staff" not in tables or "entries" not in tables:
                    need_build = True
            if need_build:
                self._build_db(con)
                self._detail_cache.clear()
            self._con = con
            return con

    def cursor(self) -> duckdb.DuckDBPyConnection:
        """Return an independent thread-safe DuckDB cursor for concurrent read queries."""
        with self.lock:
            return self.connect().cursor()

    def fetchall(self, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
        with self.lock:
            con = self.connect()
            return con.execute(sql, params or []).fetchall()

    def fetchone(self, sql: str, params: list[Any] | None = None) -> tuple[Any, ...] | None:
        with self.lock:
            con = self.connect()
            return con.execute(sql, params or []).fetchone()

    def rebuild(self) -> None:
        with self.lock:
            self._detail_cache.clear()
            if self._con is not None:
                self._con.close()
                self._con = None
            if self.db_path.exists():
                self.db_path.unlink()
            self.connect()

    def _load_prefixed_csv_file(self, rel_path: str) -> list[dict[str, str]]:
        p = self.records_dir / rel_path
        if not p.exists():
            return []
        _, _, rows = parse_prefixed_csv(p.read_text(encoding="utf-8", errors="replace"))
        return rows

    def _build_db(self, con: duckdb.DuckDBPyConnection) -> None:
        # 1. Load general ledger (vectorized DuckDB CSV reader: ~1M rows in <2s!)
        con.execute("DROP TABLE IF EXISTS ledger")
        con.execute(
            f"""
            CREATE TABLE ledger AS
            SELECT
                "Entry number" AS entry_id,
                TRY_CAST("Line" AS INTEGER) AS line_no,
                "Line ID" AS line_id,
                "Parent line ID" AS parent_line_id,
                COALESCE(
                    TRY_STRPTIME("Posting date", '%m/%d/%Y')::DATE,
                    TRY_CAST("Posting date" AS DATE)
                ) AS posting_date,
                "Source" AS source,
                "Document number" AS doc_num,
                "Memo" AS memo,
                "Account" AS account,
                TRIM(REGEXP_REPLACE("Account", '^Source account\\s+', '')) AS account_clean,
                COALESCE(TRY_CAST("Debit" AS DOUBLE), 0.0) AS debit,
                COALESCE(TRY_CAST("Credit" AS DOUBLE), 0.0) AS credit,
                "Preparer" AS preparer,
                COALESCE("Approver", '') AS approver,
                "Status" AS status,
                "Company" AS company,
                "Company code" AS company_code,
                COALESCE("Preparer ID", '') AS preparer_id,
                COALESCE("Approver ID", '') AS approver_id
            FROM read_csv_auto('{self.ledger_path.as_posix()}', all_varchar=true, header=true)
            """
        )

        # Materialized entry-level summary for instant pagination & aggregations on 1M+ rows
        con.execute("DROP TABLE IF EXISTS entries")
        con.execute(
            """
            CREATE TABLE entries AS
            SELECT
                entry_id,
                MIN(posting_date) AS posting_date,
                ANY_VALUE(source) AS source,
                ANY_VALUE(doc_num) AS doc_num,
                ANY_VALUE(memo) AS memo,
                ANY_VALUE(preparer) AS preparer,
                ANY_VALUE(preparer_id) AS preparer_id,
                ANY_VALUE(approver) AS approver,
                ANY_VALUE(approver_id) AS approver_id,
                SUM(debit) AS total_debit,
                SUM(credit) AS total_credit,
                COUNT(*) AS line_count,
                STRING_AGG(account_clean, ' | ' ORDER BY line_no) AS accounts_summary
            FROM ledger
            GROUP BY entry_id
            """
        )

        # 2. Load company reference tables from records/
        self._load_table(
            con,
            "staff",
            self._load_prefixed_csv_file("company/staff-directory.csv"),
            ["person_id", "employee_no", "name", "title", "department", "site", "manager_id"],
            lambda r: (
                r.get("Person ID", ""),
                r.get("Employee no", ""),
                r.get("Name", ""),
                r.get("Title", ""),
                r.get("Department", ""),
                r.get("Site", ""),
                r.get("Manager", ""),
            ),
        )
        self._load_table(
            con,
            "suppliers",
            self._load_prefixed_csv_file("company/supplier-list.csv"),
            ["supplier_id", "name", "category", "city"],
            lambda r: (r.get("Supplier ID", ""), r.get("Name", ""), r.get("Category", ""), r.get("City", "")),
        )
        self._load_table(
            con,
            "customers",
            self._load_prefixed_csv_file("company/customer-list.csv"),
            ["customer_id", "name", "city"],
            lambda r: (r.get("Customer ID", ""), r.get("Name", ""), r.get("City", "")),
        )
        self._load_table(
            con,
            "disclosures",
            self._load_prefixed_csv_file("disclosures/all.csv"),
            ["filed_on", "employee_raw", "person_id", "supplier_name", "supplier_id", "nature"],
            lambda r: (
                r.get("Filed on", ""),
                r.get("Employee", ""),
                m.group(0) if (m := re.search(r"p-\d+", r.get("Employee", ""))) else "",
                r.get("Supplier", ""),
                r.get("Supplier ID", ""),
                r.get("Nature", ""),
            ),
        )
        self._load_table(
            con,
            "delegations",
            self._load_prefixed_csv_file("delegations/all.csv"),
            ["from_raw", "from_id", "to_raw", "to_id", "valid_from", "valid_to", "scope"],
            lambda r: (
                r.get("From", ""),
                m1.group(0) if (m1 := re.search(r"p-\d+", r.get("From", ""))) else "",
                r.get("To", ""),
                m2.group(0) if (m2 := re.search(r"p-\d+", r.get("To", ""))) else "",
                r.get("Valid from", ""),
                r.get("Valid to", ""),
                r.get("Scope", ""),
            ),
        )
        self._load_table(
            con,
            "authority_matrix",
            self._load_prefixed_csv_file("authority_matrix/all.csv")
            or self._load_prefixed_csv_file("company/authority-matrix.csv"),
            ["role", "title", "approval_limit_raw", "approval_limit", "scope"],
            lambda r: (
                r.get("Role", ""),
                r.get("Title", ""),
                r.get("Approval limit", ""),
                1e15
                if "unlimited" in r.get("Approval limit", "").lower()
                else _parse_amount(r.get("Approval limit", "")),
                r.get("Scope", ""),
            ),
        )
        self._load_table(
            con,
            "access_rights",
            self._load_prefixed_csv_file("access_rights/all.csv")
            or self._load_prefixed_csv_file("company/access-rights.csv"),
            ["role", "title", "right_name"],
            lambda r: (r.get("Role", ""), r.get("Title", ""), r.get("Right", "")),
        )

    def _load_table(
        self,
        con: duckdb.DuckDBPyConnection,
        table_name: str,
        rows: list[dict[str, str]],
        cols: list[str],
        mapper: Any,
    ) -> None:
        con.execute(f"DROP TABLE IF EXISTS {table_name}")
        col_defs = ", ".join(
            f"{c} DOUBLE" if c == "approval_limit" else f"{c} VARCHAR"
            for c in cols
        )
        con.execute(f"CREATE TABLE {table_name} ({col_defs})")
        if rows:
            placeholders = ", ".join("?" for _ in cols)
            con.executemany(
                f"INSERT INTO {table_name} VALUES ({placeholders})",
                [mapper(r) for r in rows],
            )

    def list_record_files(self) -> list[dict[str, str]]:
        idx = self.records_dir / "index.csv"
        if not idx.exists():
            return []
        with idx.open("r", encoding="utf-8", errors="replace") as f:
            return list(csv.DictReader(f))

    def read_record_file(self, rel_path: str) -> dict[str, Any]:
        full = (self.records_dir / rel_path).resolve()
        if not str(full).startswith(str(self.records_dir.resolve())) or not full.exists():
            raise FileNotFoundError(f"Record file not found: {rel_path}")
        parsed = extract_document_content(full)
        return {"path": rel_path, "size": full.stat().st_size, **parsed}

    def get_company_overview(self) -> dict[str, Any]:
        with self.lock:
            con = self.connect()
            stats = con.execute(
                """
                SELECT
                    ANY_VALUE(company) AS company_name,
                    ANY_VALUE(company_code) AS company_code,
                    COUNT(*) AS total_lines,
                    COUNT(DISTINCT entry_id) AS total_entries,
                    MIN(posting_date)::VARCHAR AS min_date,
                    MAX(posting_date)::VARCHAR AS max_date,
                    SUM(debit) AS total_volume
                FROM ledger
                """
            ).fetchone()
            staff_cnt = con.execute("SELECT COUNT(*) FROM staff").fetchone()[0]
            supp_cnt = con.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0]
            cust_cnt = con.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            disc_cnt = con.execute("SELECT COUNT(*) FROM disclosures").fetchone()[0]
            sources = con.execute(
                "SELECT source, COUNT(*) AS lines, COUNT(DISTINCT entry_id) AS entries, ROUND(SUM(debit), 2) AS total_debit FROM ledger GROUP BY source ORDER BY lines DESC"
            ).fetchall()
            monthly = con.execute(
                """
                SELECT
                    STRFTIME(posting_date, '%Y-%m') AS ym,
                    ROUND(SUM(CASE WHEN source = 'Sales' AND account_clean LIKE '%REVENUE%' THEN credit - debit ELSE 0 END), 2) AS revenue,
                    ROUND(SUM(CASE WHEN source = 'Accounts Payable' THEN debit ELSE 0 END), 2) AS ap_spend,
                    ROUND(SUM(CASE WHEN source = 'Payroll' AND account_clean LIKE 'WAGES%' THEN debit ELSE 0 END), 2) AS payroll,
                    ROUND(SUM(CASE WHEN source = 'Expense Claims' THEN debit ELSE 0 END), 2) AS expenses
                FROM ledger
                WHERE posting_date IS NOT NULL
                GROUP BY ym
                ORDER BY ym
                """
            ).fetchall()

        return {
            "dataset": self.dataset,
            "company_name": stats[0],
            "company_code": stats[1],
            "total_lines": stats[2],
            "total_entries": stats[3],
            "min_date": stats[4],
            "max_date": stats[5],
            "total_volume": round(stats[6] or 0.0, 2),
            "staff_count": staff_cnt,
            "supplier_count": supp_cnt,
            "customer_count": cust_cnt,
            "disclosure_count": disc_cnt,
            "sources": [
                {"source": s[0], "lines": s[1], "entries": s[2], "total_debit": s[3]}
                for s in sources
            ],
            "monthly_trends": [
                {"month": m[0], "revenue": m[1], "ap_spend": m[2], "payroll": m[3], "expenses": m[4]}
                for m in monthly
            ],
        }

    def search_ledger(
        self,
        *,
        q: str = "",
        source: str = "",
        account: str = "",
        preparer: str = "",
        approver: str = "",
        date_from: str = "",
        date_to: str = "",
        min_amount: float | None = None,
        max_amount: float | None = None,
        sort: str = "date_desc",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        clauses = ["1=1"]
        params: list[Any] = []
        if q:
            clauses.append(
                "(entry_id ILIKE ? OR doc_num ILIKE ? OR memo ILIKE ? OR accounts_summary ILIKE ? OR preparer ILIKE ? OR approver ILIKE ?)"
            )
            like = f"%{q}%"
            params.extend([like, like, like, like, like, like])
        if source:
            clauses.append("source = ?")
            params.append(source)
        if account:
            clauses.append("accounts_summary ILIKE ?")
            params.append(f"%{account}%")
        if preparer:
            clauses.append("(preparer ILIKE ? OR preparer_id = ?)")
            params.extend([f"%{preparer}%", preparer])
        if approver:
            clauses.append("(approver ILIKE ? OR approver_id = ?)")
            params.extend([f"%{approver}%", approver])
        if date_from:
            clauses.append("posting_date >= TRY_CAST(? AS DATE)")
            params.append(date_from)
        if date_to:
            clauses.append("posting_date <= TRY_CAST(? AS DATE)")
            params.append(date_to)
        if min_amount is not None:
            clauses.append("total_debit >= ?")
            params.append(min_amount)
        if max_amount is not None:
            clauses.append("total_debit <= ?")
            params.append(max_amount)

        where = " AND ".join(clauses)
        order_map = {
            "date_desc": "posting_date DESC, entry_id DESC",
            "date_asc": "posting_date ASC, entry_id ASC",
            "amount_desc": "total_debit DESC, posting_date DESC",
            "amount_asc": "total_debit ASC, posting_date DESC",
        }
        order_by = order_map.get(sort, "posting_date DESC, entry_id DESC")
        limit = max(1, min(limit, 200))
        offset = max(0, offset)

        with self.lock:
            con = self.connect()
            total = con.execute(f"SELECT COUNT(*) FROM entries WHERE {where}", params).fetchone()[0]
            rows = con.execute(
                f"""
                SELECT
                    entry_id, posting_date::VARCHAR, source, doc_num, memo,
                    preparer, preparer_id, approver, approver_id,
                    ROUND(total_debit, 2), ROUND(total_credit, 2), line_count, accounts_summary
                FROM entries
                WHERE {where}
                ORDER BY {order_by}
                LIMIT ? OFFSET ?
                """,
                params + [limit, offset],
            ).fetchall()

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "entry_id": r[0],
                    "posting_date": r[1],
                    "source": r[2],
                    "doc_num": r[3],
                    "memo": r[4],
                    "preparer": r[5],
                    "preparer_id": r[6],
                    "approver": r[7],
                    "approver_id": r[8],
                    "total_debit": r[9],
                    "total_credit": r[10],
                    "line_count": r[11],
                    "accounts_summary": r[12],
                }
                for r in rows
            ],
        }

    def get_entry_detail(self, entry_id: str) -> dict[str, Any] | None:
        """Entry detail (lines, DOA check, disclosures, ...), memoized per entry; callers get a deep copy."""
        with self.lock:
            cached = self._detail_cache.get(entry_id)
            if cached is None:
                cached = self._compute_entry_detail(entry_id)
                if cached is None:
                    return None  # not memoized: an entry inserted later must still be found
                self._detail_cache[entry_id] = cached
            return copy.deepcopy(cached)

    def _compute_entry_detail(self, entry_id: str) -> dict[str, Any] | None:
        with self.lock:
            con = self.connect()
            entry = con.execute(
                """
                SELECT
                    entry_id, posting_date::VARCHAR, source, doc_num, memo,
                    preparer, preparer_id, approver, approver_id,
                    ROUND(total_debit, 2), ROUND(total_credit, 2), line_count, accounts_summary
                FROM entries WHERE entry_id = ?
                """,
                [entry_id],
            ).fetchone()
            if not entry:
                return None

            lines = con.execute(
                """
                SELECT line_no, line_id, parent_line_id, account, account_clean, ROUND(debit, 2), ROUND(credit, 2), status
                FROM ledger WHERE entry_id = ? ORDER BY line_no
                """,
                [entry_id],
            ).fetchall()

            # Check DOA & active delegation for approver
            doa_check: dict[str, Any] = {
                "self_approved": bool(entry[6] and entry[6] == entry[8]),
                "approver_limit": None,
                "active_delegations": [],
                "over_limit": False,
            }
            if entry[8]:
                lim_row = con.execute(
                    """
                    SELECT s.title, COALESCE(MAX(am.approval_limit), 0.0)
                    FROM staff s
                    LEFT JOIN authority_matrix am ON LOWER(s.title) = LOWER(am.title)
                    WHERE s.person_id = ?
                    GROUP BY s.title
                    """,
                    [entry[8]],
                ).fetchone()
                if lim_row:
                    doa_check["approver_title"] = lim_row[0]
                    doa_check["approver_limit"] = lim_row[1]
                    doa_check["over_limit"] = entry[9] > (lim_row[1] or 0) + 0.01
                delegs = con.execute(
                    """
                    SELECT from_raw, to_raw, valid_from, valid_to, scope
                    FROM delegations
                    WHERE to_id = ?
                      AND TRY_CAST(? AS DATE) BETWEEN TRY_CAST(valid_from AS DATE) AND TRY_CAST(valid_to AS DATE)
                    """,
                    [entry[8], entry[1]],
                ).fetchall()
                doa_check["active_delegations"] = [
                    {"from": d[0], "to": d[1], "valid_from": d[2], "valid_to": d[3], "scope": d[4]}
                    for d in delegs
                ]

            # Find related entries (same doc_num or referencing doc_num in memo, or same counterparty)
            related: list[dict[str, Any]] = []
            doc_num = entry[3] or ""
            memo = entry[4] or ""
            if doc_num and len(doc_num) >= 4:
                rel_rows = con.execute(
                    """
                    SELECT entry_id, posting_date::VARCHAR, source, doc_num, memo, ROUND(total_debit, 2), preparer, approver
                    FROM entries
                    WHERE entry_id != ?
                      AND (doc_num = ? OR memo LIKE ?)
                    ORDER BY posting_date ASC
                    LIMIT 15
                    """,
                    [entry_id, doc_num, f"%{doc_num}%"],
                ).fetchall()
                related = [
                    {
                        "entry_id": r[0],
                        "posting_date": r[1],
                        "source": r[2],
                        "doc_num": r[3],
                        "memo": r[4],
                        "total_debit": r[5],
                        "preparer": r[6],
                        "approver": r[7],
                    }
                    for r in rel_rows
                ]

            # Check supplier disclosure if memo mentions an AP supplier
            disclosures = []
            m_supp = re.match(r"^(?:AP pymt -\s*)?(.*?)\s+inv\s+", memo)
            if m_supp:
                supp = m_supp.group(1).strip()
                drows = con.execute(
                    "SELECT filed_on, employee_raw, person_id, supplier_name, nature FROM disclosures WHERE LOWER(supplier_name) = LOWER(?)",
                    [supp],
                ).fetchall()
                disclosures = [
                    {"filed_on": d[0], "employee": d[1], "person_id": d[2], "supplier": d[3], "nature": d[4]}
                    for d in drows
                ]

        return {
            "entry": {
                "entry_id": entry[0],
                "posting_date": entry[1],
                "source": entry[2],
                "doc_num": entry[3],
                "memo": entry[4],
                "preparer": entry[5],
                "preparer_id": entry[6],
                "approver": entry[7],
                "approver_id": entry[8],
                "total_debit": entry[9],
                "total_credit": entry[10],
                "line_count": entry[11],
                "accounts_summary": entry[12],
            },
            "lines": [
                {
                    "line_no": l[0],
                    "line_id": l[1],
                    "parent_line_id": l[2],
                    "account": l[3],
                    "account_clean": l[4],
                    "debit": l[5],
                    "credit": l[6],
                    "status": l[7],
                }
                for l in lines
            ],
            "doa_check": doa_check,
            "related_entries": related,
            "disclosures": disclosures,
        }

    def get_staff_directory(self) -> list[dict[str, Any]]:
        with self.lock:
            con = self.connect()
            rows = con.execute(
                """
                WITH prep AS (
                    SELECT preparer_id AS pid, COUNT(*) AS prep_cnt, ROUND(SUM(total_debit), 2) AS prep_vol
                    FROM entries WHERE preparer_id != '' GROUP BY 1
                ),
                appr AS (
                    SELECT approver_id AS pid, COUNT(*) AS appr_cnt, ROUND(SUM(total_debit), 2) AS appr_vol
                    FROM entries WHERE approver_id != '' GROUP BY 1
                ),
                lim AS (
                    SELECT LOWER(title) AS t_low, MAX(approval_limit) AS max_lim, ANY_VALUE(approval_limit_raw) AS lim_raw
                    FROM authority_matrix GROUP BY 1
                ),
                rights AS (
                    SELECT LOWER(title) AS t_low, LIST(DISTINCT right_name) AS rlist
                    FROM access_rights GROUP BY 1
                )
                SELECT
                    s.person_id, s.employee_no, s.name, s.title, s.department, s.site, s.manager_id,
                    COALESCE(p.prep_cnt, 0), COALESCE(p.prep_vol, 0.0),
                    COALESCE(a.appr_cnt, 0), COALESCE(a.appr_vol, 0.0),
                    COALESCE(l.lim_raw, '0'), COALESCE(r.rlist, [])
                FROM staff s
                LEFT JOIN prep p ON s.person_id = p.pid
                LEFT JOIN appr a ON s.person_id = a.pid
                LEFT JOIN lim l ON LOWER(s.title) = l.t_low
                LEFT JOIN rights r ON LOWER(s.title) = r.t_low
                ORDER BY s.name ASC
                """
            ).fetchall()
            disc_rows = con.execute("SELECT person_id, supplier_name, nature, filed_on FROM disclosures").fetchall()
            disc_map: dict[str, list[dict[str, str]]] = {}
            for d in disc_rows:
                if d[0]:
                    disc_map.setdefault(d[0], []).append({"supplier": d[1], "nature": d[2], "filed_on": d[3]})

        return [
            {
                "person_id": r[0],
                "employee_no": r[1],
                "name": r[2],
                "title": r[3],
                "department": r[4],
                "site": r[5],
                "manager_id": r[6],
                "prepared_count": r[7],
                "prepared_volume": r[8],
                "approved_count": r[9],
                "approved_volume": r[10],
                "approval_limit": r[11],
                "access_rights": r[12] or [],
                "disclosures": disc_map.get(r[0], []),
            }
            for r in rows
        ]

    def policy_cliffs(self) -> dict[str, Any]:
        """Policy cliffs as parsed by ForensicEngine (POL-EXP, authority_matrix, ledger inference) plus their source."""
        from backend.forensic_engine import ForensicEngine  # local import: forensic_engine imports this module

        eng = ForensicEngine(self)
        pt = eng._policy_thresholds
        tiers = sorted(float(x) for x in (pt.get("authority_tiers") or []))  # type: ignore[union-attr]
        return {
            "expense_second_approval": float(pt["expense_second_approval"]),
            "smallest_authority_tier": tiers[0] if tiers else 0.0,
            "goods_auto_match_limit": float(pt["goods_auto_match_limit"]),
            "threshold_source": dict(eng.threshold_source),
        }

    def get_ledger_statistics(self) -> dict[str, Any]:
        """Compute comprehensive forensic and descriptive statistics over the initial CSV ledger (0 PBC cost)."""
        with self.lock:
            con = self.connect()

            core = con.execute(
                """
                SELECT
                    COUNT(*) AS total_lines,
                    COUNT(DISTINCT entry_id) AS total_entries,
                    COUNT(DISTINCT account_clean) AS distinct_accounts,
                    COUNT(DISTINCT source) AS distinct_sources,
                    COUNT(DISTINCT NULLIF(doc_num, '')) AS distinct_doc_nums,
                    COUNT(DISTINCT posting_date) AS active_posting_days,
                    MIN(posting_date)::VARCHAR AS min_date,
                    MAX(posting_date)::VARCHAR AS max_date,
                    ROUND(SUM(debit), 2) AS total_debits,
                    ROUND(SUM(credit), 2) AS total_credits,
                    COUNT(DISTINCT CASE WHEN preparer != '' AND UPPER(preparer) != 'SYSTEM' THEN preparer END) AS distinct_human_preparers,
                    COUNT(DISTINCT CASE WHEN approver != '' AND UPPER(approver) != 'SYSTEM' THEN approver END) AS distinct_human_approvers,
                    COUNT(DISTINCT CASE WHEN preparer != '' THEN preparer END) AS distinct_all_preparers
                FROM ledger
                """
            ).fetchone()

            unique_people_in_csv = con.execute(
                """
                SELECT COUNT(DISTINCT person_name) FROM (
                    SELECT preparer AS person_name FROM entries WHERE preparer != '' AND UPPER(preparer) != 'SYSTEM'
                    UNION
                    SELECT approver AS person_name FROM entries WHERE approver != '' AND UPPER(approver) != 'SYSTEM'
                )
                """
            ).fetchone()[0]

            # Near-cliff bands (10% below each limit) use the parsed policy values, never fixed dollar amounts
            cliffs = self.policy_cliffs()
            bands = [
                ("expense_second_approval", cliffs["expense_second_approval"]),
                ("smallest_authority_tier", cliffs["smallest_authority_tier"]),
                ("goods_auto_match_limit", cliffs["goods_auto_match_limit"]),
            ]
            band_sql = ",\n".join(
                f"SUM(CASE WHEN total_debit >= {round(lim * 0.9, 2)} AND total_debit < {lim} THEN 1 ELSE 0 END) AS near_{key}"
                for key, lim in bands
            )
            entry_stats = con.execute(
                f"""
                SELECT
                    ROUND(AVG(line_count), 2) AS avg_lines_per_entry,
                    MAX(line_count) AS max_lines_in_entry,
                    ROUND(AVG(total_debit), 2) AS avg_entry_amount,
                    ROUND(MEDIAN(total_debit), 2) AS median_entry_amount,
                    ROUND(QUANTILE_CONT(total_debit, 0.95), 2) AS p95_entry_amount,
                    ROUND(MIN(CASE WHEN total_debit > 0 THEN total_debit END), 2) AS min_entry_amount,
                    ROUND(MAX(total_debit), 2) AS max_entry_amount,
                    SUM(CASE WHEN UPPER(preparer) = 'SYSTEM' THEN 1 ELSE 0 END) AS system_entries,
                    SUM(CASE WHEN UPPER(preparer) != 'SYSTEM' AND preparer != '' THEN 1 ELSE 0 END) AS manual_entries,
                    SUM(CASE WHEN approver = '' THEN 1 ELSE 0 END) AS auto_matched_entries,
                    SUM(CASE WHEN approver != '' THEN 1 ELSE 0 END) AS manually_approved_entries,
                    SUM(CASE WHEN preparer_id != '' AND preparer_id = approver_id THEN 1 ELSE 0 END) AS self_approved_entries,
                    SUM(CASE WHEN EXTRACT(ISODOW FROM posting_date) IN (6, 7) THEN 1 ELSE 0 END) AS weekend_entries,
                    SUM(CASE WHEN total_debit >= 100 AND ABS(total_debit - ROUND(total_debit)) < 0.001 THEN 1 ELSE 0 END) AS round_dollar_entries,
                    {band_sql}
                FROM entries
                """
            ).fetchone()

            largest_entry = con.execute(
                """
                SELECT entry_id, posting_date::VARCHAR, source, memo, ROUND(total_debit, 2)
                FROM entries
                WHERE memo NOT ILIKE 'Opening balances%'
                ORDER BY total_debit DESC
                LIMIT 1
                """
            ).fetchone()

            busiest_day = con.execute(
                """
                SELECT posting_date::VARCHAR, COUNT(*) AS cnt, ROUND(SUM(total_debit), 2)
                FROM entries
                GROUP BY posting_date
                ORDER BY cnt DESC
                LIMIT 1
                """
            ).fetchone()

            sources = con.execute(
                """
                SELECT
                    source,
                    COUNT(*) AS line_count,
                    COUNT(DISTINCT entry_id) AS entry_count,
                    ROUND(SUM(debit), 2) AS total_debit,
                    COUNT(DISTINCT CASE WHEN UPPER(preparer) != 'SYSTEM' AND preparer != '' THEN preparer END) AS human_preparers
                FROM ledger
                GROUP BY source
                ORDER BY line_count DESC
                """
            ).fetchall()

            top_preparers = con.execute(
                """
                SELECT preparer, preparer_id, COUNT(*) AS entry_count, ROUND(SUM(total_debit), 2) AS total_amount
                FROM entries
                WHERE preparer != '' AND UPPER(preparer) != 'SYSTEM'
                GROUP BY preparer, preparer_id
                ORDER BY entry_count DESC
                LIMIT 8
                """
            ).fetchall()

            top_approvers = con.execute(
                """
                SELECT approver, approver_id, COUNT(*) AS entry_count, ROUND(SUM(total_debit), 2) AS total_amount
                FROM entries
                WHERE approver != '' AND UPPER(approver) != 'SYSTEM'
                GROUP BY approver, approver_id
                ORDER BY entry_count DESC
                LIMIT 8
                """
            ).fetchall()

            day_of_week = con.execute(
                """
                SELECT
                    EXTRACT(ISODOW FROM posting_date)::INTEGER AS dow_num,
                    DAYNAME(posting_date) AS day_name,
                    COUNT(*) AS entry_count,
                    ROUND(SUM(total_debit), 2) AS total_amount
                FROM entries
                WHERE posting_date IS NOT NULL
                GROUP BY 1, 2
                ORDER BY 1
                """
            ).fetchall()

            monthly = con.execute(
                """
                SELECT
                    STRFTIME(posting_date, '%Y-%m') AS month,
                    COUNT(*) AS entry_count,
                    ROUND(SUM(total_debit), 2) AS total_amount
                FROM entries
                WHERE posting_date IS NOT NULL
                GROUP BY 1
                ORDER BY 1
                """
            ).fetchall()

            # Benford's Law leading-digit distribution over positive entry amounts
            benford_rows = con.execute(
                """
                WITH digits AS (
                    SELECT CAST(SUBSTR(REGEXP_REPLACE(PRINTF('%.2f', total_debit), '^[0.]+', ''), 1, 1) AS INTEGER) AS first_digit
                    FROM entries
                    WHERE total_debit >= 1.0 AND memo NOT ILIKE 'Opening balances%'
                )
                SELECT first_digit, COUNT(*) AS cnt
                FROM digits
                WHERE first_digit BETWEEN 1 AND 9
                GROUP BY first_digit
                ORDER BY first_digit
                """
            ).fetchall()
            benford_total = sum(r[1] for r in benford_rows) or 1
            benford_expected = {1: 30.1, 2: 17.6, 3: 12.5, 4: 9.7, 5: 7.9, 6: 6.7, 7: 5.8, 8: 5.1, 9: 4.6}
            benford_map = {r[0]: r[1] for r in benford_rows}
            benford = [
                {
                    "digit": d,
                    "count": benford_map.get(d, 0),
                    "observed_percent": round((benford_map.get(d, 0) / benford_total) * 100, 1),
                    "expected_percent": benford_expected[d],
                }
                for d in range(1, 10)
            ]

            ref_counts = {
                "staff_directory": con.execute("SELECT COUNT(*) FROM staff").fetchone()[0],
                "suppliers": con.execute("SELECT COUNT(*) FROM suppliers").fetchone()[0],
                "customers": con.execute("SELECT COUNT(*) FROM customers").fetchone()[0],
                "disclosures": con.execute("SELECT COUNT(*) FROM disclosures").fetchone()[0],
                "delegations": con.execute("SELECT COUNT(*) FROM delegations").fetchone()[0],
                "access_rights": con.execute("SELECT COUNT(DISTINCT right_name) FROM access_rights").fetchone()[0],
                "record_files": len(self.list_record_files()),
            }

            statuses = [
                {"status": r[0] or "Blank", "line_count": r[1]}
                for r in con.execute("SELECT status, COUNT(*) FROM ledger GROUP BY status ORDER BY 2 DESC").fetchall()
            ]

        total_debits = float(core[8] or 0)
        total_credits = float(core[9] or 0)
        balance_diff = round(abs(total_debits - total_credits), 2)

        return {
            "dataset": self.dataset,
            "file_size_bytes": self.ledger_path.stat().st_size if self.ledger_path.exists() else 0,
            "core": {
                "total_lines": core[0],
                "total_entries": core[1],
                "distinct_accounts": core[2],
                "distinct_sources": core[3],
                "distinct_document_numbers": core[4],
                "active_posting_days": core[5],
                "min_date": core[6],
                "max_date": core[7],
                "total_debits": total_debits,
                "total_credits": total_credits,
                "balance_difference": balance_diff,
                "is_balanced": balance_diff < 0.05,
            },
            "people": {
                "distinct_unique_people_in_csv": unique_people_in_csv,
                "distinct_human_preparers": core[10],
                "distinct_human_approvers": core[11],
                "distinct_all_preparers_including_system": core[12],
                "staff_directory_total": ref_counts["staff_directory"],
                "system_entries": int(entry_stats[7] or 0),
                "manual_entries": int(entry_stats[8] or 0),
                "auto_matched_entries": int(entry_stats[9] or 0),
                "manually_approved_entries": int(entry_stats[10] or 0),
                "self_approved_entries": int(entry_stats[11] or 0),
                "top_preparers": [
                    {"name": r[0], "person_id": r[1], "entry_count": r[2], "total_amount": r[3]}
                    for r in top_preparers
                ],
                "top_approvers": [
                    {"name": r[0], "person_id": r[1], "entry_count": r[2], "total_amount": r[3]}
                    for r in top_approvers
                ],
            },
            "amounts_and_signals": {
                "average_lines_per_entry": float(entry_stats[0] or 0),
                "maximum_lines_in_entry": int(entry_stats[1] or 0),
                "average_entry_amount": float(entry_stats[2] or 0),
                "median_entry_amount": float(entry_stats[3] or 0),
                "percentile_95_amount": float(entry_stats[4] or 0),
                "minimum_entry_amount": float(entry_stats[5] or 0),
                "maximum_entry_amount": float(entry_stats[6] or 0),
                "weekend_entries": int(entry_stats[12] or 0),
                "round_dollar_entries": int(entry_stats[13] or 0),
                # Legacy keys kept for the UI; they now count the band under the PARSED limit (see near_threshold_bands)
                "entries_just_under_500": int(entry_stats[14] or 0),
                "entries_just_under_5000": int(entry_stats[15] or 0),
                "entries_just_under_25000": int(entry_stats[16] or 0),
                "near_threshold_bands": [
                    {
                        "key": key,
                        "threshold": lim,
                        "band_low": round(lim * 0.9, 2),
                        "entries": int(entry_stats[14 + i] or 0),
                        "source": cliffs["threshold_source"].get(
                            "authority_tiers" if key == "smallest_authority_tier" else key, "default"
                        ),
                    }
                    for i, (key, lim) in enumerate(bands)
                ],
                "largest_operating_entry": {
                    "entry_id": largest_entry[0],
                    "posting_date": largest_entry[1],
                    "source": largest_entry[2],
                    "memo": largest_entry[3],
                    "amount": largest_entry[4],
                }
                if largest_entry
                else None,
                "busiest_posting_day": {
                    "date": busiest_day[0],
                    "entry_count": busiest_day[1],
                    "total_amount": busiest_day[2],
                }
                if busiest_day
                else None,
            },
            "sources": [
                {
                    "source": s[0],
                    "line_count": s[1],
                    "entry_count": s[2],
                    "total_debit": s[3],
                    "human_preparers": s[4],
                }
                for s in sources
            ],
            "day_of_week": [
                {"day": d[1], "entry_count": d[2], "total_amount": d[3]} for d in day_of_week
            ],
            "monthly": [
                {"month": m[0], "entry_count": m[1], "total_amount": m[2]} for m in monthly
            ],
            "benford": benford,
            "reference_records": ref_counts,
            "statuses": statuses,
        }
