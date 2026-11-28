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
# Matches "Name (p-00001)" and a bare "signed by p-00002"; item codes like "P-05" do not match.
# This constant is only the fallback: load() derives the pattern from person.person_id when
# that table has rows (see person_id_pattern), so another id format needs no code change.
PERSON_ID_RE = re.compile(r"(?<![A-Za-z0-9-])p-\d{3,}(?![A-Za-z0-9])")
PERSON_ID_SHAPE_RE = re.compile(r"^(.*?)(\d+)$")      # an id is a prefix followed by a digit run
PERSON_ID_BEFORE = r"(?<![A-Za-z0-9-])"               # what may not come right before an id
PERSON_ID_AFTER = r"(?![A-Za-z0-9])"                  # what may not come right after an id
MAX_ID_PREFIXES = 8                                   # more distinct prefixes than this: keep the fallback

# --- cache layout -----------------------------------------------------------------
PBC_DIR = "pbc"                       # data/<dataset>/pbc/<entry>.json
DOCS_DIR = "docs"                     # data/<dataset>/pbc/docs/<document_id>__<filename>
DOC_FILE_SEP = "__"
KIND_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_ ]*?)-")   # filename prefix before the first '-'
KIND_LEAD_RE = re.compile(r"^[\d\W_]+")                # leading date or counter: "2025-01-invoice"
KIND_TAIL_RE = re.compile(r"(?:[-_ ]+[A-Z]+\d*|[-_ ]*\d+)$")   # trailing id: "order_PO", "PO123"
KIND_WARN_SHARE = 0.5                 # warn when distinct kinds exceed this share of the documents

# --- content sniffing -------------------------------------------------------------
BINARY_MAGIC = (b"%PDF", b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"II*\x00", b"MM\x00*", b"PK\x03\x04")
HTML_MARKERS = (b"<!doctype html", b"<html", b"<body", b"<table", b"<div")
TAG_START_RE = re.compile(rb"^\s*<[A-Za-z!?/]")       # generic test: the content starts with a tag
SNIFF_BYTES = 2048
BOM = b"\xef\xbb\xbf"
HTML_TYPES = {"text/html", "application/xhtml+xml", "text/xml", "application/xml"}
HTML_EXTENSIONS = {"html", "htm", "xhtml", "xml"}
CSV_TYPES = {"text/csv", "application/csv", "text/tab-separated-values"}
CSV_EXTENSIONS = {"csv", "tsv", "tab"}
DELIMITERS = (",", ";", "\t", "|")    # tried in this order; ties go to the earlier one
DELIMITER_SAMPLE_LINES = 50
DELIMITED_MIN_SHARE = 0.5             # untyped text is a table when this share of its lines has 2+ cells
SUSPECT_LABEL_LEN = 60                # a longer label is taken as mis-parsed content, not a label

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
IMPLIED_END = {                       # opening the key closes a still-open element of the set
    "p": {"p"}, "li": {"li"}, "option": {"option"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"},
    "td": {"td", "th"}, "th": {"td", "th"}, "tr": {"tr", "td", "th"},
}
HEADER_MIN_COLUMNS = 3                # an unmarked first row can be a header only in a table this wide
DIGIT_RE = re.compile(r"\d")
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
# A token in brackets is a qualifier of the words before it ("Jane Roe (p-00123)"), not a value.
LABEL_ID_RE = re.compile(r"^([A-Za-z][A-Za-z.]*(?: [A-Za-z][A-Za-z.]*){0,3}) ([^\s(\[]\S*\d\S*|\d\S*)$")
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


def person_id_pattern(ids: Iterable[str]) -> Optional["re.Pattern[str]"]:
    """Derive the id pattern from real person ids: shared prefix(es) plus the digit run.

    Returns None when the ids have no usable common shape (no ids, an id without a trailing
    digit run, an id with no prefix, or too many prefixes); the caller then keeps PERSON_ID_RE.
    """
    prefixes: dict[str, None] = {}
    lengths: set[int] = set()
    for pid in ids:
        match = PERSON_ID_SHAPE_RE.match(str(pid).strip())
        if not match or not match.group(1) or DIGIT_RE.search(match.group(1)):
            return None
        prefixes[match.group(1)] = None
        lengths.add(len(match.group(2)))
    if not prefixes or len(prefixes) > MAX_ID_PREFIXES:
        return None
    alternatives = "|".join(re.escape(p) for p in sorted(prefixes, key=len, reverse=True))
    return re.compile(f"{PERSON_ID_BEFORE}(?:{alternatives})\\d{{{min(lengths)},{max(lengths)}}}{PERSON_ID_AFTER}",
                      re.IGNORECASE)


def person_ids(value: str, pattern: Optional["re.Pattern[str]"] = None,
               known: Optional[dict[str, str]] = None) -> list[str]:
    """Return the distinct person ids in a value, in order of appearance.

    known maps a case-folded id to its spelling in the person table, so "P-00123" in a
    document resolves to the stored "p-00123"; an id that is not in the table is kept as written.
    """
    found = (pattern or PERSON_ID_RE).findall(value or "")
    if known:
        found = [known.get(pid.casefold(), pid) for pid in found]
    return list(dict.fromkeys(found))


def kind_of(filename: str) -> str:
    """Return the document kind: the filename prefix before the first '-', less a trailing id."""
    match = KIND_RE.match(filename)
    kind = match.group(1) if match else filename.rsplit(".", 1)[0]
    trimmed = KIND_TAIL_RE.sub("", KIND_LEAD_RE.sub("", kind) if not match else kind)
    return trimmed or kind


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

    def __init__(self, pattern: Optional["re.Pattern[str]"] = None) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("root", frozenset(), None)
        self.cur = self.root
        self.skip_depth = 0
        self.pattern = pattern or PERSON_ID_RE
        self.skip_root: Optional[Node] = None            # outermost skipped element
        self.skip_text: list[str] = []                   # its text, kept to check before dropping
        self.kept_person = 0                             # skipped elements kept: they name a person
        self.skipped_digit = 0                           # skipped elements dropped that hold a digit

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag in VOID_TAGS:
            if tag == "br" and not self.skip_depth:
                self.cur.children.append(Node("br", frozenset(), self.cur))
            return
        self._close_implied(tag)
        classes = frozenset((dict(attrs).get("class") or "").split())
        if self.skip_depth or tag in SKIP_TAGS or classes & (SKIP_CLASSES | DROP_CLASSES):
            self.skip_depth += 1
            self.cur = Node(tag, classes, self.cur)      # detached: never added to its parent
            if self.skip_depth == 1:
                self.skip_root, self.skip_text = self.cur, []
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

    def _close_implied(self, tag: str) -> None:
        """Close elements whose end tag was left out: a new <td> ends the open <td>, and so on."""
        closes = IMPLIED_END.get(tag)
        while closes:
            node = self.cur
            while node.parent is not None and node.tag in INLINE_TAGS:
                node = node.parent
            if node.parent is None or node.tag not in closes:
                return
            while self.cur is not node:
                self._pop()
            self._pop()

    def _pop(self) -> None:
        """Leave the current element."""
        if self.skip_depth:
            self.skip_depth -= 1
            if not self.skip_depth:
                self._end_skip()
        if self.cur.parent is not None:
            self.cur = self.cur.parent

    def _end_skip(self) -> None:
        """Decide the fate of a skipped element: one that names a person is kept as text."""
        root, text = self.skip_root, squash(" ".join(self.skip_text))
        self.skip_root, self.skip_text = None, []
        if root is None or root.parent is None or not root.classes & SKIP_CLASSES or root.tag in SKIP_TAGS:
            return
        if self.pattern.search(text):
            kept = Node("div", frozenset(), root.parent)
            kept.children.append(text)
            root.parent.children.append(kept)
            self.kept_person += 1
        elif DIGIT_RE.search(text):
            self.skipped_digit += 1

    def _in_dropped(self) -> bool:
        """True when the current skipped position is inside a tag or class that is always dropped."""
        node: Optional[Node] = self.cur
        while node is not None:
            if node.tag in SKIP_TAGS or node.classes & DROP_CLASSES:
                return True
            if node is self.skip_root:
                return False
            node = node.parent
        return False

    def handle_data(self, data: str) -> None:
        if not self.skip_depth:
            self.cur.children.append(data)
        elif not self._in_dropped():
            self.skip_text.append(data)

    def close(self) -> None:
        super().close()
        if self.skip_depth:                              # skipped element never closed
            self.skip_depth = 0
            self._end_skip()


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
            value = text_of(kid)
            if value:
                run.clear()
                self.add(section, None, label, value)
            return i                                     # empty bold: the label stays in the text run
        self.flush(run, section)
        if next_element(kids, i) is not None and next_element(kids, i)[1].classes & LABEL_AFTER_CLASSES:
            return self.block(kids, i, kid, section)
        self.add_text(section, text_of(kid))
        return i

    def labelled(self, kids: list, i: int, kid: Node, section: str) -> int:
        """Pair a label element with the next sibling element, or the text that follows it."""
        label = clean_label(text_of(kid, " "))
        parts: list[str] = []
        while i < len(kids):
            if isinstance(kids[i], str):
                parts.append(kids[i])
            elif kids[i].tag != "br" or squash("".join(parts)):
                break                                    # a line break before the value is skipped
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
        self.plain_rows(rows[:header_at], section)       # header rows above the column header row
        if header_at + 1 == len(rows):                   # a header and no data rows
            for cell in rows[header_at][1]:
                self.add(section, None, TEXT_LABEL, text_of(cell))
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
        for row_index, (_, cells) in enumerate(rows):
            texts = [text_of(c) for c in cells]
            if len(texts) == 2 and texts[0]:
                self.add(section, None, clean_label(texts[0]) or texts[0], texts[1])
            else:
                for text in texts:                       # a row of 3 or more cells keeps its row index
                    self.add_text(section, text, row_index if len(texts) >= HEADER_MIN_COLUMNS else None)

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
    if unmarked_header(rows):
        return 0
    return None


def all_bold(cell: Node) -> bool:
    """True when every piece of text in the cell sits inside a bold element."""
    def walk(node: Node, bold: bool) -> bool:
        for child in node.children:
            if isinstance(child, str):
                if squash(child) and not bold:
                    return False
            elif not walk(child, bold or child.tag in BOLD_TAGS):
                return False
        return True
    return bool(text_of(cell)) and walk(cell, False)


def unmarked_header(rows: list[tuple[bool, list[Node]]]) -> bool:
    """True when the first row of plain <td> cells is a header.

    Needs a table of HEADER_MIN_COLUMNS or more columns where every row has the same width,
    and a first row that is all bold, or holds no digit while the rows below do.
    """
    if len(rows) < 2 or len(rows[0][1]) < HEADER_MIN_COLUMNS:
        return False
    if any(len(cells) != len(rows[0][1]) for _, cells in rows):
        return False
    first = [text_of(c) for c in rows[0][1]]
    if not all(first):
        return False
    if all(all_bold(c) for c in rows[0][1]):
        return True
    below = any(DIGIT_RE.search(text_of(c)) for _, cells in rows[1:] for c in cells)
    return below and not any(DIGIT_RE.search(t) for t in first)


def parse_html(text: str, pattern: Optional["re.Pattern[str]"] = None, info: Optional[dict] = None) -> list[Field]:
    """Parse an HTML document into fields; info, when given, receives the skip counters."""
    builder = TreeBuilder(pattern)
    builder.feed(text)
    builder.close()
    extractor = HtmlExtractor()
    extractor.visit(builder.root, "")
    if info is not None:
        info["kept_person"] = builder.kept_person
        info["skipped_digit"] = builder.skipped_digit
    return extractor.fields


# ------------------------------------------------------------------------------- CSV


def cell_counts(text: str, delimiter: str) -> list[int]:
    """Return the number of non-empty cells on each non-blank sample line, split at delimiter."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:DELIMITER_SAMPLE_LINES]
    try:
        rows = list(csv.reader(io.StringIO("\n".join(lines), newline=""), delimiter=delimiter))
    except csv.Error:
        return []
    return [len([c for c in row if c.strip()]) for row in rows if row]


def detect_delimiter(text: str) -> str:
    """Return the delimiter (of DELIMITERS) that splits the most sample lines into cells."""
    best, best_score = DELIMITERS[0], (0, 0)
    for delimiter in DELIMITERS:
        counts = cell_counts(text, delimiter)
        score = (sum(1 for n in counts if n >= 2), sum(counts))
        if score > best_score:
            best, best_score = delimiter, score
    return best


def looks_delimited(text: str) -> bool:
    """True when text of no known type has the shape of a table.

    Most lines must split into 2 or more cells, and the delimiter must mostly not be followed
    by a space (in prose a comma is; in data it is not).
    """
    if text.lstrip()[:1] in ("{", "["):                  # JSON
        return False
    delimiter = detect_delimiter(text)
    counts = cell_counts(text, delimiter)
    wide = sum(1 for n in counts if n >= 2)
    if not wide or wide < len(counts) * DELIMITED_MIN_SHARE:
        return False
    return text.count(delimiter + " ") * 2 < text.count(delimiter)


def csv_blocks(text: str, delimiter: str = ",") -> list[list[list[str]]]:
    """Split CSV text into blocks of rows separated by blank lines (CRLF or LF)."""
    blocks: list[list[list[str]]] = [[]]
    for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
        if any(cell.strip() for cell in row):
            blocks[-1].append(row)
        elif blocks[-1]:
            blocks.append([])
    return [b for b in blocks if b]


def is_preamble(block: list[list[str]], more_blocks: bool) -> bool:
    """True when the first block is 'Label,Value' lines and not a table."""
    two_wide = all(len([c for c in row if c.strip()]) <= PREAMBLE_MAX_CELLS for row in block)
    if two_wide and (more_blocks or all(len(row) <= PREAMBLE_MAX_CELLS for row in block)):
        return True
    # A value with an unquoted delimiter makes one line wider ("Address,12 Example Street,Sometown"):
    # still a preamble when it opens with a label/value line and at least half the lines are two wide.
    opens_with_pair = len(block[0]) == PREAMBLE_MAX_CELLS and all(c.strip() for c in block[0])
    narrow = sum(1 for row in block if len(row) <= PREAMBLE_MAX_CELLS)
    return opens_with_pair and narrow * 2 >= len(block) and len({len(row) for row in block}) > 1


def split_preamble(block: list[list[str]]) -> Optional[int]:
    """Return where a table starts in a block that has no blank line after its preamble.

    That is: label/value lines (at least one with two cells), then two or more rows of one
    width of 3 or more cells. Returns None when the block does not have that shape.
    """
    lead = 0
    while lead < len(block) and len(block[lead]) <= PREAMBLE_MAX_CELLS:
        lead += 1
    rest = block[lead:]
    has_pair = any(len([c for c in row if c.strip()]) == PREAMBLE_MAX_CELLS for row in block[:lead])
    if not has_pair or len(rest) < 2 or len({len(row) for row in rest}) != 1:
        return None
    return lead


def parse_csv(text: str, delimiter: Optional[str] = None) -> list[Field]:
    """Parse delimited text: preamble label/value lines, then one or more tables."""
    fields: list[Field] = []
    delimiter = delimiter or detect_delimiter(text)
    blocks = csv_blocks(text, delimiter)
    if blocks:
        cut = split_preamble(blocks[0])
        if cut:
            blocks[:1] = [blocks[0][:cut], blocks[0][cut:]]
    tables = 0
    for number, block in enumerate(blocks):
        if number == 0 and is_preamble(block, len(blocks) > 1):
            for row in block:
                value = delimiter.join(row[1:]).strip()
                fields.append(("", None, row[0].strip(), value))
            continue
        section = ""
        if len(block) > 1 and len([c for c in block[0] if c.strip()]) == 1 and len(block[1]) > 1:
            section, block = block[0][0].strip(), block[1:]
        tables += 1
        if not section and tables > 1:
            section = TABLE_SECTION.format(n=tables)
        header = [h.strip() for h in block[0]]
        if len(block) == 1:                              # a header and no data rows: keep the labels
            fields.extend((section, None, h, "") for h in header)
        for row_index, row in enumerate(block[1:]):
            for col, cell in enumerate(row):
                label = header[col] if col < len(header) and header[col] else COLUMN_LABEL.format(n=col + 1)
                fields.append((section, row_index, label, cell.strip()))
    return [f for f in fields if f[2]]


def parse_text(text: str) -> list[Field]:
    """Parse text of an unknown type: one TEXT_LABEL field per non-blank line, nothing interpreted."""
    return [("", None, TEXT_LABEL, line) for line in (squash(ln) for ln in text.splitlines()) if line]


def decode(data: bytes) -> str:
    """Decode document bytes as text."""
    for encoding in CSV_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


# -------------------------------------------------------------------------- dispatch


def type_hint(content_type: Optional[str], filename: Optional[str]) -> str:
    """Return 'html', 'csv' or '' from the declared content type, else the file extension."""
    declared = (content_type or "").split(";")[0].strip().lower()
    extension = (filename or "").rsplit(".", 1)[-1].lower() if "." in (filename or "") else ""
    for value, html, delimited in ((declared, HTML_TYPES, CSV_TYPES), (extension, HTML_EXTENSIONS, CSV_EXTENSIONS)):
        if value in html:
            return "html"
        if value in delimited:
            return "csv"
    return ""


def sniff(data: bytes, content_type: Optional[str] = None, filename: Optional[str] = None) -> str:
    """Classify content as 'html', 'csv' (delimited text), 'text' (anything else readable) or 'binary'.

    The content decides first (binary signature, then markup); the declared content type and
    the file extension decide between delimited and plain text when the content is neither.
    """
    head = data[:SNIFF_BYTES]
    if head.startswith(BINARY_MAGIC) or b"\x00" in head or not head.strip():
        return "binary"
    hint = type_hint(content_type, filename)
    body = head[len(BOM):] if head.startswith(BOM) else head
    if TAG_START_RE.match(body):
        return "html"
    if hint != "csv" and any(marker in head.lower() for marker in HTML_MARKERS):
        return "html"
    if hint:
        return hint
    return "csv" if looks_delimited(decode(head)) else "text"


def parse_bytes(data: bytes, content_type: Optional[str] = None, filename: Optional[str] = None,
                pattern: Optional["re.Pattern[str]"] = None, info: Optional[dict] = None) -> list[Field]:
    """Parse document bytes by content; binary documents yield no fields."""
    form = sniff(data, content_type, filename)
    if info is not None:
        info["form"] = form
    if form == "html":
        return parse_html(decode(data), pattern, info)
    if form == "csv":
        return parse_csv(decode(data))
    if form == "text":
        return parse_text(decode(data))
    return []


def suspect(fields: Iterable[Field]) -> bool:
    """True when no field is usable: each has an empty value or a label too long to be a label."""
    return all(not value.strip() or len(label) > SUSPECT_LABEL_LEN for _, _, label, value in fields)


def expand(document_id: str, fields: Iterable[Field], pattern: Optional["re.Pattern[str]"] = None,
           known: Optional[dict[str, str]] = None) -> list[FieldRow]:
    """Turn fields into doc_field rows, one extra row for each additional person id.

    Ids are read from the value and from the label, value first.
    """
    rows: list[FieldRow] = []
    for section, row_index, label, value in fields:
        ids = person_ids(value, pattern, known)
        ids += [pid for pid in person_ids(label, pattern, known) if pid not in ids]
        for pid in ids or [None]:
            rows.append((document_id, section, row_index, label, value, pid))
    return rows


def parse_file(path: pathlib.Path, document_id: str = "") -> list[FieldRow]:
    """Parse one cached document file into doc_field rows."""
    return expand(document_id, parse_bytes(path.read_bytes(), filename=path.name))


# ------------------------------------------------------------------------------ load


def scan_cache(pbc: pathlib.Path, report: Optional[dict] = None) -> tuple[dict[str, dict], set[tuple[str, str]]]:
    """Read every response JSON: documents by id, and (entry, document) links.

    A response that names several entries does not say which entry a document belongs to, so
    it adds no link here; report["multi"] receives (response, entries, document_id) for load()
    to settle from the document text. report["unreadable"] receives the responses that failed.
    """
    documents: dict[str, dict] = {}
    links: set[tuple[str, str]] = set()
    report = report if report is not None else {}
    unreadable = report.setdefault("unreadable", [])
    multi = report.setdefault("multi", [])
    for response in sorted(pbc.glob("*.json")):
        try:
            body = json.loads(response.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            unreadable.append(response.name)
            continue
        if not isinstance(body, dict):
            unreadable.append(response.name)
            continue
        scope = body.get("resolved_scope") or {}
        ids = scope.get("transaction_ids") if isinstance(scope, dict) else None
        entries = list(dict.fromkeys(e for e in (ids if isinstance(ids, list) else []) if isinstance(e, str)))
        entries = entries or [response.stem]
        listed = body.get("documents")
        for doc in listed if isinstance(listed, list) else []:
            if not isinstance(doc, dict) or not doc.get("document_id") or not doc.get("filename"):
                continue
            documents.setdefault(str(doc["document_id"]), doc)
            if len(entries) == 1:
                links.add((entries[0], str(doc["document_id"])))
            else:
                multi.append((response.name, entries, str(doc["document_id"])))
    return documents, links


def person_patterns(con: sqlite3.Connection) -> tuple["re.Pattern[str]", dict[str, str], str]:
    """Return (id pattern, known ids by case-folded form, note for the summary) from the person table."""
    try:
        ids = [str(r[0]) for r in con.execute("SELECT person_id FROM person WHERE person_id IS NOT NULL")]
    except sqlite3.Error:
        ids = []
    if not ids:
        return PERSON_ID_RE, {}, f"{PERSON_ID_RE.pattern}  (default: person table is empty)"
    known = {pid.casefold(): pid for pid in ids}
    pattern = person_id_pattern(ids)
    if pattern is None:
        return PERSON_ID_RE, known, (f"{PERSON_ID_RE.pattern}  (default: WARNING no common shape in "
                                     f"{len(ids)} person ids, e.g. {ids[0]!r})")
    return pattern, known, f"{pattern.pattern}  (from {len(ids)} person ids, case ignored)"


def load(con: sqlite3.Connection, pbc: pathlib.Path) -> dict:
    """Parse the whole cache into the database; safe to run again."""
    report: dict = {}
    documents, links = scan_cache(pbc, report)
    pattern, known, pattern_note = person_patterns(con)
    before = {r[0]: (r[1], r[2]) for r in con.execute("SELECT document_id, content_sha, parsed FROM document")}
    doc_rows, field_rows, missing, suspects, replace, kept = [], [], [], [], [], []
    skipped: collections.Counter[str] = collections.Counter()
    kept_person = 0
    texts: dict[str, str] = {}
    for document_id, meta in documents.items():
        filename = str(meta["filename"])
        kind = kind_of(filename)
        path = pbc / DOCS_DIR / f"{document_id}{DOC_FILE_SEP}{filename}"
        sha, rows, parsed = None, [], 0
        if path.is_file():
            data = path.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            info: dict = {}
            fields = parse_bytes(data, meta.get("content_type"), filename, pattern, info)
            rows = expand(document_id, fields, pattern, known)
            parsed = 1 if rows else 0
            skipped[kind] += info.get("skipped_digit", 0)
            kept_person += info.get("kept_person", 0)
            if info.get("form") != "binary":
                texts[document_id] = decode(data)
            if rows and suspect(fields):
                parsed = 0
                suspects.append(filename)
        else:
            missing.append(path.name)
        # No rows from this parser and the same file as last run: fields another step stored
        # (for example an extraction of a PDF) and its parsed flag are left as they are.
        old = before.get(document_id)
        if not rows and old is not None and old[0] == sha and sha is not None:
            parsed = old[1]
            if parsed:
                kept.append(filename)
        else:
            replace.append(document_id)
        field_rows.extend(rows)
        doc_rows.append((document_id, kind, filename, meta.get("content_type"),
                         str(path) if path.is_file() else None, sha, parsed))
    # Documents from a response that names several entries: link only to an entry named in the
    # document itself; the rest are reported, not guessed.
    ambiguous = []
    for response, entries, document_id in report["multi"]:
        haystack = str(documents[document_id]["filename"]) + "\n" + texts.get(document_id, "")
        named = [e for e in entries if e in haystack]
        links.update((e, document_id) for e in named)
        if not named:
            ambiguous.append(f"{documents[document_id]['filename']} ({response})")
    stale = [r[0] for r in con.execute("SELECT filename, document_id FROM document ORDER BY filename")
             if r[1] not in documents]
    with con:
        con.executemany("DELETE FROM doc_field WHERE document_id = ?", [(d,) for d in replace])
        con.executemany("INSERT OR REPLACE INTO document (document_id, kind, filename, content_type, path, "
                        "content_sha, parsed) VALUES (?,?,?,?,?,?,?)", doc_rows)
        con.executemany("INSERT OR IGNORE INTO entry_document (entry_number, document_id) VALUES (?,?)",
                        sorted(links))
        con.executemany("INSERT INTO doc_field (document_id, section, row_index, label, value, person_id) "
                        "VALUES (?,?,?,?,?,?)", field_rows)
    return {"documents": len(doc_rows), "links": len(links), "fields": len(field_rows), "missing": missing,
            "suspect": suspects, "unreadable": report["unreadable"], "ambiguous": ambiguous,
            "multi_responses": sorted({m[0] for m in report["multi"]}), "stale": stale, "kept": kept,
            "skipped_digit": dict(skipped), "kept_person": kept_person, "person_id_pattern": pattern_note}


def summary(con: sqlite3.Connection, stats: dict) -> str:
    """Build the printed summary from the database."""
    lines = [f"documents {stats['documents']}  entry links {stats['links']}  fields {stats['fields']}"]
    by = dict(con.execute("SELECT parsed, COUNT(*) FROM document GROUP BY parsed").fetchall())
    model = sum(n for k, n in by.items() if k not in (0, 1))      # parsed = 2: transcribed by the model
    lines.append(f"parsed {by.get(1, 0)}  extracted by model {model}  unparsed {by.get(0, 0)}")
    lines.append(f"person id pattern: {stats.get('person_id_pattern', PERSON_ID_RE.pattern)}")
    with_id = con.execute("SELECT COUNT(*) FROM doc_field WHERE person_id IS NOT NULL").fetchone()[0]
    if stats["fields"] and not with_id:
        lines.append("WARNING: no field holds a person id: check the pattern above against the documents")
    lines.append("\nby content type:   type  docs  parsed")
    for r in con.execute("SELECT COALESCE(content_type,'?'), COUNT(*), SUM(parsed) FROM document GROUP BY 1 ORDER BY 2 DESC"):
        lines.append(f"  {r[0]:<28}{r[1]:>5}{r[2]:>6}")
    lines.append("\nby kind:   kind  docs  parsed  fields  with person id  unlabelled-text %  skipped elements with a digit")
    query = ("SELECT d.kind, COUNT(DISTINCT d.document_id), COUNT(DISTINCT CASE WHEN d.parsed THEN d.document_id END), "
             "COUNT(f.id), COUNT(f.person_id), SUM(CASE WHEN f.label = ? THEN 1 ELSE 0 END) "
             "FROM document d LEFT JOIN doc_field f USING (document_id) GROUP BY d.kind ORDER BY d.kind")
    skipped = stats.get("skipped_digit", {})
    kinds = 0
    for r in con.execute(query, (TEXT_LABEL,)):
        kinds += 1
        share = f"{100 * (r[5] or 0) / r[3]:.0f}%" if r[3] else "-"
        lines.append(f"  {r[0]:<28}{r[1]:>5}{r[2]:>6}{r[3]:>8}{r[4]:>8}{share:>8}{skipped.get(r[0], 0):>8}")
    total = con.execute("SELECT COUNT(*) FROM document").fetchone()[0]
    if total > 1 and kinds > total * KIND_WARN_SHARE:
        lines.append(f"WARNING: {kinds} kinds for {total} documents: the kind is not being read from the "
                     "filenames (see KIND_RE)")
    if stats.get("kept_person"):
        lines.append(f"\nskipped elements kept because they name a person: {stats['kept_person']}")
    lines.append(f"\ntop {TOP_LABELS} labels:   label  fields  documents")
    for r in con.execute("SELECT label, COUNT(*), COUNT(DISTINCT document_id) FROM doc_field GROUP BY label "
                         "ORDER BY 2 DESC, 1 LIMIT ?", (TOP_LABELS,)):
        lines.append(f"  {r[0]:<44}{r[1]:>6}{r[2]:>6}")
    unparsed = [r[0] for r in con.execute("SELECT filename FROM document WHERE parsed = 0 ORDER BY filename")]
    if unparsed:
        lines.append("\nunparsed (awaiting extraction): " + ", ".join(unparsed))
    notes = (
        ("missing", "listed but file not in cache"),
        ("suspect", "WARNING parsed as text but only empty values or over-long labels (marked unparsed, fields kept)"),
        ("unreadable", "WARNING response files that could not be read (their documents are not loaded)"),
        ("multi_responses", "responses naming several entries (documents linked only to an entry they name)"),
        ("ambiguous", "WARNING documents NOT linked to an entry (response names several, document names none)"),
        ("stale", "WARNING in the database but in no cached response (rows left as they are)"),
        ("kept", "fields from another step left untouched (file unchanged, nothing parsed here)"),
    )
    for key, text in notes:
        if stats.get(key):
            lines.append(f"\n{text}: {len(stats[key])}: " + ", ".join(stats[key]))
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
