"""Universal variable-banner CSV parser for Audit Clue records.zip and PBC CSVs.

Handles all verified quirks:
- 0 banner lines for index.csv and ledger.csv.gz; variable N (3-11) Key,Value lines + blank line for all others.
- Duplicate banner keys (e.g. `Period` appears twice in trial_balance/*.csv).
- `Further pages,yes` pagination truncation warnings.
- Ragged footer rows without a blank separator (trial_balance/*.csv 2-col totals).
- `None recorded,-,-,-,-` empty-table sentinel rows (probative non-disclosure / empty stores log!).
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ParsedCsv:
    path: str
    banner_pairs: list[tuple[str, str]] = field(default_factory=list)
    banner_map: dict[str, list[str]] = field(default_factory=dict)
    headers: list[str] = field(default_factory=list)
    rows: list[dict[str, str]] = field(default_factory=list)
    footers: list[tuple[str, str]] = field(default_factory=list)
    is_empty_sentinel: bool = False
    sentinel_raw: list[str] | None = None
    has_further_pages: bool = False

    def banner_first(self, key: str, default: str | None = None) -> str | None:
        key_l = key.lower()
        for k, vals in self.banner_map.items():
            if k.lower() == key_l and vals:
                return vals[0]
        return default


def _is_sentinel_row(row: list[str]) -> bool:
    if not row:
        return False
    first = row[0].strip().lower()
    if first != "none recorded":
        return False
    return all(c.strip() in ("", "-") for c in row[1:])


def parse_csv_text(text: str, *, path: str = "<memory>", expect_banner: bool | None = None) -> ParsedCsv:
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    raw_rows = list(csv.reader(io.StringIO("\n".join(lines))))

    # Determine whether this CSV starts with a Key,Value banner terminated by a blank line.
    blank_idx: int | None = None
    if expect_banner is not False:
        for i, r in enumerate(raw_rows[:25]):
            if not r or all(cell.strip() == "" for cell in r):
                # Verify all rows prior to blank line look like 2-column Key,Value metadata
                if i > 0 and all(len(prev) == 2 for prev in raw_rows[:i]):
                    blank_idx = i
                break

    banner_pairs: list[tuple[str, str]] = []
    banner_map: dict[str, list[str]] = {}
    if blank_idx is not None:
        for k, v in raw_rows[:blank_idx]:
            ks, vs = k.strip(), v.strip()
            banner_pairs.append((ks, vs))
            banner_map.setdefault(ks, []).append(vs)
        body_start = blank_idx + 1
    else:
        body_start = 0

    # Skip any extra blank lines before header
    while body_start < len(raw_rows) and (not raw_rows[body_start] or all(c.strip() == "" for c in raw_rows[body_start])):
        body_start += 1

    if body_start >= len(raw_rows):
        return ParsedCsv(path=path, banner_pairs=banner_pairs, banner_map=banner_map)

    headers = [h.strip() for h in raw_rows[body_start]]
    ncols = len(headers)

    rows: list[dict[str, str]] = []
    footers: list[tuple[str, str]] = []
    is_empty_sentinel = False
    sentinel_raw: list[str] | None = None

    data_rows = [r for r in raw_rows[body_start + 1 :] if r and not all(c.strip() == "" for c in r)]

    if len(data_rows) == 1 and _is_sentinel_row(data_rows[0]):
        is_empty_sentinel = True
        sentinel_raw = [c.strip() for c in data_rows[0]]
    else:
        for r in data_rows:
            if _is_sentinel_row(r):
                is_empty_sentinel = True
                sentinel_raw = [c.strip() for c in r]
                continue
            if len(r) == ncols:
                rows.append({headers[j]: r[j].strip() for j in range(ncols)})
            elif len(r) == 2:
                footers.append((r[0].strip(), r[1].strip()))
            else:
                # Pad or truncate unexpected ragged rows cleanly into footers if short
                if len(r) < ncols:
                    footers.append((r[0].strip(), ",".join(c.strip() for c in r[1:])))
                else:
                    rows.append({headers[j]: r[j].strip() for j in range(ncols)})

    has_further_pages = any(
        k.lower() == "further pages" and v.lower() == "yes" for k, v in banner_pairs
    )

    return ParsedCsv(
        path=path,
        banner_pairs=banner_pairs,
        banner_map=banner_map,
        headers=headers,
        rows=rows,
        footers=footers,
        is_empty_sentinel=is_empty_sentinel,
        sentinel_raw=sentinel_raw,
        has_further_pages=has_further_pages,
    )


def parse_csv_file(path: Path, *, expect_banner: bool | None = None) -> ParsedCsv:
    if expect_banner is None and path.name in ("index.csv", "ledger.csv"):
        expect_banner = False
    text = path.read_text(encoding="utf-8-sig")
    return parse_csv_text(text, path=str(path), expect_banner=expect_banner)
