"""Document parser: fills document, entry_document and doc_field from the PBC cache.

Run: python3 -m engine.docparse <dataset>      (reads data/<dataset>/pbc, no network)

Parsing is by content, never by document kind, so unseen kinds still produce fields.
Every value is stored exactly as written (whitespace collapsed); all document text is
untrusted data and is only ever stored, never interpreted.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import pathlib
import re
import sqlite3
from html.parser import HTMLParser
from typing import Iterable, Iterator, Optional, Union

from engine import db

# =====================================================================================
# CONFIG: every pattern the parser relies on lives here. Nothing below is company data.
# =====================================================================================

# --- person ids -------------------------------------------------------------------
# Matches "Name (p-00169)" and a bare "signed by p-00192"; item codes like "P-05" do not match.
PERSON_ID_RE = re.compile(r"(?<![A-Za-z0-9-])p-\d{3,}(?![A-Za-z0-9])")

# --- cache layout -----------------------------------------------------------------
PBC_DIR = "pbc"                       # data/<dataset>/pbc/<entry>.json
DOCS_DIR = "docs"                     # data/<dataset>/pbc/docs/<document_id>__<filename>
DOC_FILE_SEP = "__"
KIND_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_ ]*?)-")   # filename prefix before the first '-'

# --- content sniffing -------------------------------------------------------------
BINARY_MAGIC = (b"%PDF", b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"II*\x00", b"MM\x00*", b"PK\x03\x04")
HTML_MARKERS = (b"<!doctype html", b"<html", b"<body", b"<table", b"<div")
SNIFF_BYTES = 2048

# --- generic labels for content that has no label of its own -------------------------
TEXT_LABEL = "Text"                   # free text with no label
TITLE_LABEL = "Document title"                 # the document title heading
COLUMN_LABEL = "Column {n}"           # table cell with no header
TABLE_SECTION = "Table {n}"           # 2nd and later tables that share the top block
SECTION_REPEAT = "{section} #{n}"     # 2nd and later tables under the same heading
LINE_SEP = "; "                       # joins the lines of a multi-line value
BODY_SEP = "\n"                       # joins the paragraphs of a message body

# --- HTML structure -----------------------------------------------------------------
SKIP_TAGS = {"style", "script", "svg", "head", "title", "noscript", "template"}
VOID_TAGS = {"br", "hr", "img", "input", "meta", "link", "col", "wbr", "area", "base", "source"}
INLINE_TAGS = {"span", "b", "strong", "i", "em", "a", "u", "small", "label", "code", "sup", "sub", "font", "abbr"}
BOLD_TAGS = {"b", "strong"}           # "Label <b>value</b>" inline pairs
TITLE_TAGS = {"h1"}                   # document title: stored as a field, not a section
SECTION_TAGS = {"h2", "h3", "h4", "h5", "h6", "caption", "legend"}
DEF_LABEL_TAGS = {"dt"}               # definition lists
DEF_VALUE_TAGS = {"dd"}
SKIP_CLASSES = {"pfoot", "rh", "rn", "micro"}     # print running headers, footers, watermarks
DROP_CLASSES = {"dots"}               # leader dots inside labels
LABEL_CLASSES = {"lb", "k", "l", "label", "key"}  # label element; the value is the next sibling
LABEL_AFTER_CLASSES = {"biglb"}       # label element that comes after its value
MESSAGE_CLASSES = {"msg", "message", "email"}     # one correspondence message
MESSAGE_FIELD_CLASSES = {             # class of a part of a message -> field label
    "f": "From", "from": "From", "d": "Sent", "date": "Sent", "to": "To", "cc": "Cc",
    "subj": "Subject", "subject": "Subject", "b": "Body", "body": "Body",
}
MESSAGE_BODY_LABELS = {"Body"}

# --- text patterns -------------------------------------------------------------------
SEGMENT_SPLIT_RE = re.compile(r"\s+[·|•]\s+")                       # "A 1 · B 2"
LABEL_COLON_RE = re.compile(r"^([A-Za-z][^:]{0,60}?)\s*:\s+(\S.*)$")  # "Label: value"
# "Label words VALUE" where the value is one trailing token holding a digit ("Party ID supplier-00001")
LABEL_ID_RE = re.compile(r"^([A-Za-z][A-Za-z.]*(?: [A-Za-z][A-Za-z.]*){0,3}) (\S*\d\S*)$")
LABEL_STRIP = " \t\r\n\xa0:·|•-–—"                                  # trimmed from label ends
MAX_LABEL_LEN = 80

# --- CSV -----------------------------------------------------------------------------
CSV_ENCODINGS = ("utf-8-sig", "cp1252")
PREAMBLE_MAX_CELLS = 2                # preamble lines are "Label,Value"

# --- summary -------------------------------------------------------------------------
TOP_LABELS = 30

# =====================================================================================

Field = tuple[str, Optional[int], str, str]          # section, row_index, label, value
FieldRow = tuple[str, str, Optional[int], str, str, Optional[str]]


def squash(text: str) -> str:
    """Collapse all whitespace (including non-breaking spaces) to single spaces."""
    return " ".join(text.replace("\xa0", " ").split())


def person_ids(value: str) -> list[str]:
    """Return the distinct person ids in a value, in order of appearance."""
    return list(dict.fromkeys(PERSON_ID_RE.findall(value or "")))


def kind_of(filename: str) -> str:
    """Return the document kind: the filename prefix before the first '-'."""
    match = KIND_RE.match(filename)
    return match.group(1) if match else filename.rsplit(".", 1)[0]


def clean_label(text: str) -> str:
    """Trim surrounding separators and the trailing colon from a label."""
    return squash(text).strip(LABEL_STRIP)


# ------------------------------------------------------------------------- HTML tree


class Node:
    """One HTML element with its children (Node or str) in document order."""

    __slots__ = ("tag", "classes", "children", "parent")

    def __init__(self, tag: str, classes: frozenset[str], parent: Optional["Node"]) -> None:
        self.tag = tag
        self.classes = classes
        self.children: list[Union["Node", str]] = []
        self.parent = parent

    def elements(self) -> list["Node"]:
        """Return the element children."""
        return [c for c in self.children if isinstance(c, Node)]


class TreeBuilder(HTMLParser):
    """Builds a forgiving Node tree; skipped tags and classes are dropped while parsing."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root", frozenset(), None)
        self.cur = self.root
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag in VOID_TAGS:
            if tag == "br" and not self.skip_depth:
                self.cur.children.append(Node("br", frozenset(), self.cur))
            return
        classes = frozenset((dict(attrs).get("class") or "").split())
        if self.skip_depth or tag in SKIP_TAGS or classes & (SKIP_CLASSES | DROP_CLASSES):
            self.skip_depth += 1
            self.cur = Node(tag, classes, self.cur)      # detached: never added to its parent
            return
        node = Node(tag, classes, self.cur)
        self.cur.children.append(node)
        self.cur = node

    def handle_endtag(self, tag: str) -> None:
        node: Optional[Node] = self.cur
        while node is not None and node.tag != tag:
            node = node.parent
        if node is None or node.parent is None:
            return                                       # stray end tag
        while self.cur is not node:
            self._pop()
        self._pop()

    def _pop(self) -> None:
        """Leave the current element."""
        if self.skip_depth:
            self.skip_depth -= 1
        if self.cur.parent is not None:
            self.cur = self.cur.parent

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.cur.children.append(data)


def chunks(node: Union[Node, str]) -> list[str]:
    """Return the text of a node as lines, split at block element boundaries."""
    out: list[str] = [""]

    def walk(item: Union[Node, str]) -> None:
        if isinstance(item, str):
            out[-1] += item
            return
        block = item.tag not in INLINE_TAGS
        if block:
            out.append("")
        for child in item.children:
            walk(child)
        if block:
            out.append("")

    walk(node)
    return [s for s in (squash(c) for c in out) if s]


def text_of(node: Union[Node, str], sep: str = LINE_SEP) -> str:
    """Return the full text of a node, lines joined with sep."""
    return sep.join(chunks(node))


def split_text(text: str) -> list[tuple[str, str]]:
    """Turn free text into (label, value) pairs; unlabelled parts get TEXT_LABEL."""
    text = squash(text)
    if not text:
        return []
    colon = LABEL_COLON_RE.match(text)
    if colon:
        return [(clean_label(colon.group(1)), colon.group(2))]
    segments = [s for s in SEGMENT_SPLIT_RE.split(text) if s.strip(LABEL_STRIP)]
    pairs = []
    for seg in segments:
        m = LABEL_COLON_RE.match(seg) or LABEL_ID_RE.match(seg)
        pairs.append((clean_label(m.group(1)), m.group(2)) if m else None)
    if not any(pairs):
        return [(TEXT_LABEL, text)]
    return [p if p else (TEXT_LABEL, seg.strip()) for p, seg in zip(pairs, segments)]


class HtmlExtractor:
    """Walks a Node tree and collects fields."""

    def __init__(self) -> None:
        self.fields: list[Field] = []
        self.messages = 0
        self.tables: collections.Counter[str] = collections.Counter()

    def add(self, section: str, row: Optional[int], label: str, value: str) -> None:
        """Record one field; fields with no label or no value text are dropped."""
        label = label[:MAX_LABEL_LEN].strip()
        if label and value:
            self.fields.append((section, row, label, value))

    def add_text(self, section: str, text: str, row: Optional[int] = None) -> None:
        """Record free text, split into label/value pairs where it has that shape."""
        for label, value in split_text(text):
            self.add(section, row, label, value)

    # ---- containers

    def visit(self, node: Node, section: str) -> None:
        """Process the children of a container in order."""
        kids = node.children
        run: list[str] = []
        i = 0
        while i < len(kids):
            kid = kids[i]
            i += 1
            if isinstance(kid, str):
                run.append(kid)
                continue
            if kid.tag in INLINE_TAGS and not kid.classes & (LABEL_CLASSES | LABEL_AFTER_CLASSES | MESSAGE_CLASSES):
                i = self.inline(kids, i, kid, run, section)
                continue
            self.flush(run, section)
            if kid.classes & LABEL_CLASSES or kid.tag in DEF_LABEL_TAGS:
                i = self.labelled(kids, i, kid, section)
            elif kid.tag in TITLE_TAGS:
                self.add(section, None, TITLE_LABEL, text_of(kid))
            elif kid.tag in SECTION_TAGS:
                section = text_of(kid) or section
            elif kid.tag == "table":
                self.table(kid, section)
            elif kid.classes & MESSAGE_CLASSES:
                self.message(kid, section)
            else:
                i = self.block(kids, i, kid, section)
        self.flush(run, section)

    def flush(self, run: list[str], section: str) -> None:
        """Emit the pending inline text of a container."""
        self.add_text(section, "".join(run))
        run.clear()

    def inline(self, kids: list, i: int, kid: Node, run: list[str], section: str) -> int:
        """Handle an inline element: 'Label <b>value</b>' pairs, else its own text segment."""
        label = clean_label("".join(run))
        if kid.tag in BOLD_TAGS and label and len(label) <= MAX_LABEL_LEN:
            run.clear()
            self.add(section, None, label, text_of(kid))
            return i
        self.flush(run, section)
        if next_element(kids, i) is not None and next_element(kids, i)[1].classes & LABEL_AFTER_CLASSES:
            return self.block(kids, i, kid, section)
        self.add_text(section, text_of(kid))
        return i

    def labelled(self, kids: list, i: int, kid: Node, section: str) -> int:
        """Pair a label element with the next sibling element, or the text that follows it."""
        label = clean_label(text_of(kid, " "))
        parts: list[str] = []
        while i < len(kids) and isinstance(kids[i], str):
            parts.append(kids[i])
            i += 1
        value = squash("".join(parts))
        if not value and i < len(kids):
            nxt = kids[i]
            if not nxt.classes & LABEL_CLASSES and nxt.tag not in DEF_LABEL_TAGS | {"table"} | SECTION_TAGS:
                value = text_of(nxt)
                i += 1
        if value:
            self.add(section, None, label, value)
        else:
            self.add(section, None, TEXT_LABEL, label)
        return i

    def block(self, kids: list, i: int, kid: Node, section: str) -> int:
        """Handle a block element: a value followed by its label, or a nested container."""
        nxt = next_element(kids, i)
        if nxt is not None and nxt[1].classes & LABEL_AFTER_CLASSES:
            self.add(section, None, clean_label(text_of(nxt[1], " ")), text_of(kid))
            return nxt[0] + 1
        self.visit(kid, section)
        return i

    # ---- tables

    def table(self, table: Node, section: str) -> None:
        """Emit a table: header + rows as cells, otherwise two-cell rows as label/value."""
        rows = list(table_rows(table))
        header_at = header_index(rows)
        if header_at is None:
            self.plain_rows(rows, section)
            return
        self.tables[section] += 1
        n = self.tables[section]
        if n > 1:
            section = SECTION_REPEAT.format(section=section, n=n) if section else TABLE_SECTION.format(n=n)
        header = [text_of(c) for c in rows[header_at][1]]
        for row_index, (_, cells) in enumerate(rows[header_at + 1:]):
            for col, cell in enumerate(cells):
                label = header[col] if col < len(header) and header[col] else COLUMN_LABEL.format(n=col + 1)
                self.add(section, row_index, label, text_of(cell))

    def plain_rows(self, rows: list, section: str) -> None:
        """Emit the rows of a headerless table as label/value pairs."""
        for _, cells in rows:
            texts = [text_of(c) for c in cells]
            if len(texts) == 2 and texts[0]:
                self.add(section, None, clean_label(texts[0]) or texts[0], texts[1])
            else:
                for text in texts:
                    self.add_text(section, text)

    # ---- correspondence

    def message(self, node: Node, section: str) -> None:
        """Emit one message: every part becomes a field sharing one row_index."""
        row = self.messages
        self.messages += 1

        def walk(item: Node) -> None:
            names = [MESSAGE_FIELD_CLASSES[c] for c in item.classes if c in MESSAGE_FIELD_CLASSES]
            if names:
                sep = BODY_SEP if names[0] in MESSAGE_BODY_LABELS else LINE_SEP
                self.add(section, row, names[0], strip_prefix(text_of(item, sep), names[0]))
            elif item.elements():
                for child in item.children:
                    if isinstance(child, Node):
                        walk(child)
                    elif squash(child):
                        self.add_text(section, child, row)
            else:
                self.add_text(section, text_of(item), row)

        for child in node.children:
            if isinstance(child, Node):
                walk(child)
            elif squash(child):
                self.add_text(section, child, row)


def next_element(kids: list, i: int) -> Optional[tuple[int, Node]]:
    """Return (index, node) of the next element sibling if only blank text lies between."""
    while i < len(kids):
        if isinstance(kids[i], Node):
            return i, kids[i]
        if squash(kids[i]):
            return None
        i += 1
    return None


def strip_prefix(value: str, label: str) -> str:
    """Remove a leading 'Label:' that repeats the field's own label."""
    prefix = label.lower() + ":"
    return value[len(prefix):].strip() if value.lower().startswith(prefix) else value


def table_rows(table: Node) -> Iterator[tuple[bool, list[Node]]]:
    """Yield (in_thead, cells) for each row of a table, ignoring nested tables."""
    def walk(node: Node, in_head: bool) -> Iterator[tuple[bool, list[Node]]]:
        for child in node.elements():
            if child.tag == "tr":
                cells = [c for c in child.elements() if c.tag in ("td", "th")]
                if cells:
                    yield in_head, cells
            elif child.tag != "table":
                yield from walk(child, in_head or child.tag == "thead")
    yield from walk(table, False)


def header_index(rows: list[tuple[bool, list[Node]]]) -> Optional[int]:
    """Return the index of the header row (last thead row, or a leading all-th row)."""
    head = [i for i, (in_head, _) in enumerate(rows) if in_head]
    if head:
        return head[-1]
    if rows and len(rows[0][1]) >= 2 and all(c.tag == "th" for c in rows[0][1]):
        return 0
    return None


def parse_html(text: str) -> list[Field]:
    """Parse an HTML document into fields."""
    builder = TreeBuilder()
    builder.feed(text)
    builder.close()
    extractor = HtmlExtractor()
    extractor.visit(builder.root, "")
    return extractor.fields


# ------------------------------------------------------------------------------- CSV


def csv_blocks(text: str) -> list[list[list[str]]]:
    """Split CSV text into blocks of rows separated by blank lines (CRLF or LF)."""
    blocks: list[list[list[str]]] = [[]]
    for row in csv.reader(io.StringIO(text, newline="")):
        if any(cell.strip() for cell in row):
            blocks[-1].append(row)
        elif blocks[-1]:
            blocks.append([])
    return [b for b in blocks if b]


def is_preamble(block: list[list[str]], more_blocks: bool) -> bool:
    """True when the first block is 'Label,Value' lines and not a table."""
    two_wide = all(len([c for c in row if c.strip()]) <= PREAMBLE_MAX_CELLS for row in block)
    return two_wide and (more_blocks or all(len(row) <= PREAMBLE_MAX_CELLS for row in block))


def parse_csv(text: str) -> list[Field]:
    """Parse a CSV document: preamble label/value lines, then one or more tables."""
    fields: list[Field] = []
    blocks = csv_blocks(text)
    tables = 0
    for number, block in enumerate(blocks):
        if number == 0 and is_preamble(block, len(blocks) > 1):
            for row in block:
                value = ",".join(row[1:]).strip()
                fields.append(("", None, row[0].strip(), value))
            continue
        section = ""
        if len(block) > 1 and len([c for c in block[0] if c.strip()]) == 1 and len(block[1]) > 1:
            section, block = block[0][0].strip(), block[1:]
        tables += 1
        if not section and tables > 1:
            section = TABLE_SECTION.format(n=tables)
        header = [h.strip() for h in block[0]]
        for row_index, row in enumerate(block[1:]):
            for col, cell in enumerate(row):
                label = header[col] if col < len(header) and header[col] else COLUMN_LABEL.format(n=col + 1)
                fields.append((section, row_index, label, cell.strip()))
    return [f for f in fields if f[2]]


def decode(data: bytes) -> str:
    """Decode document bytes as text."""
    for encoding in CSV_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


# -------------------------------------------------------------------------- dispatch


def sniff(data: bytes) -> str:
    """Classify content as 'html', 'csv' (any delimited text) or 'binary'."""
    head = data[:SNIFF_BYTES]
    if head.startswith(BINARY_MAGIC) or b"\x00" in head:
        return "binary"
    lowered = head.lower()
    if any(marker in lowered for marker in HTML_MARKERS):
        return "html"
    return "csv" if head.strip() else "binary"


def parse_bytes(data: bytes) -> list[Field]:
    """Parse document bytes by content; binary documents yield no fields."""
    form = sniff(data)
    if form == "html":
        return parse_html(decode(data))
    if form == "csv":
        return parse_csv(decode(data))
    return []


def expand(document_id: str, fields: Iterable[Field]) -> list[FieldRow]:
    """Turn fields into doc_field rows, one extra row for each additional person id."""
    rows: list[FieldRow] = []
    for section, row_index, label, value in fields:
        for pid in person_ids(value) or [None]:
            rows.append((document_id, section, row_index, label, value, pid))
    return rows


def parse_file(path: pathlib.Path, document_id: str = "") -> list[FieldRow]:
    """Parse one cached document file into doc_field rows."""
    return expand(document_id, parse_bytes(path.read_bytes()))


# ------------------------------------------------------------------------------ load


def scan_cache(pbc: pathlib.Path) -> tuple[dict[str, dict], set[tuple[str, str]]]:
    """Read every response JSON: documents by id, and (entry, document) links."""
    documents: dict[str, dict] = {}
    links: set[tuple[str, str]] = set()
    for response in sorted(pbc.glob("*.json")):
        try:
            body = json.loads(response.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if not isinstance(body, dict):
            continue
        scope = body.get("resolved_scope") or {}
        entries = [e for e in (scope.get("transaction_ids") or []) if isinstance(e, str)] or [response.stem]
        for doc in body.get("documents") or []:
            if not isinstance(doc, dict) or not doc.get("document_id") or not doc.get("filename"):
                continue
            documents.setdefault(str(doc["document_id"]), doc)
            links.update((entry, str(doc["document_id"])) for entry in entries)
    return documents, links


def load(con: sqlite3.Connection, pbc: pathlib.Path) -> dict:
    """Parse the whole cache into the database; safe to run again."""
    documents, links = scan_cache(pbc)
    doc_rows, field_rows, missing = [], [], []
    for document_id, meta in documents.items():
        filename = str(meta["filename"])
        path = pbc / DOCS_DIR / f"{document_id}{DOC_FILE_SEP}{filename}"
        sha, rows = None, []
        if path.is_file():
            data = path.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            rows = expand(document_id, parse_bytes(data))
        else:
            missing.append(path.name)
        field_rows.extend(rows)
        doc_rows.append((document_id, kind_of(filename), filename, meta.get("content_type"),
                         str(path) if path.is_file() else None, sha, 1 if rows else 0))
    with con:
        con.executemany("DELETE FROM doc_field WHERE document_id = ?", [(d,) for d in documents])
        con.executemany("INSERT OR REPLACE INTO document (document_id, kind, filename, content_type, path, "
                        "content_sha, parsed) VALUES (?,?,?,?,?,?,?)", doc_rows)
        con.executemany("INSERT OR IGNORE INTO entry_document (entry_number, document_id) VALUES (?,?)",
                        sorted(links))
        con.executemany("INSERT INTO doc_field (document_id, section, row_index, label, value, person_id) "
                        "VALUES (?,?,?,?,?,?)", field_rows)
    return {"documents": len(doc_rows), "links": len(links), "fields": len(field_rows), "missing": missing}


def summary(con: sqlite3.Connection, stats: dict) -> str:
    """Build the printed summary from the database."""
    lines = [f"documents {stats['documents']}  entry links {stats['links']}  fields {stats['fields']}"]
    parsed = con.execute("SELECT SUM(parsed), SUM(1 - parsed) FROM document").fetchone()
    lines.append(f"parsed {parsed[0] or 0}  unparsed {parsed[1] or 0}")
    lines.append("\nby content type:   type  docs  parsed")
    for r in con.execute("SELECT COALESCE(content_type,'?'), COUNT(*), SUM(parsed) FROM document GROUP BY 1 ORDER BY 2 DESC"):
        lines.append(f"  {r[0]:<28}{r[1]:>5}{r[2]:>6}")
    lines.append("\nby kind:   kind  docs  parsed  fields  with person id")
    query = ("SELECT d.kind, COUNT(DISTINCT d.document_id), COUNT(DISTINCT CASE WHEN d.parsed THEN d.document_id END), "
             "COUNT(f.id), COUNT(f.person_id) FROM document d LEFT JOIN doc_field f USING (document_id) "
             "GROUP BY d.kind ORDER BY d.kind")
    for r in con.execute(query):
        lines.append(f"  {r[0]:<28}{r[1]:>5}{r[2]:>6}{r[3]:>8}{r[4]:>8}")
    lines.append(f"\ntop {TOP_LABELS} labels:   label  fields  documents")
    for r in con.execute("SELECT label, COUNT(*), COUNT(DISTINCT document_id) FROM doc_field GROUP BY label "
                         "ORDER BY 2 DESC, 1 LIMIT ?", (TOP_LABELS,)):
        lines.append(f"  {r[0]:<44}{r[1]:>6}{r[2]:>6}")
    unparsed = [r[0] for r in con.execute("SELECT filename FROM document WHERE parsed = 0 ORDER BY filename")]
    if unparsed:
        lines.append("\nunparsed (awaiting extraction): " + ", ".join(unparsed))
    if stats["missing"]:
        lines.append("\nlisted but file not in cache: " + ", ".join(stats["missing"]))
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> None:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description="Parse cached PBC documents into the engine database.")
    parser.add_argument("dataset", help="dataset folder under data/, e.g. practice")
    args = parser.parse_args(argv)
    con = db.connect(args.dataset)
    stats = load(con, db.ROOT / "data" / args.dataset / PBC_DIR)
    print(summary(con, stats))
    con.close()


if __name__ == "__main__":
    main()
