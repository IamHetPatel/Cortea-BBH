"""Deterministic HTML parser exploiting Audit Clue's WeasyPrint DOM taxonomy."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from tickmark.parsers.dates import (
    ACCT_RE,
    CUSTOMER_ID_RE,
    ENTRY_NUM_RE,
    INV_RE,
    PERSON_ID_RE,
    PO_RE,
    REG_RE,
    SUPPLIER_ID_RE,
)


@dataclass
class ParsedHtml:
    path: str
    title: str
    body_classes: list[str]
    doc_group: str | None
    doc_variant: str | None
    doc_type: str | None
    issuer: str | None
    cells: dict[str, str] = field(default_factory=dict)
    kv_pairs: list[tuple[str, str]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    totals: dict[str, str] = field(default_factory=dict)
    parties: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    sections: dict[str, str] = field(default_factory=dict)
    signoffs: list[dict[str, str]] = field(default_factory=list)
    stamps: list[str] = field(default_factory=list)
    scribbles: list[str] = field(default_factory=list)
    has_empty_sentinel: bool = False
    has_further_pages: bool = False
    entities: dict[str, list[str]] = field(default_factory=dict)
    plain_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "title": self.title,
            "body_classes": self.body_classes,
            "doc_group": self.doc_group,
            "doc_variant": self.doc_variant,
            "doc_type": self.doc_type,
            "issuer": self.issuer,
            "cells": self.cells,
            "kv_pairs": self.kv_pairs,
            "tables": self.tables,
            "totals": self.totals,
            "parties": self.parties,
            "messages": self.messages,
            "sections": self.sections,
            "signoffs": self.signoffs,
            "stamps": self.stamps,
            "scribbles": self.scribbles,
            "has_empty_sentinel": self.has_empty_sentinel,
            "has_further_pages": self.has_further_pages,
            "entities": self.entities,
        }


def _clean_text(el: Any) -> str:
    return " ".join(el.get_text(" ", strip=True).split())


def parse_html_text(html: str, *, path: str = "<memory>") -> ParsedHtml:
    soup = BeautifulSoup(html, "lxml")
    title = _clean_text(soup.title) if soup.title else ""

    body = soup.body
    body_classes = list(body.get("class", [])) if body else []
    doc_group = next((c for c in body_classes if c.startswith("g-")), None)
    doc_variant = next((c for c in body_classes if c.startswith("v-")), None)
    doc_type = next((c for c in body_classes if c.startswith("t-")), None)
    issuer = next((c for c in body_classes if c.startswith("k-")), None)

    cells: dict[str, str] = {}
    for cell in soup.select(".cell, .metabar > div, .tb .ref"):
        lb = cell.select_one(".lb")
        vl = cell.select_one(".vl")
        if lb and vl:
            k, v = _clean_text(lb), _clean_text(vl)
            if k:
                cells[k] = v

    kv_pairs: list[tuple[str, str]] = []
    for tbl in soup.select("table.kv"):
        for tr in tbl.select("tr"):
            th = tr.find("th")
            td = tr.find("td")
            if th and td:
                kv_pairs.append((_clean_text(th).rstrip(":"), _clean_text(td)))

    has_empty_sentinel = False
    tables: list[dict[str, Any]] = []
    for tbl in soup.select("table.lines"):
        sec_parent = tbl.find_parent("section", class_="sec")
        sec_title = _clean_text(sec_parent.find("h3")) if sec_parent and sec_parent.find("h3") else None
        headers = [_clean_text(th) for th in tbl.select("thead th")]
        t_rows: list[dict[str, str]] = []
        tbl_empty = False
        for tr in tbl.select("tbody tr"):
            tds = [_clean_text(td) for td in tr.select("td")]
            if not tds:
                continue
            if tds[0].lower() == "none recorded" and all(c in ("", "-") for c in tds[1:]):
                tbl_empty = True
                has_empty_sentinel = True
                continue
            if headers and len(tds) == len(headers):
                t_rows.append(dict(zip(headers, tds)))
            else:
                t_rows.append({f"col_{i}": val for i, val in enumerate(tds)})
        tables.append(
            {
                "section": sec_title,
                "headers": headers,
                "rows": t_rows,
                "is_empty_sentinel": tbl_empty,
            }
        )

    totals: dict[str, str] = {}
    for tbl in soup.select("table.totals"):
        for tr in tbl.select("tr"):
            th, td = tr.find("th"), tr.find("td")
            if th and td:
                totals[_clean_text(th)] = _clean_text(td)

    parties: list[dict[str, Any]] = []
    for party in soup.select(".party"):
        role_lbl = _clean_text(party.select_one(".lb")) if party.select_one(".lb") else ""
        addr_el = party.select_one(".addr")
        lines = [_clean_text(d) for d in addr_el.find_all("div", recursive=False)] if addr_el else []
        a_name = _clean_text(party.select_one(".a-name")) if party.select_one(".a-name") else (lines[0] if lines else "")
        parties.append({"role": role_lbl, "name": a_name, "lines": lines})

    messages: list[dict[str, Any]] = []
    for msg in soup.select(".msg"):
        hdrs: dict[str, str] = {}
        for tr in msg.select("table.h tr"):
            th, td = tr.find("th"), tr.find("td")
            if th and td:
                hdrs[_clean_text(th).rstrip(":").lower()] = _clean_text(td)
        body_div = msg.select_one("div.b")
        msg_body = "\n".join(_clean_text(p) for p in body_div.find_all("p")) if body_div else ""
        messages.append(
            {
                "from": hdrs.get("from", ""),
                "sent": hdrs.get("sent", ""),
                "to": hdrs.get("to", ""),
                "subject": hdrs.get("subject", ""),
                "body": msg_body,
            }
        )

    sections: dict[str, str] = {}
    for sec in soup.select("section.sec"):
        h3 = sec.find("h3")
        if h3:
            key = _clean_text(h3)
            ps = [_clean_text(p) for p in sec.find_all("p")]
            if ps:
                sections[key] = "\n".join(ps)

    signoffs: list[dict[str, str]] = []
    for sig in soup.select(".signoff .sig"):
        signoffs.append(
            {
                "pen": _clean_text(sig.select_one(".pen")) if sig.select_one(".pen") else "",
                "name": _clean_text(sig.select_one(".sig-name")) if sig.select_one(".sig-name") else "",
                "role": _clean_text(sig.select_one(".sig-role")) if sig.select_one(".sig-role") else "",
            }
        )

    stamps = [_clean_text(s) for s in soup.select(".stamp")]
    scribbles = [_clean_text(s) for s in soup.select(".scribble")]

    has_further_pages = any(
        k.lower() == "further pages" and v.lower() == "yes" for k, v in kv_pairs
    ) or (cells.get("Further pages", "").lower() == "yes")

    # Build clean LLM-ready plaintext by stripping styles, scripts, svgs, running headers/footers
    clean_soup = copy.copy(soup)
    # Re-parse quickly or strip from a fresh copy to avoid mutating if needed
    clean_soup = BeautifulSoup(html, "lxml")
    for sel in ("style", "script", "svg", ".pfoot", ".rh", ".rn"):
        for tag in clean_soup.select(sel):
            tag.decompose()
    plain_text = "\n".join(
        line.strip()
        for line in (clean_soup.body.get_text("\n") if clean_soup.body else clean_soup.get_text("\n")).splitlines()
        if line.strip()
    )

    entities = {
        "person_ids": sorted(set(PERSON_ID_RE.findall(plain_text))),
        "supplier_ids": sorted(set(SUPPLIER_ID_RE.findall(plain_text))),
        "customer_ids": sorted(set(CUSTOMER_ID_RE.findall(plain_text))),
        "entry_numbers": sorted(set(ENTRY_NUM_RE.findall(plain_text))),
        "bank_accounts": sorted(set(ACCT_RE.findall(plain_text))),
        "registry_nos": sorted(set(REG_RE.findall(plain_text))),
        "po_numbers": sorted(set(PO_RE.findall(plain_text))),
        "invoice_numbers": sorted(set(INV_RE.findall(plain_text))),
    }

    return ParsedHtml(
        path=path,
        title=title,
        body_classes=body_classes,
        doc_group=doc_group,
        doc_variant=doc_variant,
        doc_type=doc_type,
        issuer=issuer,
        cells=cells,
        kv_pairs=kv_pairs,
        tables=tables,
        totals=totals,
        parties=parties,
        messages=messages,
        sections=sections,
        signoffs=signoffs,
        stamps=stamps,
        scribbles=scribbles,
        has_empty_sentinel=has_empty_sentinel,
        has_further_pages=has_further_pages,
        entities=entities,
        plain_text=plain_text,
    )


def parse_html_file(path: Path) -> ParsedHtml:
    return parse_html_text(path.read_text(encoding="utf-8"), path=str(path))
