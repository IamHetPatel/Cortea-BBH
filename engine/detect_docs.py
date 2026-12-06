"""Document rules: read parsed documents, write evidence, slot claims, vetoes and role records.

Implements docs/33_engine_confidence.md sections 4 and 5 on the `doc_field` table.
Run: python3 -m engine.detect_docs <dataset>      (idempotent, no network, stdlib only)
Run it after the free-data detectors and again after every new batch of documents.

Two passes:
  1. Person facts create hypotheses (person x act x party of the entry the document belongs to):
       A  non-routine act    S1   a field that is usually blank names a person; a control-bypass word
       B  self-dealing       S3   one person holds two roles that controls separate (+S1 when one is non-routine)
       C  identity collision S2   an account, address or name appears in two contexts that should be unrelated
  2. For every hypothesis that has held entries where its person appears:
       D  contradictions     S3   amounts, dates, logs, quantities, peers
       E  vetoes, then S4    innocence_checked only when every check could run and none applies
       F  role records       every other person named on those entries
       G  citations          S5   entry/document pairs that carry the S1..S3 evidence
Every rule prints what it could not evaluate. `verify_claim` re-checks any slot claim against doc_field.
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import re
import sqlite3
import sys
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from engine import acts, db, evidence as ev, load

# =====================================================================================
# CONFIG: every label, word, threshold and weight the rules rely on. Labels are compared
# lower-cased with whitespace collapsed. Edit these lists for a new document format;
# a rule whose labels are absent prints a "could not evaluate" count instead of failing.
# Nothing below this block names a company, a person, a supplier, an amount or an entry.
# =====================================================================================
CONFIG: Dict[str, object] = {
    # ---- values that mean "nothing here"
    # ---- label aliases: another document generator may word a field differently. Every label is mapped to
    # the canonical name the rules use (the key) when it matches one of these anchored patterns (lower-cased,
    # whitespace collapsed). Evidence keeps the label as written, so citations are unchanged.
    "label_aliases": {
        "changed by": [r"(changed|modified|edited|updated|amended|altered|changed\s+by\s+user) by"],
        "approval recorded by": [r"approval (recorded|entered|logged|keyed|captured) by"],
        "approved by": [r"(authori[sz]ed|sanctioned) by", r"approver"],
        "prepared by": [r"(created|drafted) by"],
        "requested by": [r"(ordered|requisitioned) by"],
        "accepted by": [r"(received|goods received|signed for|receipted) by"],
        "stores log entry": [r"(stores|warehouse|inventory|stock|receiving) log( entry| reference| ref)?"],
        "first payment": [r"(initial|first) (payment|paid entry|payment entry|disbursement)( entry)?"],
        "payee name as keyed": [r"payee( name)?( as entered)?"],
        "address as keyed": [r"payee address( as entered)?"],
        "account holder": [r"(account )?holder( name)?", r"name of (the )?(account )?holder"],
        "holder address": [r"(account )?holder'?s? address", r"address of (the )?(account )?holder"],
        "home address": [r"(residential|private|personal|home) address"],
        "paid to account": [r"(paid to|salary|net pay paid to) account( no\.?| number)?"],
        "reimbursed to account": [r"reimburse(d|ment) (to )?account( no\.?| number)?"],
        "beneficiary account": [r"(payee|recipient|creditor) account( no\.?| number)?"],
        "claimed": [r"(amount )?claimed( amount)?", r"claim amount"],
        "total": [r"(receipt |grand )?total( amount| paid)?", r"amount paid"],
        "person id": [r"(employee|staff|personnel|worker) id"],
        "record": [r"(object|record id|changed record|entity changed)"],
        "journal entry": [r"(ledger entry|gl entry|entry number|journal entry no\.?)"],
    },
    # ... then, for labels still unknown, concepts by key words (any order, prefix match), most specific first:
    # (canonical, word groups that must all match one of their prefixes, label must end in " by", words that veto)
    "label_concepts": [
        ("approval recorded by", [["approv"], ["record", "key", "enter", "log", "captur"]], True, []),
        ("changed by", [["chang", "modif", "edit", "updat", "amend", "alter", "made"]], True, []),
        ("requested by", [["request", "order", "raised", "requisition"]], True, []),
        ("accepted by", [["accept", "receiv"]], True, []),
        ("approved by", [["approv", "authori", "sanction"]], True, []),
        ("prepared by", [["prepar", "creat", "draft", "input", "enter"]], True, []),
        ("first payment", [["first", "initial"], ["payment", "paid", "used", "disburs"]], False, ["date", "on"]),
        ("holder address", [["address"], ["holder", "account"]], False, []),
        ("home address", [["address"], ["home", "residen", "private", "personal"]], False, []),
        ("address as keyed", [["address"], ["keyed", "payee", "entered"]], False, []),
        ("payee name as keyed", [["name"], ["keyed", "payee", "entered"]], False, []),
        ("account holder", [["account", "holder"], ["holder", "name"]], False, ["number", "no", "type"]),
        ("reimbursed to account", [["account"], ["reimburs", "refund", "expense"]], False, []),
        ("paid to account", [["account"], ["pay", "paid", "salary", "net"]], False, ["payer"]),
        ("beneficiary account", [["account"], ["beneficiar", "payee", "recipient", "creditor", "credit"]], False, []),
        ("stores log entry", [["store", "warehouse", "stock", "inventory", "receiving"], ["log"]], False, []),
        ("claimed", [["claim", "line"], ["amount", "value"]], False, ["total"]),
        ("total due", [["amount", "balance"], ["due", "paid"]], False, []),
        ("person id", [["person", "employee", "staff", "personnel", "worker"], ["id", "number", "no"]], False, []),
        ("record", [["record", "object"]], False, ["type", "id", "date"]),
    ],
    "placeholders": ["", "-", "none recorded", "none", "n/a", "not applicable", "not recorded"],
    # any other wording of "nothing here" in a short value: dashes, nil, null, "not logged", "no entry"
    "placeholder_pattern": r"^(?:[-–—.]+|nil|null|n\.?a\.?|none(?: \w+)?|not \w+|no \w+)$",
    # ---- rule A: rare actor
    "rare_min_docs": 5,             # fewer documents of a kind carrying the label: not enough to judge
    "rare_max_person_share": 0.4,   # the label names a person in at most this share of them ...
    "rare_min_blank_share": 0.5,    # ... and is blank in at least this share
    # Once a field was judged rare and produced act evidence, it stays rare unless it turns routine. The held
    # documents are not a random sample: we request the suspicious entries, so every fetch that confirms a pattern
    # (e.g. one clerk creating ghost employees) raises the share and would otherwise erase the pattern's later rows.
    "rare_sticky": True,
    "routine_min_docs": 2,          # a label that names a person in >= routine_share of >= this many documents
    "routine_share": 0.8,           # is a routine field (never an S1 act, clears a role record)
    "bypass_words": ["override", "overridden", "overrode", "manual", "manually", "bypass", "bypassed",
                     "outside workflow", "forced", "unlocked"],
    "bypass_value_max_len": 40,     # a longer value is prose (mail body), not a status
    # in a VALUE only these count: "manual" there is usually a payment method ("manual cheque"), not a bypass
    "value_bypass_words": ["override", "overridden", "overrode", "bypass", "bypassed", "outside workflow",
                           "forced", "unlocked"],
    "actor_label_suffixes": [" by"],              # "... by" fields name who did something
    "subject_labels": ["person id"],              # top-level field naming the person a document is about
    "row_subject_labels": ["record"],             # log-row cell naming the record that was changed
    "own_entry_labels": ["journal entry", "adjustment journal", "first payment"],  # entry a document is about
    "label_stop_tokens": ["by", "on", "of", "the", "to", "for", "and", "as", "in", "that"],
    # ---- rule B: roles that controls keep apart (label -> role, then rules over roles)
    "role_labels": {
        "prepare": ["prepared by"],
        "approve": ["approved by"],
        "record_approval": ["approval recorded by"],
        "request": ["requested by"],
        "accept": ["accepted by"],
        "log": ["logged by"],
        "setup_payee": ["account entered on that payment by", "beneficiary account keyed manually by"],
        "change": ["changed by"],
        "onboard": ["supplier onboarded by", "onboarded by"],
        "count": ["counted by"],
    },
    # all: roles one person must hold; unless_other: an independent person in this role cancels the rule;
    # s1_roles: holding one of these non-routine roles also claims S1; scope "document" = same document only.
    "separated_roles": [
        {"name": "prepared_and_approved", "all": ["prepare", "approve"], "s1_roles": ["record_approval"]},
        {"name": "requested_and_accepted", "all": ["request", "accept"], "unless_other": "log",
         "s1_roles": ["accept"], "needs_log": True},
        {"name": "setup_payee_and_approved", "all": ["setup_payee", "approve"], "s1_roles": ["setup_payee"]},
        # keying a beneficiary's bank details and preparing the payment to it are kept apart in any payment control
        {"name": "setup_payee_and_prepared", "all": ["setup_payee", "prepare"], "s1_roles": ["setup_payee"]},
        {"name": "prepared_and_recorded_approval", "all": ["prepare", "record_approval"]},
        {"name": "onboarded_and_approved", "all": ["onboard", "approve"]},
        {"name": "onboarded_and_accepted", "all": ["onboard", "accept"]},
        {"name": "counted_and_approved", "all": ["count", "approve"]},
        {"name": "subject_and_approved", "all": ["subject", "approve"], "s1_roles": ["approve"],
         "scope": "document"},
    ],
    # ---- rule C: identity collisions
    "person_account_labels": ["payroll account", "expense reimbursement account", "paid to account",
                              "reimbursed to account", "new account", "old account"],
    "party_account_labels": ["beneficiary account", "remittance account", "bank account", "payer account",
                             "new remittance account"],
    "master_account_labels": ["remittance account", "bank account", "new remittance account"],
    "paid_account_labels": ["beneficiary account", "payer account"],
    "descriptor_account_labels": ["account"],     # a record describing one account: id, holder, address
    "holder_name_labels": ["account holder", "payee name as keyed"],
    "holder_address_labels": ["holder address", "address as keyed"],
    "first_payment_labels": ["first payment"],    # entry number whose type tells what the account is for
    "row_entry_labels": ["journal entry"],        # statement row: the entry a movement belongs to
    "party_name_labels": ["beneficiary name", "supplier", "payer", "customer", "name", "entity"],
    "party_address_labels": ["registered address", "invoicing address", "billing address", "delivery address",
                             "ship to", "ship-to address", "shipping address", "deliver to", "delivered to"],
    "home_address_labels": ["home address"],
    "household_address_labels": ["address"],      # inside a household section of a person's own file
    "household_section_words": ["emergency", "household", "contact", "family", "kin", "spouse", "partner",
                                "relative", "dependant", "dependent"],   # a "Work location" address is not home
    "shared_address_max_staff": 2,  # an address on the files of more staff (office, PO box) proves nothing
    "company_suffixes": ["ltd", "limited", "inc", "incorporated", "llc", "co", "company", "corp", "corporation",
                         "plc", "gmbh", "ag", "kg", "sa", "bv", "nv", "lp", "llp", "pty", "srl", "oy", "ab"],
    "contact_name_labels": ["contact"],
    "owner_section_words": ["director", "officer", "member", "shareholder", "owner", "partner", "manager",
                            "beneficial", "signator"],
    "owner_name_labels": ["name"],
    "address_abbreviations": {"st": "street", "rd": "road", "ave": "avenue", "av": "avenue", "ln": "lane",
                              "dr": "drive", "blvd": "boulevard", "sq": "square", "pl": "place", "ct": "court",
                              "apt": "apartment", "ste": "suite", "hwy": "highway"},
    # ---- rule D: contradictions
    "amount_tolerance": 0.005,
    "equal_amount_groups": [["order total", "total due", "invoice amount"]],   # same figure within one entry
    "ledger_amount_labels": ["invoice amount", "total claimed"],               # must equal the entry amount
    "claim_line_labels": ["claimed"],
    "receipt_total_labels": ["total", "total due"],
    "ship_date_labels": ["shipped on"],           # later than the posting date and in a later month
    # invoiced_not_shipped_reversed: a goods sale with no shipment on file that the ledger later reverses
    "order_type_labels": ["order type"],
    "goods_order_values": ["goods"],
    "accept_labels": ["accepted by"],
    "log_labels": ["stores log entry", "logged by"],
    "log_exempt_labels": ["category", "order type"],   # a field saying nothing physical was delivered
    "log_exempt_values": ["services", "service"],
    "book_quantity_labels": ["book quantity"],
    "counted_quantity_labels": ["counted quantity"],
    "peer_min_entries": 5,          # held entries of one entry type needed before comparing with peers
    "peer_share": 0.8,              # a document kind or field held by this share of the peers
    "systematic_min_evaluated": 4,  # a contradiction rule firing on more than systematic_share of at least
    "systematic_share": 0.5,        # this many entries is a format artefact: suppressed and printed
    # rules that also need an independent ledger fact (a later reversal of the same amount) cannot fire on every
    # entry because of a label mismatch; and the held entries were requested because they look suspicious
    "systematic_exempt": ["invoiced_not_shipped_reversed"],
    "date_formats": ["%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%B %d, %Y", "%b %d, %Y", "%Y/%m/%d"],
    # ---- rule E: vetoes
    "reversal_kind_words": ["adjust", "refund", "void", "revers", "credit_note"],   # in entry.memo_kind
    # claim lines that need no receipt by policy (per diem, allowances): left out of the claim-vs-receipts check
    "allowance_words": ["allowance", "per diem", "per-diem", "no receipt", "mileage"],
    "claim_shortfall_share": 0.01,  # claimed minus receipted must exceed this share of the claim (and the tolerance)
    # ---- incentives: a payout that exists only because of sales that were later credited or shipped late
    "target_labels": ["target"],
    "booked_labels": ["booked"],
    "payout_labels": ["payout"],
    "credited_after_labels": ["credited after the period"],
    "clawback_labels": ["clawback due"],
    "receipt_number_labels": ["receipt no.", "receipt no", "receipt number", "receipt"],
    # ---- pay after the leave date in the personnel file (documented severance or rehire excluded)
    "leave_date_labels": ["leave date", "termination date", "left on", "employment end date", "end of employment"],
    "documented_late_pay_words": ["sever", "final pay", "settlement", "rehire", "re-hire", "notice pay", "garden leave"],
    "late_pay_grace_days": 35,      # one pay period after leaving is normal (final pay)
    "later_adjustment_labels": ["later adjustment", "later adjustments"],
    # veto_paid_supplier_own_account: a manual payment that settles a real invoice into the supplier's own account
    "own_account_holder_labels": ["account holder"],
    "setup_source_labels": ["set up from"],
    "master_source_words": ["supplier master", "vendor master", "customer master"],
    "invoice_kinds": ["ap_invoice"],
    "payment_kinds": ["wire"],              # entry.memo_kind of the manual payments this veto may clear
    "approval_label_words": ["approv"],           # an S1 field about approving
    "shown_labels": ["shown to the approver"],
    "flag_words": ["duplicate", "override", "overridden", "flag", "flagged", "warning", "exception",
                   "mismatch", "manual"],
    "change_request_labels": ["request"],
    "change_new_account_labels": ["new account"],
    "message_from_labels": ["from"],
    # ---- rule F: which access-right words make an appearance "their job"
    "role_right_words": {
        "prepare": ["enter", "post", "run", "submit"],
        "accept": ["accept"],
        "log": ["accept"],
        "setup_payee": ["bank details", "supplier master"],
        "record_approval": ["outside workflow"],
        "change": ["edit", "maintain", "register", "change", "override"],
    },
}

# Weights in decibans, only from the scale weak 3 / medium 5 / strong 7. kind -> (weight, default slot).
KINDS: Dict[str, Tuple[float, str]] = {
    "control_bypass": (7, "S1"),            # a bypass word and the person who did it, on one document
    "rare_actor": (5, "S1"),                # a field that is usually blank names this person
    "logged_bypass": (7, "S1"),             # the same in a change-log row
    "logged_act": (5, "S1"),
    "logged_self_service": (3, "none"),     # a person changing their own record
    "accepted_without_log": (5, "S1"),
    "sod": (5, "S3"),                       # segregation of duties: sod_<rule name>
    "sod_actor": (5, "S1"),                 # sod_actor_<rule name>, same group as its sod row
    "sod_weak": (3, "none"),
    "shared_account": (7, "S2"),
    "shared_account_household": (3, "none"),  # two staff at one home address share an account: a household
    "address_shared_by_staff": (3, "none"),   # the address is on the files of several staff: needs corroboration
    "account_holder_is_staff": (7, "S2"),
    "address_is_staff": (7, "S2"),
    "owner_is_staff": (7, "S2"),
    "owner_name_only": (3, "none"),         # exact full name, no address: needs corroboration
    "owner_is_staff_contact": (3, "none"),
    "benefit_link": (3, "none"),            # on the actor: the other side belongs to another person
    "actor_link": (3, "none"),              # on the beneficiary: someone else did the act
    "paid_account_not_master": (7, "S3"),
    "account_shared_between_staff": (5, "S3"),   # one payroll account, two employees at different addresses
    "account_holder_not_counterparty": (5, "S3"),  # account paid for a counterparty is held by someone else
    "diverted_to_other_holder": (7, "S2"),     # the person switched a counterparty's account to someone else's
    "impersonated_approval": (7, "S1"),        # recorded an approval under another person's identity
    "impersonated_by_other": (-7, "none"),     # on the person whose identity was used: exculpating
    "claimed_above_receipts": (7, "S1"),       # the claimant's claim exceeds its receipts (allowances left out)
    "reimbursed_to_claimant": (5, "S2"),       # ... and the claimant was paid for it
    "claim_exceeds_receipts": (5, "S3"),
    "incentive_payout_link": (7, "S2"),        # the rep's payout exists only because of the contested sales
    "account_shared_by_counterparties": (5, "S3"),  # one bank account paid for two different counterparties
    "account_switched_and_restored": (5, "S3"),     # a counterparty's account changed and later changed back
    "paid_after_leave": (5, "S3"),                  # paid more than a period after the leave date on file
    "credited_after_payout": (5, "S3"),        # sales credited after the period, payout kept, no clawback
    "receipt_reused": (5, "S3"),               # one receipt backs claims on two entries
    "claimed_with_reused_receipt": (5, "S1"),  # the claimant of such a claim
    "account_holder_differs": (5, "S3"),
    "amount_mismatch": (5, "S3"),
    "ledger_amount_mismatch": (5, "S3"),
    "receipt_total_mismatch": (5, "S3"),
    "shipped_after_posting": (5, "S3"),
    "invoiced_not_shipped_reversed": (5, "S3"),   # billed goods never shipped, sale reversed later
    "stores_log_empty": (5, "S3"),
    "quantity_mismatch": (3, "S3"),
    "missing_peer_record": (3, "S3"),
    "innocence_pending": (0, "none"),       # bookkeeping: which veto check is waiting for which document
}
VETO_KINDS = ("veto_interest_declared", "veto_duplicate_reversed", "veto_delegation_covers",
              "veto_flag_not_shown", "veto_documented_bank_change", "veto_paid_supplier_own_account")
DOC_SLOTS = ("S1", "S2", "S3")
# =====================================================================================


def cfg_list(key: str) -> List[str]:
    return list(CONFIG[key])  # type: ignore[arg-type]


def norm(text: Optional[str]) -> str:
    """Lower-case with whitespace collapsed: how labels and status values are compared."""
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def norm_name(text: Optional[str]) -> str:
    """A person or company name for exact comparison: letters and digits only, single spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())).strip()


def norm_account(text: Optional[str]) -> str:
    """An account id for comparison: upper-case letters and digits only."""
    return re.sub(r"[^A-Z0-9]+", "", (text or "").upper())


def norm_address(text: Optional[str]) -> str:
    """A postal address for comparison: punctuation dropped, common abbreviations expanded."""
    abbreviations: Dict[str, str] = CONFIG["address_abbreviations"]  # type: ignore[assignment]
    tokens = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split()
    return " ".join(abbreviations.get(t, t) for t in tokens)


def is_blank(value: Optional[str]) -> bool:
    text = norm(value)
    return text in CONFIG["placeholders"] or bool(re.match(str(CONFIG["placeholder_pattern"]), text))  # type: ignore[operator]


_ALIAS_CACHE: Dict[str, str] = {}
_KNOWN: Set[str] = set()


def _known_labels() -> Set[str]:
    """Every label some rule names in CONFIG: such a label is used as written and never remapped."""
    known: Set[str] = set()

    def walk(value: object) -> None:
        if isinstance(value, str):
            known.add(norm(value))
        elif isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v)
    for key, value in CONFIG.items():
        if key.endswith("_labels") or key in ("role_labels", "equal_amount_groups", "own_entry_labels"):
            walk(value)
    return known


def canonical_label(label: Optional[str]) -> str:
    """The label as the rules know it: lower-cased, whitespace collapsed; a label no rule names is then mapped
    through label_aliases (anchored patterns), else through label_concepts (key words, any order)."""
    text = norm(label)
    if text in _ALIAS_CACHE:
        return _ALIAS_CACHE[text]
    if "" not in _ALIAS_CACHE:
        _ALIAS_CACHE[""] = ""
        _KNOWN.update(_known_labels())
    result = text
    if text not in _KNOWN:
        aliases: Dict[str, List[str]] = CONFIG["label_aliases"]  # type: ignore[assignment]
        result = next((canon for canon, patterns in aliases.items() if any(re.fullmatch(p, text) for p in patterns)),
                      "")
        if not result:
            words = re.findall(r"[a-z0-9]+", text)
            for canon, groups, by_suffix, veto in CONFIG["label_concepts"]:  # type: ignore[union-attr]
                if by_suffix != text.endswith(" by"):   # an actor label maps only to an actor concept
                    continue
                if any(w == v for w in words for v in veto):
                    continue
                if all(any(w.startswith(tuple(g)) for w in words) for g in groups):
                    result = canon
                    break
            else:
                result = text
    _ALIAS_CACHE[text] = result
    return result


def norm_company(text: Optional[str]) -> str:
    """A company name without its legal-form suffixes: 'Acme Ltd.' and 'ACME Limited' compare equal."""
    suffixes = set(cfg_list("company_suffixes"))
    tokens = norm_name(text).split()
    while len(tokens) > 1 and tokens[-1] in suffixes:
        tokens.pop()
    return " ".join(tokens)


def has_word(text: str, words: Iterable[str]) -> Optional[str]:
    """The first of `words` that occurs in `text` as a whole word or phrase."""
    for word in words:
        if re.search(r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", text):
            return word
    return None


def to_money(value: Optional[str]) -> Optional[float]:
    """A money or quantity cell as a number: 'USD 1,234.50', '(12.00)', '268 kg'. None when unreadable."""
    text = (value or "").strip()
    match = re.search(r"-?\(?\d[\d,.\s]*\)?", text)
    if not match or is_blank(text):
        return None
    raw = match.group(0)
    negative = raw.startswith("-") or (raw.startswith("(") and raw.rstrip().endswith(")")) or \
        text[:match.start()].rstrip().endswith("-")
    digits = re.sub(r"[^\d.,]", "", raw)
    if "," in digits and "." in digits:
        digits = digits.replace(",", "") if digits.rfind(".") > digits.rfind(",") else \
            digits.replace(".", "").replace(",", ".")
    elif "," in digits:
        digits = digits.replace(",", ".") if re.search(r",\d{1,2}$", digits) else digits.replace(",", "")
    try:
        number = float(digits)
    except ValueError:
        return None
    return -number if negative else number


def to_date(value: Optional[str]) -> Optional[datetime.date]:
    """A date cell in any configured format; a trailing time is ignored. None when unreadable."""
    text = (value or "").strip()
    for candidate in (text, text.split(" ")[0], text.split("T")[0]):
        for fmt in cfg_list("date_formats"):
            try:
                return datetime.datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return None


def label_tokens(label: str) -> Set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", norm(label)) if t not in CONFIG["label_stop_tokens"]}  # type: ignore[operator]


class Field(NamedTuple):
    id: int
    document_id: str
    section: str
    row_index: Optional[int]
    label: str
    value: str
    person_id: Optional[str]

    @property
    def nl(self) -> str:
        return canonical_label(self.label)


class Doc:
    """One held document with its parsed fields and the entries it is linked to."""

    def __init__(self, document_id: str, kind: str, parsed: int) -> None:
        self.id, self.kind, self.parsed = document_id, kind, parsed
        self.fields: List[Field] = []
        self.entries: List[str] = []

    def top(self, labels: Iterable[str]) -> List[Field]:
        """Label/value pairs outside tables whose label is one of `labels`."""
        wanted = set(labels)
        return [f for f in self.fields if f.row_index is None and f.nl in wanted]

    def any(self, labels: Iterable[str]) -> List[Field]:
        wanted = set(labels)
        return [f for f in self.fields if f.nl in wanted]

    def rows(self) -> Dict[Tuple[str, int], List[Field]]:
        out: Dict[Tuple[str, int], List[Field]] = {}
        for f in self.fields:
            if f.row_index is not None:
                out.setdefault((f.section, f.row_index), []).append(f)
        return out


class Act(NamedTuple):
    """A non-routine act by a person, read from one field."""
    person: str
    doc: Doc
    field: Field
    kind: str
    note: str
    row_ref: Optional[str]      # entry number named in the same log row, when there is one
    signature: str              # distinguishes two log rows by the same person


class Fact(NamedTuple):
    """A contradiction about one entry: attached in pass 2 to every hypothesis whose person is on the entry."""
    entry: str
    kind: str
    group: str
    doc: Optional[Doc]
    field: Optional[Field]
    note: str
    slot: str = "S3"


class Engine:
    """Loads the documents once, runs the rules, keeps the counters the CLI prints."""

    def __init__(self, con: sqlite3.Connection) -> None:
        con.row_factory = sqlite3.Row          # acts.act_and_party reads columns by name
        self.con = con
        self.fired: collections.Counter = collections.Counter()        # evidence kind -> rows (new or kept)
        self.new_rows = 0
        self.skipped: collections.Counter = collections.Counter()      # what a rule could not evaluate
        self.examples: Dict[str, List[str]] = collections.defaultdict(list)
        self.touched: Set[int] = set()
        self.vetoes: List[Tuple[int, str, str]] = []
        self.pending: List[Tuple[int, str]] = []
        self.stale: List[Tuple[int, str]] = []         # S4 written by an earlier run, a check can no longer run
        self.role_counts: collections.Counter = collections.Counter()
        self.pid_re = load.person_id_pattern(con)
        self.persons = {r[0]: (r[1], r[2]) for r in con.execute("SELECT person_id, name, role FROM person")}
        self.names: Dict[str, List[str]] = collections.defaultdict(list)
        for pid, (name, _role) in self.persons.items():
            self.names[norm_name(name)].append(pid)
        self.docs: Dict[str, Doc] = {r[0]: Doc(r[0], r[1], r[2]) for r in con.execute(
            "SELECT document_id, kind, parsed FROM document")}
        for r in con.execute("SELECT id, document_id, section, row_index, label, value, person_id"
                             " FROM doc_field ORDER BY id"):
            if r[1] in self.docs:
                self.docs[r[1]].fields.append(Field(r[0], r[1], r[2] or "", r[3], r[4] or "", r[5] or "", r[6]))
        self.entry_docs: Dict[str, List[Doc]] = collections.defaultdict(list)
        for r in con.execute("SELECT entry_number, document_id FROM entry_document ORDER BY 1, 2"):
            if r[1] in self.docs:
                self.docs[r[1]].entries.append(r[0])
                self.entry_docs[r[0]].append(self.docs[r[1]])
        self._entries: Dict[str, Optional[sqlite3.Row]] = {}
        self._act_party: Dict[str, Tuple[str, str]] = {}
        self.stats = self._field_stats()
        self.ever_rare = self._ever_rare() if CONFIG.get("rare_sticky") else set()
        self.acts_on: Dict[str, Dict[str, List[Act]]] = collections.defaultdict(lambda: collections.defaultdict(list))
        self.s2_on: Dict[str, Dict[str, Tuple[int, str]]] = collections.defaultdict(dict)   # entry -> owner -> (hyp, what)
        self.facts: Dict[str, List[Fact]] = collections.defaultdict(list)
        self.sod_people: Dict[str, Set[str]] = collections.defaultdict(set)
        self.accounts_known: Set[str] = set()
        self._supplier_ids: Optional[Dict[str, Set[str]]] = None             # company name (no suffix) -> supplier ids
        self.impersonations: List[Tuple[Doc, str, List[str]]] = []          # (log document, actor, people named)
        self.raw_account: Dict[str, str] = {}                                  # normalised account -> as written
        self.addr_of: Dict[str, Set[str]] = collections.defaultdict(set)     # person -> home and household addresses
        self.staff_at: Dict[str, Set[str]] = collections.defaultdict(set)    # address -> staff whose file carries it

    # ------------------------------------------------------------------ small lookups
    def entry(self, number: str) -> Optional[sqlite3.Row]:
        if number not in self._entries:
            self._entries[number] = self.con.execute(
                "SELECT entry_number, posting_date, amount, preparer_id, approver_id, employee_id, party_name,"
                " party_id, ref, memo_kind, memo FROM entry WHERE entry_number = ?", (number,)).fetchone()
        return self._entries[number]

    def act_party(self, number: str) -> Tuple[str, str]:
        if number not in self._act_party:
            self._act_party[number] = acts.act_and_party(self.con, number)
        return self._act_party[number]

    def name(self, pid: str) -> str:
        return f"{self.persons[pid][0]} ({pid})" if pid in self.persons else pid

    def skip(self, what: str, example: str = "") -> None:
        self.skipped[what] += 1
        if example and len(self.examples[what]) < 3 and example not in self.examples[what]:
            self.examples[what].append(example)

    def targets(self, doc: Doc) -> List[str]:
        """Entries a document's facts are attached to: the linked entry it names, else one per act and party."""
        linked = set(doc.entries)
        own = sorted({f.value.strip() for f in doc.top(cfg_list("own_entry_labels")) if f.value.strip() in linked})
        if own:
            return own
        first: Dict[Tuple[str, str], str] = {}
        for number in sorted(linked):
            first.setdefault(self.act_party(number), number)
        return list(first.values())

    def subject(self, doc: Doc) -> Optional[str]:
        """The person a document is about (personnel file, payslip, claim form), when it names one."""
        for f in doc.top(cfg_list("subject_labels")):
            if f.person_id:
                return f.person_id
        return None

    def _field_stats(self) -> Dict[Tuple[str, str], Tuple[int, int, int]]:
        """(kind, label) -> (documents carrying the label, of which name a person, of which are blank)."""
        per_doc: Dict[Tuple[str, str, str], List[bool]] = {}
        for doc in self.docs.values():
            for f in doc.fields:
                state = per_doc.setdefault((doc.kind, f.nl, doc.id), [False, True])
                state[0] = state[0] or bool(f.person_id)
                state[1] = state[1] and is_blank(f.value)
        out: Dict[Tuple[str, str], List[int]] = {}
        for (kind, label, _doc), (person, blank) in per_doc.items():
            counts = out.setdefault((kind, label), [0, 0, 0])
            counts[0] += 1
            counts[1] += int(person)
            counts[2] += int(blank)
        return {k: (v[0], v[1], v[2]) for k, v in out.items()}

    def field_class(self, kind: str, label: str) -> str:
        """rare | routine | mixed | unjudged, from how often the label names a person in this document kind."""
        n, person, blank = self.stats.get((kind, label), (0, 0, 0))
        if n >= int(CONFIG["routine_min_docs"]) and person / n >= float(CONFIG["routine_share"]):  # type: ignore[arg-type]
            return "routine"
        if n < int(CONFIG["rare_min_docs"]):  # type: ignore[arg-type]
            return "unjudged"
        if person / n <= float(CONFIG["rare_max_person_share"]) and blank / n >= float(CONFIG["rare_min_blank_share"]):  # type: ignore[arg-type]
            return "rare"
        if (kind, label) in self.ever_rare:
            return "rare"      # judged rare before; the requested documents are a biased sample (rare_sticky)
        return "mixed"

    def _ever_rare(self) -> Set[Tuple[str, str]]:
        """(document kind, label) pairs that already produced rare-act evidence in an earlier run."""
        rows = self.con.execute(
            "SELECT DISTINCT d.kind, e.field_label FROM evidence e JOIN document d ON d.document_id = e.document_id"
            " WHERE e.kind IN ('rare_actor', 'logged_act') AND e.field_label IS NOT NULL")
        return {(r[0], canonical_label(r[1])) for r in rows}

    def is_actor_label(self, label: str) -> bool:
        return any(label.endswith(s) for s in cfg_list("actor_label_suffixes"))

    def is_entry_number(self, value: str) -> bool:
        text = value.strip()
        return bool(text) and " " not in text and len(text) < 40 and self.entry(text) is not None

    # ------------------------------------------------------------------ writing
    def emit(self, person: str, entry: str, kind: str, group: str, *, doc: Optional[Doc] = None,
             field: Optional[Field] = None, note: str = "", slot: Optional[str] = None,
             weight: Optional[float] = None, source: str = "doc", base: Optional[str] = None) -> int:
        """Append one evidence row on the (person, act, party) hypothesis of `entry`; returns the hypothesis id."""
        act, party = self.act_party(entry)
        hid = ev.get_or_create_hypothesis(self.con, person, act, party)
        default_weight, default_slot = KINDS[base or kind]
        new = ev.add_evidence(
            self.con, hid, kind, group, slot=slot or default_slot,
            weight_db=default_weight if weight is None else weight, entry_number=entry,
            document_id=doc.id if doc else None, field_label=field.label if field else None,
            field_value=field.value if field else None, source=source, note=note or None)
        self.fired[kind] += 1
        self.new_rows += int(new)
        self.touched.add(hid)
        return hid

    # ------------------------------------------------------------------ rule A
    def collect_acts(self) -> List[Act]:
        """Non-routine acts: usually-blank fields naming a person, bypass words with their actor, empty logs."""
        found: Dict[Tuple[str, str, str], Act] = {}
        bypass = cfg_list("bypass_words")
        subject_labels = set(cfg_list("subject_labels"))
        row_subjects = set(cfg_list("row_subject_labels"))

        def add(doc: Doc, f: Field, kind: str, note: str) -> None:
            row = doc.rows().get((f.section, f.row_index), []) if f.row_index is not None else []
            row_ref, signature = None, ""
            if row:
                row_ref = next((c.value.strip() for c in row if self.is_entry_number(c.value)), None)
                signature = hashlib.sha1("|".join(sorted(norm(c.value) for c in row if not is_blank(c.value)))
                                         .encode()).hexdigest()[:8]
                if any(c.nl in row_subjects and c.person_id == f.person_id for c in row):
                    kind, note = "logged_self_service", note + "; the person changed their own record"
                elif kind == "control_bypass":
                    kind = "logged_bypass"
                elif kind == "rare_actor":
                    kind = "logged_act"
            key = (doc.id, signature or f.nl, f.person_id or "")
            old = found.get(key)
            if old is None or KINDS[kind][0] > KINDS[old.kind][0]:
                found[key] = Act(f.person_id or "", doc, f, kind, note, row_ref, signature)

        for doc in self.docs.values():
            rows = doc.rows()
            for f in doc.fields:
                if f.person_id and f.nl not in subject_labels:
                    cls = self.field_class(doc.kind, f.nl)
                    n, person, blank = self.stats[(doc.kind, f.nl)]
                    word = has_word(f.nl, bypass)
                    actor = self.is_actor_label(f.nl)   # "... by": the field says who did something
                    if word and actor:   # explicit, so it fires however often it is seen: requested entries are not
                        add(doc, f, "control_bypass", f"the field label says '{word}' and names this person")
                    elif cls == "rare" and actor:   # a random sample, every held voucher may be an overridden one
                        add(doc, f, "rare_actor", f"'{f.label}' names a person in {person} of {n} {doc.kind}"
                                                  f" documents and is blank in {blank}")
                    elif word or cls == "rare":     # "Cc", "Manual journal reviewer": a name, not an act
                        self.skip("A: field names a person but its label does not say who acted (no actor"
                                  " suffix such as '... by'): not counted as an act", f"{doc.kind}: {f.label}")
                if f.person_id or len(f.value) > int(CONFIG["bypass_value_max_len"]):  # type: ignore[arg-type]
                    continue
                word = has_word(norm(f.value), cfg_list("value_bypass_words"))
                if not word:
                    continue
                if f.row_index is not None:
                    actors = [c for c in rows[(f.section, f.row_index)]
                              if c.person_id and self.is_actor_label(c.nl)]
                else:
                    actors = [c for c in doc.fields if c.row_index is None and c.person_id
                              and self.is_actor_label(c.nl) and label_tokens(c.label) & label_tokens(f.label)]
                if not actors:
                    self.skip("A: bypass value with no named actor on the same document",
                              f"{doc.kind} {doc.id}: {f.label} = {f.value}")
                for c in actors:
                    add(doc, c, "control_bypass", f"'{f.label}: {f.value}' and '{c.label}' names this person")
            self._accepted_without_log(doc, add)
            self._impersonated(doc, rows, add)
        for (kind, label), (n, person, blank) in sorted(self.stats.items()):
            if person and blank and n < int(CONFIG["rare_min_docs"]) and not has_word(label, bypass) \
                    and self.field_class(kind, label) == "unjudged":  # type: ignore[arg-type]
                self.skip("A: not enough documents to judge whether a field is usually blank",
                          f"{kind}: {label} ({person} of {n} name a person)")
        return list(found.values())

    def _impersonated(self, doc: Doc, rows: Dict[Tuple[str, int], List[Field]], add) -> None:
        """A log row where the actor recorded an approval that names somebody else ('approved as <other id>')."""
        words = cfg_list("approval_label_words")
        row_subjects = set(cfg_list("row_subject_labels"))
        for cells in rows.values():
            if not any(w in norm(c.value) or w in c.nl for c in cells for w in words):
                continue
            actors = [c for c in cells if c.person_id and self.is_actor_label(c.nl)]
            named = {c.person_id for c in cells if c.person_id and not self.is_actor_label(c.nl)
                     and c.nl not in row_subjects}
            for a in actors:
                others = sorted(named - {a.person_id})
                if others:
                    add(doc, a, "impersonated_approval",
                        f"'{a.label}' names this person, but the approval in the same row is recorded as"
                        f" {', '.join(self.name(o) for o in others)}")
                    self.impersonations.append((doc, a.person_id, others))

    def clear_impersonated(self) -> None:
        """The person whose identity was used for an approval gets an exculpating row on that entry's hypothesis."""
        for doc, actor, others in self.impersonations:
            for entry in self.targets(doc):
                act, party = self.act_party(entry)
                for other in others:
                    if self.con.execute("SELECT 1 FROM hypothesis WHERE person_id = ? AND act = ? AND party = ?",
                                        (other, act, party)).fetchone():
                        self.emit(other, entry, "impersonated_by_other", f"impersonated:{entry}:{actor}", doc=doc,
                                  note=f"the approval on {entry} was recorded by {self.name(actor)} under this"
                                       f" person's identity", source="free")

    def _accepted_without_log(self, doc: Doc, add) -> None:
        """Goods accepted by a named person while every log field on the document is blank."""
        accepted = [f for f in doc.any(cfg_list("accept_labels")) if f.person_id]
        if not accepted:
            return
        logs = doc.any(cfg_list("log_labels"))
        if not logs:
            self.skip("D: acceptance without any log field on the document", f"{doc.kind} {doc.id}")
            return
        if not all(is_blank(f.value) for f in logs):
            return
        exempt = [f for f in doc.any(cfg_list("log_exempt_labels")) if norm(f.value) in cfg_list("log_exempt_values")]
        if exempt:
            self.skip("D: empty log not counted, the document says no log is expected",
                      f"{doc.kind} {doc.id}: {exempt[0].label} = {exempt[0].value}")
            return
        for f in accepted:
            add(doc, f, "accepted_without_log", f"accepted while '{logs[0].label}' is '{logs[0].value}'")
        for entry in self.targets(doc):
            self.facts[entry].append(Fact(entry, "stores_log_empty", f"log:{doc.id}", doc, logs[0],
                                          f"accepted by {accepted[0].value} but no log entry"))

    def write_acts(self, found: Sequence[Act]) -> None:
        """Top-level acts first; a log row by the same person about the same entry joins that event's group."""
        groups: Dict[Tuple[str, str], Tuple[float, str]] = {}
        for a in sorted((a for a in found if a.field.row_index is None), key=lambda a: (a.doc.id, a.field.id)):
            for entry in self.targets(a.doc):
                group = f"act:{entry}:{a.person}:{a.field.nl}"
                weight = KINDS[a.kind][0]
                if weight > groups.get((entry, a.person), (0, ""))[0]:
                    groups[(entry, a.person)] = (weight, group)
                self.emit(a.person, entry, a.kind, group, doc=a.doc, field=a.field, note=a.note)
                self.acts_on[entry][a.person].append(a)
        for a in sorted((a for a in found if a.field.row_index is not None), key=lambda a: (a.doc.id, a.field.id)):
            for entry in self.targets(a.doc):
                about = a.row_ref or entry
                group = groups.get((about, a.person), (0, f"act:{about}:{a.person}:log:{a.signature}"))[1]
                self.emit(a.person, entry, a.kind, group, doc=a.doc, field=a.field, note=a.note)
                if a.kind != "logged_self_service":
                    self.acts_on[entry][a.person].append(a)

    # ------------------------------------------------------------------ rule B
    def roles_on(self, docs: Sequence[Doc]) -> Dict[str, Dict[str, Field]]:
        """role -> person -> the first field giving that person the role, over `docs`."""
        by_label = {label: role for role, labels in CONFIG["role_labels"].items() for label in labels}  # type: ignore[union-attr]
        subject_labels = set(cfg_list("subject_labels"))
        out: Dict[str, Dict[str, Field]] = collections.defaultdict(dict)
        for doc in docs:
            for f in doc.fields:
                if not f.person_id:
                    continue
                if f.nl in by_label:
                    out[by_label[f.nl]].setdefault(f.person_id, f)
                elif f.nl in subject_labels and f.row_index is None:
                    out["subject"].setdefault(f.person_id, f)
        return out

    def self_dealing(self) -> None:
        """One person in two roles that controls separate, on the documents of one entry."""
        rules: List[dict] = CONFIG["separated_roles"]  # type: ignore[assignment]
        configured = {label for labels in CONFIG["role_labels"].values() for label in labels}  # type: ignore[union-attr]
        seen_labels = {f.nl for d in self.docs.values() for f in d.fields}
        if not configured & seen_labels:
            self.skip("B: no configured role label occurs in any document")
        for entry, docs in sorted(self.entry_docs.items()):
            own = [d for d in docs if entry in self.targets(d)]
            for rule in rules:
                scopes = [[d] for d in own] if rule.get("scope") == "document" else [own]
                for scope in scopes:
                    self._apply_role_rule(entry, rule, scope, docs)

    def _apply_role_rule(self, entry: str, rule: dict, scope: Sequence[Doc], all_docs: Sequence[Doc]) -> None:
        roles = self.roles_on(scope)
        holders = set.intersection(*[set(roles.get(r, {})) for r in rule["all"]]) if rule["all"] else set()
        for person in sorted(holders):
            fields = [roles[r][person] for r in rule["all"]]
            cited = fields[-1]
            doc = self.docs[cited.document_id]
            note = "same person: " + "; ".join(f"{f.label} ({self.docs[f.document_id].kind})" for f in fields)
            other_role = rule.get("unless_other")
            independent = [p for p in roles.get(other_role, {}) if p != person] if other_role else []
            if independent:
                self.skip(f"B: {rule['name']} cancelled by an independent person in role '{other_role}'", entry)
                continue
            group = f"sod:{entry}:{person}"
            if rule.get("needs_log") and self._log_exempt(all_docs):
                self.emit(person, entry, f"sod_weak_{rule['name']}", group, doc=doc, field=cited, base="sod_weak",
                          note=note + "; no log is expected for this delivery, needs corroboration")
                continue
            self.emit(person, entry, f"sod_{rule['name']}", group, doc=doc, field=cited, note=note, base="sod")
            self.sod_people[entry].add(person)
            for role in rule.get("s1_roles", []):
                if person in roles.get(role, {}):
                    f = roles[role][person]
                    self.emit(person, entry, f"sod_actor_{rule['name']}", group, doc=self.docs[f.document_id],
                              field=f, note=note, base="sod_actor")
                    break

    def _log_exempt(self, docs: Sequence[Doc]) -> bool:
        values = cfg_list("log_exempt_values")
        return any(norm(f.value) in values for d in docs for f in d.any(cfg_list("log_exempt_labels")))

    # ------------------------------------------------------------------ rule C
    def party_name(self, doc: Doc) -> str:
        """The counterparty a document is about: first configured name label, without '(id)' or address parts."""
        for label in cfg_list("party_name_labels"):
            for f in doc.any([label]):
                if not is_blank(f.value) and not f.section:
                    return re.sub(r"\s*\([^)]*\)\s*$", "", f.value.split(";")[0]).strip()
        return ""

    def entry_context(self, number: str) -> Optional[Tuple[str, str]]:
        """('person', id) for an entry that pays an employee, ('party', name) for one with a counterparty."""
        row = self.entry(number)
        if row is None:
            return None
        if row["employee_id"]:
            return "person", row["employee_id"]
        return ("party", row["party_name"]) if row["party_name"] else None

    def address_is_specific(self, address: str) -> bool:
        """True when an address is on the files of few enough staff to point at someone (not an office or PO box)."""
        return len(self.staff_at.get(address, ())) <= int(CONFIG["shared_address_max_staff"])  # type: ignore[arg-type]

    def holder_corroborated(self, owner: str, doc: Doc) -> Tuple[bool, str]:
        """An exact-name match on an account record counts only when its holder address is one of the person's."""
        addresses = [norm_address(f.value) for f in doc.top(cfg_list("holder_address_labels")) if not is_blank(f.value)]
        if not addresses:
            return False, "the record gives no holder address to corroborate the name"
        mine = self.addr_of.get(owner, set())
        if not mine:
            return False, "no home or household address of this person is held"
        if any(a in mine and self.address_is_specific(a) for a in addresses):
            return True, "the holder address is on their personnel file"
        return False, "the holder address is not on their personnel file (a namesake?)"

    def whose(self, owner: str, doc: Doc, f: Field) -> str:
        """How an account is known to be a person's: their own file, or its first payment paid them."""
        if f.nl in cfg_list("first_payment_labels"):
            row = self.entry(f.value.strip())
            what = (row["memo_kind"] or "entry").replace("_", " ") if row is not None else "entry"
            return f"{self.name(owner)}'s own account: its first payment {f.value.strip()} was their {what}" \
                   f" ({doc.kind} {doc.id})"
        return f"'{f.label}' of {self.name(owner)} ({doc.kind} {doc.id})"

    def collisions(self) -> None:
        """An account, address or name that appears both with a counterparty and with a staff member."""
        person_acct: Dict[str, Dict[str, Tuple[Doc, Field]]] = collections.defaultdict(dict)
        party_acct: Dict[str, List[Tuple[str, Doc, Field]]] = collections.defaultdict(list)
        descriptors: Dict[str, List[Doc]] = collections.defaultdict(list)
        staff_addr: Dict[str, List[Tuple[str, str, Doc, Field]]] = collections.defaultdict(list)
        contacts: Dict[str, List[Tuple[str, Doc, Field]]] = collections.defaultdict(list)
        p_labels, c_labels = set(cfg_list("person_account_labels")), set(cfg_list("party_account_labels"))
        d_labels, e_labels = set(cfg_list("descriptor_account_labels")), set(cfg_list("row_entry_labels"))
        used = collections.Counter()
        for doc in self.docs.values():
            subject = self.subject(doc)
            for f in doc.fields:
                if is_blank(f.value):
                    continue
                if subject and f.nl in p_labels:
                    person_acct[norm_account(f.value)].setdefault(subject, (doc, f))
                    used["person account"] += 1
                elif not subject and f.nl in c_labels:
                    party_acct[norm_account(f.value)].append((self.party_name(doc), doc, f))
                    used["party account"] += 1
                if subject and f.row_index is None and f.nl in cfg_list("home_address_labels"):
                    staff_addr[norm_address(f.value)].append((subject, "home address", doc, f))
                    used["staff address"] += 1
                elif subject and f.section and f.nl in cfg_list("household_address_labels") \
                        and any(w in norm(f.section) for w in cfg_list("household_section_words")):
                    staff_addr[norm_address(f.value)].append((subject, "household or emergency-contact address", doc, f))
                elif subject and f.nl in cfg_list("contact_name_labels"):
                    contacts[norm_name(f.value)].append((subject, doc, f))
            if doc.top(d_labels) and doc.top(cfg_list("holder_name_labels")):
                descriptors[norm_account(doc.top(d_labels)[0].value)].append(doc)
                used["account descriptor"] += 1
            accounts_here = [f for f in doc.top(d_labels) if not is_blank(f.value)]
            for fp in doc.top(cfg_list("first_payment_labels")) if accounts_here else []:
                context = self.entry_context(fp.value.strip())   # the free ledger: who that first payment paid
                if context and context[0] == "person":
                    person_acct[norm_account(accounts_here[0].value)].setdefault(context[1], (doc, fp))
                    used["person account"] += 1
            for cells in doc.rows().values():          # statement rows: movement of an entry to an account
                numbers = [c.value.strip() for c in cells if c.nl in e_labels and self.is_entry_number(c.value)]
                for c in cells:
                    if c.nl in d_labels and not is_blank(c.value) and numbers:
                        context = self.entry_context(numbers[0])
                        if context and context[0] == "person":
                            person_acct[norm_account(c.value)].setdefault(context[1], (doc, c))
                        elif context:
                            party_acct[norm_account(c.value)].append((context[1], doc, c))
        self.accounts_known = set(person_acct) | set(party_acct) | set(descriptors)
        for doc in self.docs.values():
            for f in doc.fields:
                if not is_blank(f.value) and norm_account(f.value) in self.accounts_known:
                    self.raw_account.setdefault(norm_account(f.value), f.value.strip())
        for address, holders in staff_addr.items():
            for owner, *_rest in holders:
                self.addr_of[owner].add(address)
                self.staff_at[address].add(owner)
        row_subjects = set(cfg_list("row_subject_labels"))
        for doc in self.docs.values():                 # change-log rows that set an account on a person's record
            for cells in doc.rows().values():
                owner = next((c.person_id for c in cells if c.nl in row_subjects and c.person_id), None)
                for c in cells:
                    if owner and norm_account(c.value) in self.accounts_known and not is_blank(c.value):
                        person_acct[norm_account(c.value)].setdefault(owner, (doc, c))
        for what in ("person account", "party account", "staff address", "account descriptor"):
            if not used[what]:
                self.skip(f"C: no document carries a configured {what} label")

        for account in sorted(set(person_acct) & set(party_acct)):
            for owner, (pdoc, pf) in sorted(person_acct[account].items()):
                for party, doc, f in party_acct[account]:
                    self._s2(owner, doc, f, "shared_account", f"account:{account}",
                             f"account {f.value} is paid for '{party}' and is {self.whose(owner, pdoc, pf)}")
        for account, owners in sorted(person_acct.items()):
            if len(owners) > 1:
                for owner, (doc, f) in sorted(owners.items()):
                    for other in sorted(set(owners) - {owner}):
                        household = bool(self.addr_of.get(owner, set()) & self.addr_of.get(other, set()))
                        what = (f"account {self.raw_account.get(account, account)} is {self.whose(owner, doc, f)},"
                                f" and is also used by"
                                f" {self.name(other)}")
                        if household:     # two staff at one home address: a joint household account
                            self._s2(other, doc, f, "shared_account_household", f"account:{account}", slot_note=True,
                                     note=what + "; both files carry the same home address: a household account")
                            continue
                        self._s2(other, doc, f, "shared_account", f"account:{account}", what)
                        for entry in self.targets(doc):
                            self.facts[entry].append(Fact(entry, "account_shared_between_staff", f"shared:{account}",
                                                          doc, f, what + " (one account, two employees)"))
        for account, docs in sorted(descriptors.items()):
            for doc in docs:
                self._descriptor(account, doc, person_acct.get(account, {}), party_acct.get(account, []), staff_addr)
        self.diverted(descriptors)
        owner_words = cfg_list("owner_section_words")
        for doc in self.docs.values():
            if self.subject(doc):
                continue
            addresses = [f for f in doc.any(cfg_list("party_address_labels")) if not is_blank(f.value)]
            for f in addresses:
                address = norm_address(f.value)
                specific = self.address_is_specific(address)
                for owner, what, sdoc, _sf in staff_addr.get(address, []):
                    if specific:
                        self._s2(owner, doc, f, "address_is_staff", f"address:{address}",
                                 f"'{f.label}' equals the {what} of {self.name(owner)} ({sdoc.kind} {sdoc.id})")
                    else:
                        self._s2(owner, doc, f, "address_shared_by_staff", f"address:{address}", slot_note=True,
                                 note=f"'{f.label}' equals the {what} of {self.name(owner)}, but that address is on"
                                      f" the files of {len(self.staff_at[address])} staff: needs corroboration")
            for f in doc.fields:
                if not (f.section and f.nl in cfg_list("owner_name_labels")
                        and has_word(norm(f.section), owner_words + [w + "s" for w in owner_words])):
                    continue
                self._owner(doc, f, addresses, staff_addr, contacts)

    def diverted(self, descriptors: Dict[str, List[Doc]]) -> None:
        """A person switched a counterparty's bank account to one held by somebody else (S2: control of the money).

        A change-log row by an actor sets an account on a record that is not a person's own (a supplier, a payee);
        the account's holder record names neither that counterparty nor any company the change concerns. A genuine
        bank change (holder = the counterparty) never fires. The holder mismatch itself is an S3 fact.
        """
        suppliers = {r[0]: r[1] for r in self.con.execute("SELECT supplier_id, name FROM supplier")}
        row_subjects = set(cfg_list("row_subject_labels"))
        holder_labels = cfg_list("holder_name_labels")
        for doc in self.docs.values():
            for cells in doc.rows().values():
                actor = next((c for c in cells if c.person_id and self.is_actor_label(c.nl)), None)
                if actor is None or any(c.nl in row_subjects and c.person_id for c in cells):
                    continue                    # no actor, or a change to a person's own record (bank-change rules)
                accounts = [c for c in cells if not is_blank(c.value) and norm_account(c.value) in descriptors]
                if not accounts:
                    continue
                new = accounts[-1]
                account = norm_account(new.value)
                holders = [f.value for d in descriptors[account] for f in d.top(holder_labels)
                           if not is_blank(f.value) and any(ch.isupper() for ch in f.value)]
                if not holders:
                    self.skip("C: account switched on a counterparty, but its holder is not named", account)
                    continue
                named = {suppliers[c.value.strip()] for c in cells if c.value.strip() in suppliers}
                named |= {suppliers[w] for f in doc.fields if f.row_index is None   # ids named on the document
                          for w in re.split(r"[,;\s]+", f.value) if w in suppliers}
                targets = self.targets(doc)
                parties = named or {r["party_name"] for e in targets for r in [self.entry(e)] if r is not None
                                    and r["party_name"]}
                if not parties:
                    continue
                if any(norm_company(h) in {norm_company(p) for p in parties} for h in holders) \
                        or any(norm_name(h) in self.names for h in holders):
                    continue                    # a genuine change, or a staff holder (account_holder_is_staff)
                what = (f"{self.name(actor.person_id)} set account {new.value} on {', '.join(sorted(parties))}, and"
                        f" that account is held by '{holders[0]}', not by {', '.join(sorted(parties))}")
                for entry in targets:
                    row = self.entry(entry)
                    if row is not None and row["party_name"] and norm_company(row["party_name"]) not in \
                            {norm_company(p) for p in parties}:
                        continue
                    hid = self.emit(actor.person_id, entry, "diverted_to_other_holder",
                                    f"diverted:{account}:{actor.person_id}", doc=doc, field=new, note=what)
                    self.s2_on[entry][actor.person_id] = (hid, what)
                    self.facts[entry].append(Fact(entry, "account_holder_not_counterparty", f"holder:{account}",
                                                  descriptors[account][0], descriptors[account][0].top(holder_labels)[0],
                                                  what))

    def _descriptor(self, account: str, doc: Doc, owners: Dict[str, Tuple[Doc, Field]],
                    parties: List[Tuple[str, Doc, Field]], staff_addr: Dict[str, list]) -> None:
        """An account record (holder name and address) checked against what the account is used for."""
        holder = doc.top(cfg_list("holder_name_labels"))[0]
        context_person = set(owners)
        is_party = bool(parties)
        for f in doc.top(cfg_list("first_payment_labels")):
            context = self.entry_context(f.value.strip())
            if context and context[0] == "person":
                context_person.add(context[1])
            elif context:
                is_party = True
        if not is_party and not context_person:
            self.skip("C: account record with no known use (no payment, master or payroll sighting)",
                      f"{doc.kind} {doc.id}")
            return
        # a holder value with no capital letter is template text ("name as keyed on the payment"), not a name
        named = not is_blank(holder.value) and any(ch.isupper() for ch in holder.value)
        holder_staff = self.names.get(norm_name(holder.value), []) if named else []
        holder_addresses = {norm_address(f.value) for f in doc.top(cfg_list("holder_address_labels"))
                            if not is_blank(f.value)}
        party_names = {norm_company(p) for p, _d, _f in parties if p}
        if is_party and named and not holder_staff and party_names and norm_company(holder.value) not in party_names:
            paid_for = sorted({p for p, _d, _f in parties if p})
            for entry in self.targets(doc):
                self.facts[entry].append(Fact(entry, "account_holder_not_counterparty", f"holder:{account}", doc, holder,
                                              f"account {self.raw_account.get(account, account)} is paid for"
                                              f" {', '.join(paid_for)} but held by"
                                              f" '{holder.value}'"))

        def name_link(owner: str, what: str, household: bool = False) -> None:
            """S2 on an exact holder name only when it is unique among staff and the holder address is theirs."""
            ok, why = self.holder_corroborated(owner, doc)
            if len(holder_staff) == 1 and ok and not household:
                self._s2(owner, doc, holder, "account_holder_is_staff", f"account:{account}", f"{what}; {why}")
                return
            why = ("the account is at the paid employee's own household address" if household else
                   f"a name shared by {len(holder_staff)} staff" if len(holder_staff) > 1 else why)
            self._s2(owner, doc, holder, "owner_name_only", f"holder:{account}", slot_note=True,
                     note=f"{what}, but {why}: needs corroboration")

        if is_party:
            for owner in holder_staff:
                name_link(owner, f"account paid for a counterparty is held by '{holder.value}', the exact name of"
                                 f" {self.name(owner)}")
        for person in sorted(context_person):
            if person in holder_staff or person not in self.persons:
                continue
            household = bool(holder_addresses & self.addr_of.get(person, set()))
            for owner in holder_staff:
                name_link(owner, f"account used to pay {self.name(person)} is held by '{holder.value}', the exact"
                                 f" name of {self.name(owner)}", household=household)
            if named and not holder_staff and not household:
                for entry in self.targets(doc):
                    self.facts[entry].append(Fact(entry, "account_holder_differs", f"holder:{account}", doc, holder,
                                                  f"account used to pay {self.name(person)} is held by '{holder.value}'"))
        own_addresses: Set[str] = set()
        for person in context_person:
            own_addresses |= self.addr_of.get(person, set())
        for f in doc.top(cfg_list("holder_address_labels")):
            address = norm_address(f.value)
            if not is_party and address in own_addresses:
                continue                           # the paid employee's own account at their own (household) address
            if not self.address_is_specific(address):
                self.skip("C: holder address is on the files of several staff, not counted", f"{doc.kind} {doc.id}")
                continue
            for owner, what, sdoc, _sf in staff_addr.get(address, []):
                if owner in context_person and not is_party:
                    continue
                used = ("paid for a counterparty" if is_party else
                        "used to pay " + ", ".join(self.name(p) for p in sorted(context_person)))
                self._s2(owner, doc, f, "address_is_staff", f"address:{address}",
                         f"'{f.label}' of an account {used} equals the {what} of"
                         f" {self.name(owner)} ({sdoc.kind} {sdoc.id})")

    def _owner(self, doc: Doc, f: Field, addresses: Sequence[Field], staff_addr: Dict[str, list],
               contacts: Dict[str, list]) -> None:
        """A registry owner, director or member whose exact full name is a staff member's (or a staff contact's)."""
        key = norm_name(f.value)
        staff = self.names.get(key, [])
        for owner in staff:
            corroborated = [a for a in addresses if self.address_is_specific(norm_address(a.value))
                            and any(o == owner for o, *_ in staff_addr.get(norm_address(a.value), []))]
            if corroborated and len(staff) == 1:
                self._s2(owner, doc, f, "owner_is_staff", f"owner:{doc.id}:{key}",
                         f"'{f.section}' lists '{f.value}', the exact name of {self.name(owner)}, and"
                         f" '{corroborated[0].label}' matches an address on their personnel file")
            else:
                self._s2(owner, doc, f, "owner_name_only", f"owner:{doc.id}:{key}", slot_note=True,
                         note=f"'{f.section}' lists '{f.value}', the exact name of {self.name(owner)}; no address"
                              f" match held: needs corroboration")
        for owner, sdoc, _sf in contacts.get(key, []):
            self._s2(owner, doc, f, "owner_is_staff_contact", f"owner:{doc.id}:{key}", slot_note=True,
                     note=f"'{f.section}' lists '{f.value}', a contact on the personnel file of {self.name(owner)}"
                          f" ({sdoc.id}): needs corroboration")

    def _s2(self, owner: str, doc: Doc, f: Field, kind: str, group: str, note: str = "", *,
            slot_note: bool = False) -> None:
        """Write a benefit-link row for `owner` on every entry the document belongs to.

        A document about a named counterparty (registry extract, account record) that is also linked to an entry
        of another counterparty only counts on the entries of its own counterparty.
        """
        about = norm_company(self.party_name(doc)) if not self.subject(doc) else ""
        targets = self.targets(doc)
        party_of = {e: norm_company(r["party_name"]) for e in targets for r in [self.entry(e)]
                    if r is not None and r["party_name"]}
        mixed = bool(about) and about in party_of.values() and len(set(party_of.values())) > 1
        for entry in targets:
            if mixed and entry in party_of and party_of[entry] != about:
                self.skip("C: benefit link not written on an entry of another counterparty", f"{doc.id} -> {entry}")
                continue
            hid = self.emit(owner, entry, kind, f"{group}:{owner}", doc=doc, field=f, note=note)
            if not slot_note:
                self.s2_on[entry][owner] = (hid, note)

    def link_actors(self) -> None:
        """When the beneficiary is not the actor on an entry, note each on the other's hypothesis."""
        for entry, owners in sorted(self.s2_on.items()):
            for owner, (owner_hid, what) in sorted(owners.items()):
                for actor in sorted(set(self.acts_on[entry]) | self.sod_people[entry]):
                    if actor == owner:
                        continue
                    actor_hid = self.emit(actor, entry, "benefit_link", f"link:{entry}:{owner}", source="free",
                                          note=f"the other side links to {self.name(owner)} (hypothesis {owner_hid}): {what}")
                    self.emit(owner, entry, "actor_link", f"link:{entry}:{actor}", source="free",
                              note=f"the non-routine act on this entry was done by {self.name(actor)}"
                                   f" (hypothesis {actor_hid})")

    # ------------------------------------------------------------------ rule D
    def contradictions(self) -> None:
        """Entry-level disagreements between documents, or between a document and the ledger."""
        tolerance = float(CONFIG["amount_tolerance"])  # type: ignore[arg-type]
        staged: Dict[str, List[Fact]] = collections.defaultdict(list)
        evaluated: collections.Counter = collections.Counter()
        for entry, docs in sorted(self.entry_docs.items()):
            row = self.entry(entry)
            own = [d for d in docs if entry in self.targets(d)]
            unparsed = [d for d in docs if not d.parsed]
            for labels in CONFIG["equal_amount_groups"]:  # type: ignore[union-attr]
                values = [(to_money(f.value), d, f) for d in docs for f in d.top(labels)]
                good = [v for v in values if v[0] is not None]
                if len({v[2].nl for v in good}) < 2:
                    if values:
                        self.skip("D: amount comparison needs two of " + "/".join(labels), entry)
                    continue
                evaluated["amount_mismatch"] += 1
                low, high = min(good, key=lambda v: v[0]), max(good, key=lambda v: v[0])
                if high[0] - low[0] > tolerance:
                    staged["amount_mismatch"].append(Fact(
                        entry, "amount_mismatch", f"amount:{entry}", high[1], high[2],
                        f"'{high[2].label}' {high[2].value} ({high[1].kind}) differs from '{low[2].label}'"
                        f" {low[2].value} ({low[1].kind})"))
            for d in own:
                for f in d.top(cfg_list("ledger_amount_labels")):
                    amount = to_money(f.value)
                    if amount is None or row is None:
                        self.skip("D: ledger amount comparison, value unreadable", f"{entry} {f.label}")
                        continue
                    evaluated["ledger_amount_mismatch"] += 1
                    if abs(abs(amount) - abs(row["amount"])) > tolerance:
                        staged["ledger_amount_mismatch"].append(Fact(
                            entry, "ledger_amount_mismatch", f"ledger_amount:{entry}", d, f,
                            f"'{f.label}' {f.value} differs from the ledger amount {row['amount']:.2f}"))
            lines = [to_money(f.value) for d in docs for f in d.any(cfg_list("claim_line_labels"))]
            lines = [v for v in lines if v is not None]
            if lines:
                receipts = [(d, f) for d in docs if not d.any(cfg_list("claim_line_labels"))
                            for f in d.top(cfg_list("receipt_total_labels"))]
                if unparsed:
                    self.skip("D: receipt check incomplete, documents await extraction (PDF or image)",
                              f"{entry}: {len(unparsed)} unparsed")
                if not receipts:
                    self.skip("D: claim lines but no parsed receipt total to compare", entry)
                for d, f in receipts:
                    total = to_money(f.value)
                    if total is None:
                        continue
                    evaluated["receipt_total_mismatch"] += 1
                    if not any(abs(total - line) <= tolerance for line in lines):
                        staged["receipt_total_mismatch"].append(Fact(
                            entry, "receipt_total_mismatch", f"receipt:{d.id}", d, f,
                            f"receipt total {f.value} equals no claimed line ({', '.join(f'{v:.2f}' for v in lines)})"))
            self._claim_vs_receipts(entry, row, docs, unparsed)
            posted = to_date(row["posting_date"]) if row is not None else None
            self._not_shipped_reversed(entry, row, docs, staged, evaluated)
            for d in docs:
                for f in d.any(cfg_list("ship_date_labels")):
                    shipped = to_date(f.value)
                    if shipped is None or posted is None:
                        if not is_blank(f.value):
                            self.skip("D: ship date unreadable", f"{entry}: {f.value}")
                        continue
                    evaluated["shipped_after_posting"] += 1
                    if shipped > posted and (shipped.year, shipped.month) != (posted.year, posted.month):
                        staged["shipped_after_posting"].append(Fact(
                            entry, "shipped_after_posting", f"shipped:{entry}", d, f,
                            f"'{f.label}' {f.value} is in a later month than the posting date {row['posting_date']}"))
            for d in own:
                differing, compared = [], 0
                for cells in d.rows().values():
                    book = [to_money(c.value) for c in cells if c.nl in cfg_list("book_quantity_labels")]
                    counted = [c for c in cells if c.nl in cfg_list("counted_quantity_labels")]
                    if book and counted and book[0] is not None and to_money(counted[0].value) is not None:
                        compared += 1
                        if abs(book[0] - to_money(counted[0].value)) > tolerance:  # type: ignore[operator]
                            differing.append(counted[0])
                if compared:
                    evaluated["quantity_mismatch"] += 1
                if differing:
                    staged["quantity_mismatch"].append(Fact(
                        entry, "quantity_mismatch", f"count:{d.id}", d, differing[0],
                        f"counted quantity differs from book quantity on {len(differing)} of {compared} lines"))
        self._peers(staged, evaluated)
        for kind, facts in staged.items():
            entries = {f.entry for f in facts}
            exempt = kind in cfg_list("systematic_exempt")
            if not exempt and evaluated[kind] >= int(CONFIG["systematic_min_evaluated"]) and \
                    len(entries) / evaluated[kind] > float(CONFIG["systematic_share"]):  # type: ignore[arg-type]
                self.skip(f"D: {kind} SUPPRESSED, it fired on {len(entries)} of {evaluated[kind]} entries:"
                          f" a format difference, not a finding. Check the CONFIG labels")
                continue
            for fact in facts:
                self.facts[fact.entry].append(fact)
        for kind in ("amount_mismatch", "ledger_amount_mismatch", "receipt_total_mismatch",
                     "shipped_after_posting", "quantity_mismatch"):
            if not evaluated[kind]:
                self.skip(f"D: {kind} never evaluated (no entry holds the configured labels)")
        self._paid_not_master()

    def _claim_vs_receipts(self, entry: str, row: Optional[sqlite3.Row], docs: Sequence[Doc],
                           unparsed: Sequence[Doc]) -> None:
        """An expense claim whose receipted lines add up to more than its receipts: the claimant acted (S1), was
        paid (S2), and the records disagree (S3), all on this one entry.

        Lines that need no receipt by policy (allowance words) are left out. Nothing is written when any document
        awaits extraction or any receipt has no readable total: an unread receipt is not a missing one.
        """
        claimant = row["employee_id"] if row is not None else None
        claims = [d for d in docs if d.any(cfg_list("claim_line_labels")) and self.subject(d)]
        if not claimant or not claims:
            return
        claim = claims[0]
        if self.subject(claim) != claimant:
            self.skip("D: claim form is about another person than the entry's employee", entry)
            return
        receipts = [d for d in docs if d is not claim and not d.any(cfg_list("claim_line_labels"))
                    and d.top(cfg_list("receipt_total_labels"))]
        if unparsed or not receipts:
            self.skip("D: claim vs receipts not judged (a document awaits extraction, or no receipt held)", entry)
            return
        totals = [to_money(d.top(cfg_list("receipt_total_labels"))[0].value) for d in receipts]
        if any(v is None for v in totals):
            self.skip("D: claim vs receipts not judged, a receipt has no readable total", entry)
            return
        allowance = cfg_list("allowance_words")
        receipted, free = 0.0, 0.0
        lines = list(claim.rows().values()) or [claim.fields]
        for cells in lines:
            amount = next((to_money(c.value) for c in cells if c.nl in cfg_list("claim_line_labels")), None)
            if amount is None:
                continue
            if any(has_word(norm(c.value), allowance) for c in cells):
                free += amount
            else:
                receipted += amount
        shortfall = receipted - sum(totals)  # type: ignore[arg-type]
        tolerance = max(float(CONFIG["amount_tolerance"]), float(CONFIG["claim_shortfall_share"]) * receipted)  # type: ignore[arg-type]
        if shortfall <= tolerance:
            return
        subject = next(f for f in claim.top(cfg_list("subject_labels")) if f.person_id)
        what = (f"claim lines needing a receipt total {receipted:,.2f} but the {len(receipts)} receipt(s) held total"
                f" {sum(totals):,.2f} (short {shortfall:,.2f})" + (f"; {free:,.2f} of allowance lines left out"  # type: ignore[arg-type]
                                                                  if free else ""))
        self.emit(claimant, entry, "claimed_above_receipts", f"claim:{entry}", doc=claim, field=subject,
                  note=f"{self.name(claimant)} claimed more than the receipts show: " + what)
        paid = [f for f in claim.top(cfg_list("person_account_labels")) if not is_blank(f.value)]
        self.emit(claimant, entry, "reimbursed_to_claimant", f"claim:{entry}", doc=claim, field=(paid or [subject])[0],
                  note=f"the claim was paid to {self.name(claimant)}" + (f" ({paid[0].label} {paid[0].value})" if paid
                                                                       else ""))
        self.facts[entry].append(Fact(entry, "claim_exceeds_receipts", f"claim:{entry}", receipts[0],
                                      receipts[0].top(cfg_list("receipt_total_labels"))[0], what))

    def incentives(self) -> None:
        """A sales incentive paid only because of sales that were credited after the period or shipped late.

        Per statement row (Target T, Booked B, Payout P, Credited after the period C): the payout depends on the
        contested sales X when T <= B and B - X < T, X = the larger of C and the late-shipped sales of the rep on the
        held entries. S2 for the statement's person on those entries. C > 0 with the payout kept and no clawback is
        S3. A rep far above target (B - X >= T) is cleared by the arithmetic, whatever was credited.
        """
        labels = {k: set(cfg_list(k)) for k in ("target_labels", "booked_labels", "payout_labels",
                                                  "credited_after_labels", "clawback_labels")}
        for doc in self.docs.values():
            rep = self.subject(doc)
            if not rep:
                continue
            for cells in doc.rows().values():
                def value(key: str) -> Optional[float]:
                    found = [to_money(c.value) for c in cells if c.nl in labels[key]]
                    return next((v for v in found if v is not None), None)
                target, booked, payout = value("target_labels"), value("booked_labels"), value("payout_labels")
                if target is None or booked is None or payout is None or payout <= 0:
                    continue
                credited = value("credited_after_labels") or 0.0
                clawback = value("clawback_labels") or 0.0
                targets = self.targets(doc)
                late = sum(abs(self.entry(e)["amount"]) for e in targets if self.entry(e) is not None
                           and any(f.kind == "shipped_after_posting" for f in self.facts.get(e, [])))
                contested = max(credited, late)
                payout_cell = next(c for c in cells if c.nl in labels["payout_labels"])
                period = next((c.value for c in cells if c.nl == "period"), "")
                if contested > 0 and target <= booked and booked - contested < target:
                    what = (f"{period} payout {payout:,.2f}: booked {booked:,.2f} against target {target:,.2f}; without"
                            f" the contested {contested:,.2f} the target is missed, so the payout rests on them")
                    for entry in targets:
                        hid = self.emit(rep, entry, "incentive_payout_link", f"incentive:{doc.id}:{period}", doc=doc,
                                        field=payout_cell, note=f"{self.name(rep)}: " + what)
                        self.s2_on[entry][rep] = (hid, what)
                elif contested > 0:
                    self.skip("D: incentive cleared by the arithmetic (booked minus contested sales still meets"
                              " target)", f"{doc.id} {period}")
                if credited > 0 and clawback <= 0:
                    for entry in targets:
                        self.facts[entry].append(Fact(entry, "credited_after_payout", f"credited:{doc.id}:{period}",
                                                      doc, payout_cell, f"{period}: {credited:,.2f} of sales credited"
                                                      f" after the period, payout {payout:,.2f} kept, no clawback"))

    def shared_counterparty_accounts(self) -> None:
        """One bank account paid for two different counterparties (a shell network, or one account behind
        several vendor names): S3 on the entries of each."""
        uses: Dict[str, Dict[str, List[Doc]]] = collections.defaultdict(lambda: collections.defaultdict(list))
        labels = set(cfg_list("party_account_labels"))
        for doc in self.docs.values():
            if self.subject(doc):
                continue
            party = self.party_name(doc)
            for f in doc.fields:
                if f.nl in labels and not is_blank(f.value) and party:
                    uses[norm_account(f.value)][norm_company(party)].append(doc)
        for account, by_party in uses.items():
            if len(by_party) < 2:
                continue
            names = sorted({self.party_name(d) for docs in by_party.values() for d in docs})
            what = f"account {self.raw_account.get(account, account)} is paid for {len(names)} counterparties: {', '.join(names)}"
            for docs in by_party.values():
                for doc in docs:
                    f = next(f for f in doc.fields if f.nl in labels and norm_account(f.value) == account)
                    for entry in self.targets(doc):
                        self.facts[entry].append(Fact(entry, "account_shared_by_counterparties", f"multi:{account}",
                                                      doc, f, what))

    def switched_and_restored(self) -> None:
        """A counterparty's bank account changed to another and later changed back: the account in between was
        used for a window only. S3 on the document's entries, citing the temporary account."""
        for doc in self.docs.values():
            if self.subject(doc):
                continue
            steps: List[Tuple[datetime.date, str, Field]] = []
            for cells in doc.rows().values():
                when = next((d for d in (to_date(c.value) for c in cells) if d), None)
                acct = [c for c in cells if not is_blank(c.value) and norm_account(c.value) in self.accounts_known
                        and "new" in c.nl.split()]          # rows that set an account, not statement movements
                if when and acct:
                    steps.append((when, norm_account(acct[-1].value), acct[-1]))
            steps.sort(key=lambda s: s[0])
            for i, (_d, first, _f) in enumerate(steps):
                later = [s for s in steps[i + 1:]]
                if len(later) >= 2 and later[0][1] != first and any(s[1] == first for s in later[1:]):
                    temp = later[0]
                    what = (f"account changed to {temp[2].value} on {temp[0]} and later back to"
                            f" {self.raw_account.get(first, first)}")
                    for entry in self.targets(doc):
                        self.facts[entry].append(Fact(entry, "account_switched_and_restored", f"restored:{temp[1]}",
                                                      doc, temp[2], what))
                    break

    def paid_after_leave(self) -> None:
        """Pay on an entry dated well after the leave date on the employee's own personnel file, unless the file
        documents a severance, final pay, settlement or rehire."""
        grace = datetime.timedelta(days=int(CONFIG["late_pay_grace_days"]))  # type: ignore[arg-type]
        words = cfg_list("documented_late_pay_words")
        for entry, docs in self.entry_docs.items():
            row = self.entry(entry)
            if row is None or not row["employee_id"]:
                continue
            posted = to_date(row["posting_date"])
            files = [d for d in docs if self.subject(d) == row["employee_id"] and d.top(cfg_list("leave_date_labels"))]
            for doc in files:
                field = doc.top(cfg_list("leave_date_labels"))[0]
                left = to_date(field.value)
                if not left or not posted or posted <= left + grace:
                    continue
                if any(has_word(norm(f.value), words) or any(w in norm(f.value) for w in words) for f in doc.fields
                       if f.row_index is not None):
                    self.skip("D: paid after leaving, documented on the personnel file (severance, rehire)", entry)
                    continue
                self.facts[entry].append(Fact(entry, "paid_after_leave", f"leave:{entry}", doc, field,
                                              f"{self.name(row['employee_id'])} left on {left}; this pay is posted"
                                              f" {posted}"))

    def reused_receipts(self) -> None:
        """One receipt (same number and total) backing claims on two different entries: S3 on both, and the
        claimant of each claim gets S1. Needs both claims' documents held."""
        seen: Dict[Tuple[str, float], List[Tuple[str, Doc, Field]]] = collections.defaultdict(list)
        for doc in self.docs.values():
            if doc.any(cfg_list("claim_line_labels")):
                continue
            numbers = [f for f in doc.top(cfg_list("receipt_number_labels")) if not is_blank(f.value)]
            totals = [to_money(f.value) for f in doc.top(cfg_list("receipt_total_labels"))]
            if not numbers or not totals or totals[0] is None:
                continue
            for entry in doc.entries:
                seen[(norm(numbers[0].value), round(totals[0], 2))].append((entry, doc, numbers[0]))
        for (number, total), uses in seen.items():
            entries = sorted({e for e, _d, _f in uses})
            if len(entries) < 2:
                continue
            for entry, doc, field in uses:
                others = [e for e in entries if e != entry]
                what = f"receipt {field.value} ({total:,.2f}) also backs the claim on {', '.join(others)}"
                self.facts[entry].append(Fact(entry, "receipt_reused", f"receipt:{number}:{total}", doc, field, what))
                row = self.entry(entry)
                claim = next((d for d in self.entry_docs.get(entry, []) if d.any(cfg_list("claim_line_labels"))
                              and self.subject(d)), None)
                if row is not None and row["employee_id"] and claim is not None \
                        and self.subject(claim) == row["employee_id"]:
                    subject = next(f for f in claim.top(cfg_list("subject_labels")) if f.person_id)
                    self.emit(row["employee_id"], entry, "claimed_with_reused_receipt", f"reused:{entry}",
                              doc=claim, field=subject, note=f"{self.name(row['employee_id'])} claimed with a {what}")
                    paid = [f for f in claim.top(cfg_list("person_account_labels")) if not is_blank(f.value)]
                    self.emit(row["employee_id"], entry, "reimbursed_to_claimant", f"claim:{entry}", doc=claim,
                              field=(paid or [subject])[0], note=f"the claim was paid to {self.name(row['employee_id'])}")

    def _peers(self, staged: Dict[str, List[Fact]], evaluated: collections.Counter) -> None:
        """A document kind or filled field that peers of the same entry type hold and this entry lacks."""
        by_type: Dict[str, List[str]] = collections.defaultdict(list)
        for entry in self.entry_docs:
            row = self.entry(entry)
            if row is not None and row["memo_kind"]:
                by_type[row["memo_kind"]].append(entry)
        features: Dict[str, Set[Tuple[str, ...]]] = {}
        for entry, docs in self.entry_docs.items():
            have: Set[Tuple[str, ...]] = set()
            for d in docs:
                have.add((d.kind,))
                have.update((d.kind, f.nl) for f in d.fields if f.row_index is None and not is_blank(f.value))
            features[entry] = have
        for entry_type, entries in sorted(by_type.items()):
            if len(entries) < int(CONFIG["peer_min_entries"]):  # type: ignore[arg-type]
                self.skip("D: not enough held entries of one type to compare with peers",
                          f"{entry_type}: {len(entries)}")
                continue
            for entry in entries:
                peers = [e for e in entries if e != entry]
                evaluated["missing_peer_record"] += 1
                missing = sorted(feat for feat in set().union(*(features[p] for p in peers))
                                 if feat not in features[entry]
                                 and sum(feat in features[p] for p in peers) / len(peers) >= float(CONFIG["peer_share"])  # type: ignore[arg-type]
                                 and (len(feat) == 1 or (feat[0],) in features[entry]))
                if not missing:
                    continue
                cite = next(((d, f) for d in self.entry_docs[entry] for f in d.top(cfg_list("own_entry_labels"))
                             if f.value.strip() == entry), None)
                text = ", ".join(" / ".join(m) for m in missing[:6])
                staged["missing_peer_record"].append(Fact(
                    entry, "missing_peer_record", f"peers:{entry}", cite[0] if cite else None,
                    cite[1] if cite else None, f"held by peers of type {entry_type} but not here: {text}",
                    "S3" if cite else "none"))

    def _paid_not_master(self) -> None:
        """A payment to or from an account that is not the counterparty's master account."""
        paid_labels, master_labels = cfg_list("paid_account_labels"), cfg_list("master_account_labels")
        seen_paid = False
        for entry, docs in sorted(self.entry_docs.items()):
            master: Dict[str, Set[str]] = collections.defaultdict(set)
            for d in docs:
                if self.subject(d):
                    continue
                for f in d.any(master_labels):
                    if not is_blank(f.value):
                        master[norm_name(self.party_name(d))].add(norm_account(f.value))
            for d in docs:
                for f in d.any(paid_labels):
                    if is_blank(f.value) or self.subject(d):
                        continue
                    seen_paid = True
                    party = norm_name(self.party_name(d))
                    if party not in master:
                        self.skip("D: paid account not compared, no master record held for the counterparty",
                                  f"{entry}: {self.party_name(d) or '?'}")
                    elif norm_account(f.value) not in master[party]:
                        self.facts[entry].append(Fact(
                            entry, "paid_account_not_master", f"paid:{entry}:{norm_account(f.value)}", d, f,
                            f"'{f.label}' {f.value} is not the master account of {self.party_name(d)}"))
        if not seen_paid:
            self.skip("D: paid_account_not_master never evaluated (no configured paid-account label)")

    # ------------------------------------------------------------------ pass 2
    def people_on(self, entry: str) -> Set[str]:
        row = self.entry(entry)
        people = {f.person_id for d in self.entry_docs.get(entry, []) for f in d.fields if f.person_id}
        if row is not None:
            people |= {row[c] for c in ("preparer_id", "approver_id", "employee_id") if row[c]}
        return people

    def second_pass(self) -> None:
        """Contradictions, vetoes, S4, role records and citations for each hypothesis with held entries."""
        by_key: Dict[Tuple[str, str], List[str]] = collections.defaultdict(list)
        for entry in sorted(self.entry_docs):
            by_key[self.act_party(entry)].append(entry)
        people = {entry: self.people_on(entry) for entry in self.entry_docs}
        hypotheses = [tuple(r) for r in self.con.execute("SELECT id, person_id, act, party FROM hypothesis ORDER BY id")]
        attached: Set[Tuple[str, str]] = set()
        claims_on: Dict[int, Set[str]] = collections.defaultdict(set)   # hypothesis -> entries of its S1/S2 claims
        for r in self.con.execute("SELECT hypothesis_id, entry_number FROM evidence WHERE source = 'doc'"
                                  " AND slot IN ('S1','S2') AND entry_number IS NOT NULL"):
            claims_on[r[0]].add(r[1])
        for hid, person, act, party in hypotheses:
            entries = [e for e in by_key.get((act, party), []) if person in people[e] or e in claims_on[hid]]
            if not entries:
                continue
            for entry in entries:
                if entry not in claims_on[hid]:
                    continue    # a contradiction belongs to whoever acted or benefits on that entry, not to bystanders
                for fact in self.facts.get(entry, []):
                    self.emit(person, entry, fact.kind, fact.group, doc=fact.doc, field=fact.field, note=fact.note,
                              slot=fact.slot)
                    attached.add((entry, fact.group))
            self.touched.add(hid)
            self._innocence(hid, person, party, entries, [e for e in entries if e in claims_on[hid]] or entries)
            self._role_records(hid, person, entries)
            for r in self.con.execute(
                    "SELECT DISTINCT e.entry_number, e.document_id FROM evidence e JOIN entry_document d"
                    " ON d.entry_number = e.entry_number AND d.document_id = e.document_id"
                    " WHERE e.hypothesis_id = ? AND e.source = 'doc' AND e.slot IN ('S1','S2','S3')", (hid,)).fetchall():
                self.fired["citation"] += 1
                self.new_rows += int(ev.add_citation(self.con, hid, r[0], r[1]))
        for entry, facts in self.facts.items():
            for fact in facts:
                if (entry, fact.group) not in attached:
                    self.skip("D: contradiction found but no hypothesis has an act or benefit link on that entry yet",
                              f"{entry}: {fact.kind}")

    # ------------------------------------------------------------------ rule E
    def _s1_rows(self, hid: int) -> List[sqlite3.Row]:
        return self.con.execute("SELECT entry_number, document_id, field_label, field_value, kind FROM evidence"
                                " WHERE hypothesis_id = ? AND slot = 'S1'", (hid,)).fetchall()

    def _innocence(self, hid: int, person: str, party: str, entries: Sequence[str],
                   claimed: Sequence[str] = ()) -> None:
        """Run every veto check; write vetoes, or S4 when all ran clear, or what is missing.

        The two approval checks look only at `claimed`: the entries carrying this hypothesis's own S1/S2 rows, or all
        its entries while it has none (a case built on the approvals themselves). Once the case rests on the person's
        own acts, an approval they gave on someone else's entry is a bystander act and says nothing about it.
        """
        s1 = self._s1_rows(hid)
        checks = [("interest declared before the first entry", "veto_interest_declared",
                   self._veto_interest(person, party, entries)),
                  ("duplicate voided, corrected or refunded", "veto_duplicate_reversed",
                   self._veto_reversed(entries, hid)),
                  ("delegation covers the approval", "veto_delegation_covers", self._veto_delegation(person, claimed, s1)),
                  ("red flag not shown to the approver", "veto_flag_not_shown", self._veto_not_shown(person, claimed)),
                  ("documented bank change", "veto_documented_bank_change", self._veto_bank_change(entries, s1)),
                  ("real invoice paid into the supplier's own account", "veto_paid_supplier_own_account",
                   self._veto_paid_own_account(entries, hid))]
        summary = "; ".join(f"{title}: {status} ({text})" for title, _kind, (status, text, _kw) in checks)
        # vetoes are derived: one an earlier run wrote but whose check now runs clear no longer holds
        for _t, kind, (status, _text, _kw) in checks:
            if status in ("clear", "n/a"):
                gone = self.con.execute("DELETE FROM evidence WHERE hypothesis_id = ? AND kind = ? AND slot = 'veto'",
                                        (hid, kind)).rowcount
                if gone:
                    self.fired[f"stale_{kind}_removed"] += gone
        vetoed = [(kind, text, kw) for _t, kind, (status, text, kw) in checks if status == "veto"]
        missing = [f"{title}: {text}" for title, _k, (status, text, _kw) in checks if status == "missing"]
        for kind, text, kw in vetoed:
            self.new_rows += int(ev.add_veto(self.con, hid, kind, f"{kind}:{kw.get('entry_number') or party}",
                                             note=text, **kw))
            self.fired[kind] += 1
            self.vetoes.append((hid, kind, text))
        if vetoed:
            return
        claims = self.con.execute("SELECT id FROM evidence WHERE hypothesis_id = ? AND source = 'doc'"
                                  " AND slot IN ('S1','S2') ORDER BY id", (hid,)).fetchall()
        covered = ",".join(str(r[0]) for r in claims)
        if missing:
            note = "S4 not filled. Missing: " + " | ".join(missing) + ". Checks: " + summary
            # keyed on the claims too, so a new claim that is still waiting writes a new (newer) pending row
            key = hashlib.sha1((" | ".join(missing) + "#" + covered).encode()).hexdigest()[:10]
            self.new_rows += int(ev.add_evidence(self.con, hid, "innocence_pending", f"pending:{key}", slot="none",
                                                 weight_db=0.0, source="free", note=note))
            self.pending.append((hid, " | ".join(missing)))
            self.fired["innocence_pending"] += 1
            if self.con.execute("SELECT 1 FROM evidence WHERE hypothesis_id = ? AND kind = ?",
                                (hid, ev.INNOCENCE_KIND)).fetchone():
                self.stale.append((hid, " | ".join(missing)))
            return
        if not claims:
            self.skip("E: S4 not written yet, the hypothesis has no S1 or S2 document claim to test")
            return
        # one row per (claims tested, last pending row): evidence.replay trusts S4 only when it is newer than
        # every S1/S2 claim and every innocence_pending row, so a check that cleared after waiting writes a new row
        last_pending = self.con.execute("SELECT COALESCE(MAX(id), 0) FROM evidence WHERE hypothesis_id = ?"
                                        " AND kind = 'innocence_pending'", (hid,)).fetchone()[0]
        group = "checked:" + hashlib.sha1(f"{covered}#{last_pending}".encode()).hexdigest()[:10]
        self.new_rows += int(ev.add_innocence_checked(self.con, hid, group,
                                                      note=f"tested against evidence {covered}. " + summary))
        self.fired["innocence_checked"] += 1

    def _veto_interest(self, person: str, party: str, entries: Sequence[str]) -> Tuple[str, str, dict]:
        if not party:
            return "n/a", "no counterparty on this hypothesis", {}
        if not self.con.execute("SELECT 1 FROM disclosure LIMIT 1").fetchone():
            return "missing", "the disclosures register is not loaded", {}
        target = norm_company(party)
        party_ids = {self.entry(e)["party_id"] for e in entries if self.entry(e) is not None} - {None, ""}
        if self._supplier_ids is None:          # the register may name the supplier differently than the ledger
            self._supplier_ids = collections.defaultdict(set)
            for r in self.con.execute("SELECT supplier_id, name FROM supplier"):
                self._supplier_ids[norm_company(r[1])].add(r[0])
        party_ids |= self._supplier_ids.get(target, set())
        filed = [r[0] for r in self.con.execute(
            "SELECT filed_on, supplier_name, supplier_id FROM disclosure WHERE person_id = ?", (person,))
            if norm_company(r[1]) == target or (r[2] and r[2] in party_ids)]
        if not filed:
            return "clear", "no declared interest in this counterparty", {}
        dates = [to_date(v) for v in filed]
        known = [d for d in dates if d is not None]
        first_raw = self.con.execute("SELECT MIN(posting_date) FROM entry WHERE party_name = ?", (party,)).fetchone()[0]
        first = to_date(first_raw)
        if first and known and min(known) < first:
            return "veto", f"interest declared on {min(known)}, before the first entry on {first}", {"source": "free"}
        if len(known) < len(dates) or first is None:
            return "missing", (f"a declared interest in {party} has no readable filing date"
                               if len(known) < len(dates) else f"no readable first entry date for {party}"), {}
        return "clear", f"interest declared on {min(known)}, not before the first entry on {first}", {}

    def _veto_reversed(self, entries: Sequence[str], hid: Optional[int] = None) -> Tuple[str, str, dict]:
        words = cfg_list("reversal_kind_words")
        tolerance = float(CONFIG["amount_tolerance"])  # type: ignore[arg-type]
        # A sale booked in one period, counted toward the person's incentive and reversed in a later period: the
        # reversal is how the scheme ends, not an honest correction. Only for hypotheses with an incentive link.
        paid_on = hid is not None and self.con.execute(
            "SELECT 1 FROM evidence WHERE hypothesis_id = ? AND kind = 'incentive_payout_link'", (hid,)).fetchone()
        late: List[str] = []

        def quarter(day: Optional[str]) -> Tuple[int, int]:
            d = to_date(day)
            return (d.year, (d.month - 1) // 3) if d else (0, 0)

        def reversal(memo_kind: Optional[str]) -> bool:
            return any(w in (memo_kind or "") for w in words)
        # an adjustment, void or refund that is itself held is the cover, not an entry that needs covering
        entries = [e for e in entries if self.entry(e) is not None and not reversal(self.entry(e)["memo_kind"])]
        if not entries:
            return "n/a", "every held entry is itself an adjustment, void or refund", {}
        covered, cite = [], {}
        for entry in entries:
            row = self.entry(entry)
            if row is None:
                continue
            for d in self.entry_docs.get(entry, []):
                later = [f for f in d.any(cfg_list("later_adjustment_labels")) if not is_blank(f.value)]
                if later and entry in self.targets(d):
                    covered.append(entry)
                    cite = {"entry_number": entry, "document_id": d.id, "field_label": later[0].label,
                            "field_value": later[0].value}
            if entry in covered or not row["party_name"]:
                continue
            for r in self.con.execute(
                    "SELECT entry_number, memo_kind, ref, amount, posting_date FROM entry WHERE party_name = ?"
                    " AND posting_date >= ? AND entry_number != ?", (row["party_name"], row["posting_date"], entry)):
                same_amount = abs(abs(r[3]) - abs(row["amount"])) <= tolerance
                opposite = r[3] * row["amount"] < 0   # a reversal in a ledger that signs amounts, whatever its wording
                if (reversal(r[1]) and ((r[2] and r[2] == row["ref"]) or same_amount)) or (opposite and same_amount):
                    if paid_on and quarter(r[4]) > quarter(row["posting_date"]):
                        late.append(f"{entry} reversed by {r[0]} on {r[4]}")
                        break
                    covered.append(entry)
                    cite = {"entry_number": entry, "source": "free", "field_label": "reversing entry", "field_value": r[0]}
                    break
        late_note = (f"; not counted as a correction, reversed in a later period after this person's incentive"
                     f" payout counted it: {', '.join(late)}" if late else "")
        if covered and len(set(covered)) == len(entries):
            return "veto", f"every held entry was later reversed or adjusted ({', '.join(sorted(set(covered)))})", cite
        if covered:
            return "clear", f"{len(set(covered))} of {len(entries)} held entries were later reversed{late_note}", {}
        return "clear", "no later adjustment, void or refund found in the ledger or on the documents" + late_note, {}

    def _later_reversal(self, row: sqlite3.Row) -> Optional[sqlite3.Row]:
        """The first later ledger entry that reverses this one (same party, reversal kind, same ref or amount)."""
        words = cfg_list("reversal_kind_words")
        tolerance = float(CONFIG["amount_tolerance"])  # type: ignore[arg-type]
        if not row["party_name"]:
            return None
        for r in self.con.execute(
                "SELECT entry_number, memo_kind, ref, amount, posting_date FROM entry WHERE party_name = ?"
                " AND posting_date >= ? AND entry_number != ? ORDER BY posting_date",
                (row["party_name"], row["posting_date"], row["entry_number"])):
            if any(w in (r[1] or "") for w in words) and (
                    (r[2] and r[2] == row["ref"]) or abs(abs(r[3]) - abs(row["amount"])) <= tolerance):
                return r
        return None

    def _not_shipped_reversed(self, entry: str, row: Optional[sqlite3.Row], docs: Sequence[Doc],
                              staged: Dict[str, List[Fact]], evaluated: collections.Counter) -> None:
        """A goods invoice whose dispatch record shows no shipment, reversed by a later entry. Early billing that
        ships later is shipped_after_posting; one that is paid stays clear (no reversal)."""
        if row is None:
            return
        goods = any(norm(f.value) in cfg_list("goods_order_values") for d in docs
                    for f in d.any(cfg_list("order_type_labels")))
        ship = [(d, f) for d in docs for f in d.any(cfg_list("ship_date_labels"))]
        if not goods or not ship:
            return
        evaluated["invoiced_not_shipped_reversed"] += 1
        if not all(is_blank(f.value) for _d, f in ship):
            return
        reversal = self._later_reversal(row)
        if reversal is None:
            return
        d, f = ship[0]
        staged["invoiced_not_shipped_reversed"].append(Fact(
            entry, "invoiced_not_shipped_reversed", f"not_shipped:{entry}", d, f,
            f"goods invoiced on {row['posting_date']} with no shipment on the dispatch record ('{f.label}' blank),"
            f" reversed by {reversal[0]} on {reversal[4]}"))

    def _veto_paid_own_account(self, entries: Sequence[str], hid: int) -> Tuple[str, str, dict]:
        """Every held manual payment settles a real, singly paid invoice of a listed supplier into that supplier's
        own account (bank details taken from the master, held in the supplier's name): a control breach at most,
        nobody inside was paid. Never applies when the hypothesis already has a benefit (S2) claim."""
        payments = [e for e in entries if self.entry(e) is not None
                    and (self.entry(e)["memo_kind"] or "") in cfg_list("payment_kinds")]
        if not payments:
            return "n/a", "no manual payment among the held entries", {}
        if self.con.execute("SELECT 1 FROM evidence WHERE hypothesis_id = ? AND slot = 'S2' AND source = 'doc'",
                            (hid,)).fetchone():
            return "clear", "a benefit link is on file", {}
        tolerance = float(CONFIG["amount_tolerance"])  # type: ignore[arg-type]
        kinds = cfg_list("invoice_kinds")
        marks = ",".join("?" * len(kinds))
        settled, cite, why_not = [], {}, []
        for entry in payments:
            row = self.entry(entry)
            if not row["party_id"]:
                why_not.append(f"{entry}: payee is in no list")
                continue
            invoices = [r for r in self.con.execute(
                f"SELECT entry_number, ref, amount FROM entry WHERE party_name = ? AND memo_kind IN ({marks})"
                " AND ref IS NOT NULL AND ref != '' AND instr(?, ref) > 0",
                (row["party_name"], *kinds, row["memo"] or ""))
                if abs(abs(r[2]) - abs(row["amount"])) <= tolerance]
            if not invoices:
                why_not.append(f"{entry}: names no invoice of {row['party_name']} for the same amount")
                continue
            inv = invoices[0][0]
            if self.con.execute("SELECT 1 FROM invoice_payment WHERE invoice_entry = ? AND payment_entry != ?",
                                (inv, entry)).fetchone():
                why_not.append(f"{entry}: invoice {inv} was also paid by another entry (paid twice)")
                continue
            docs = self.entry_docs.get(entry, [])
            holders = [f for d in docs for f in d.any(cfg_list("own_account_holder_labels")) if not is_blank(f.value)]
            sources = [f for d in docs for f in d.any(cfg_list("setup_source_labels")) if not is_blank(f.value)]
            if not holders or not sources:
                why_not.append(f"{entry}: account holder or payee source not on the documents")
                continue
            own = all(norm_company(f.value) == norm_company(row["party_name"]) for f in holders)
            master = all(any(w in norm(f.value) for w in cfg_list("master_source_words")) for f in sources)
            if not (own and master):
                why_not.append(f"{entry}: account not the supplier's own master account")
                continue
            settled.append(entry)
            cite = {"entry_number": entry, "document_id": holders[0].document_id, "field_label": holders[0].label,
                    "field_value": holders[0].value}
        if settled and len(settled) == len(payments):
            return "veto", (f"each held payment settles a real invoice of the supplier, paid once, into the supplier's"
                            f" own account from the master ({', '.join(settled)})"), cite
        return "clear", "; ".join(why_not[:3]) or "not every payment went to the supplier's own account", {}

    def _doc_roles(self, entry: str) -> Dict[str, Dict[str, Field]]:
        return self.roles_on([d for d in self.entry_docs.get(entry, []) if entry in self.targets(d)])

    def _approved(self, person: str, entry: str) -> bool:
        row = self.entry(entry)
        return (row is not None and row["approver_id"] == person) or person in self._doc_roles(entry).get("approve", {})

    def about_approval(self, doc: Optional[Doc], label: str, value: str) -> bool:
        """An act whose field, or the log row it sits in, is about approving ('Changed by' on an approval row)."""
        words = cfg_list("approval_label_words")
        if any(w in norm(label) for w in words):
            return True
        cell = next((f for f in (doc.fields if doc else []) if f.label == label and f.value == value
                     and f.row_index is not None), None)
        if doc is None or cell is None:
            return False
        return any(w in norm(c.value) or w in c.nl for c in doc.rows()[(cell.section, cell.row_index)] for w in words)

    def _veto_delegation(self, person: str, entries: Sequence[str], s1: Sequence[sqlite3.Row]) -> Tuple[str, str, dict]:
        approved = [e for e in entries if self._approved(person, e)]
        if not approved:
            return "n/a", "the person is not the approver on these entries", {}
        if not self.con.execute("SELECT 1 FROM delegation LIMIT 1").fetchone():
            return "missing", "the delegation register is not loaded", {}
        about_approval = bool(s1) and all(self.about_approval(self.docs.get(r["document_id"] or ""),
                                                              r["field_label"] or "", r["field_value"] or "") for r in s1)
        notes = []
        for entry in approved:
            row = self.entry(entry)
            cover = self.con.execute(   # an open-ended delegation (no start or end date) covers every date
                "SELECT from_id, valid_from, valid_to, scope FROM delegation WHERE to_id = ?"
                " AND (valid_from IS NULL OR valid_from = '' OR valid_from <= ?)"
                " AND (valid_to IS NULL OR valid_to = '' OR valid_to >= ?)",
                (person, row["posting_date"], row["posting_date"])).fetchone() if row else None
            if cover is None:
                notes.append(f"{entry}: no delegation covers the date")
                continue
            own = row["preparer_id"] == person or person in self._doc_roles(entry).get("prepare", {})
            # the delegate acts on the delegator's authority, so the delegator's limit applies
            limit = self.con.execute("SELECT approval_limit FROM role_limit WHERE role = ?",
                                     (self.persons.get(cover[0], ("", None))[1],)).fetchone()
            if own:
                notes.append(f"{entry}: a delegation from {cover[0]} covers the date, but the person approved"
                             f" their own entry")
            elif limit is not None and limit[0] is not None and row["amount"] > limit[0]:   # unknown: benefit of doubt
                notes.append(f"{entry}: delegation covers the date, but the amount is above the delegator's limit")
            elif not about_approval:
                notes.append(f"{entry}: delegation covers the date; the hypothesis does not rest on the approval")
            else:
                return ("veto", f"{entry}: delegation from {cover[0]} ({cover[3]}, {cover[1]} to {cover[2]}) covers"
                        f" the approval and the person did not approve their own entry",
                        {"entry_number": entry, "source": "free"})
        return "clear", "; ".join(notes), {}

    def _veto_not_shown(self, person: str, entries: Sequence[str]) -> Tuple[str, str, dict]:
        notes, missing = [], []
        for entry in entries:
            if not self._approved(person, entry):
                continue
            # the approval itself, logged ("Changed by" on an approval row, a rarely filled approver field), is not
            # the red flag; an override or a bypass by the approver is
            own = [a for a in self.acts_on[entry].get(person, []) if a.kind in ("control_bypass", "logged_bypass")
                   or not self.about_approval(a.doc, a.field.label, a.field.value)]
            if own or person in self.sod_people[entry]:
                notes.append(f"{entry}: the person did the non-routine act themselves")
                continue
            flags = [a.note for p, found in self.acts_on[entry].items() if p != person for a in found]
            flags += [f.note for f in self.facts.get(entry, [])]
            if not flags:
                notes.append(f"{entry}: no red flag by another person on the entry")
                continue
            shown = [f for d in self.entry_docs.get(entry, []) for f in d.any(cfg_list("shown_labels"))]
            if not shown:
                missing.append(f"approval record for {entry} (a field '{cfg_list('shown_labels')[0]}')")
            elif any(has_word(norm(f.value), cfg_list("flag_words")) for f in shown):
                notes.append(f"{entry}: the flag was shown to the approver")
            else:
                items = "; ".join(f.value for f in shown)
                return ("veto", f"{entry}: the approver was shown only: {items}",
                        {"entry_number": entry, "document_id": shown[0].document_id, "field_label": shown[0].label,
                         "field_value": shown[0].value})
        if missing:
            return "missing", ", ".join(missing), {}
        return ("clear", "; ".join(notes), {}) if notes else ("n/a", "the person is not the approver on these entries", {})

    def _veto_bank_change(self, entries: Sequence[str], s1: Sequence[sqlite3.Row]) -> Tuple[str, str, dict]:
        """An S1 act that set an account on a person's record, backed by that person's own request."""
        changes, other = [], 0
        for r in s1:
            doc = self.docs.get(r["document_id"] or "")
            cell = next((f for f in (doc.fields if doc else []) if f.label == r["field_label"]
                         and f.value == r["field_value"] and f.row_index is not None), None)
            row = doc.rows()[(cell.section, cell.row_index)] if doc and cell else []
            accounts = [c for c in row if norm_account(c.value) in self.accounts_known and not is_blank(c.value)]
            owner = next((c.person_id for c in row if c.nl in cfg_list("row_subject_labels") and c.person_id), None)
            if accounts and owner:
                changes.append((r["entry_number"], owner, accounts[-1], doc))
            else:
                other += 1
        if not changes:
            return "n/a", "no S1 act is a bank-detail change", {}
        notes, missing = [], []
        for entry, owner, account, _doc in changes:
            registers = [d for d in self.docs.values() if self.subject(d) == owner
                         and d.any(cfg_list("change_request_labels")) and d.any(cfg_list("change_new_account_labels"))]
            if not registers:
                missing.append(f"bank change register of {self.name(owner)}")
                continue
            documented = None
            for d in registers:
                for cells in d.rows().values():
                    new = [c for c in cells if c.nl in cfg_list("change_new_account_labels")
                           and norm_account(c.value) == norm_account(account.value)]
                    ref = [c for c in cells if c.nl in cfg_list("change_request_labels") and not is_blank(c.value)]
                    if new and ref:
                        documented = ref[0]
            from_labels = cfg_list("message_from_labels")
            own_mail = any(c.person_id == owner for d in self.entry_docs.get(entry, []) for c in d.any(from_labels))
            if not own_mail and documented is not None:   # the employee's message may be held on another entry
                marks = {m for m in (documented.value.strip(), norm_account(account.value)) if m}
                own_mail = any(c.person_id == owner for d in self.docs.values() for c in d.any(from_labels)
                               if any(m in f.value or m in norm_account(f.value) for f in d.fields for m in marks))
            holders = [d.top(cfg_list("holder_name_labels"))[0].value for d in self.docs.values()
                       if d.top(cfg_list("descriptor_account_labels")) and d.top(cfg_list("holder_name_labels"))
                       and norm_account(d.top(cfg_list("descriptor_account_labels"))[0].value) == norm_account(account.value)]
            same = [h for h in holders if norm_name(h) == norm_name(self.persons.get(owner, ("",))[0])]
            if not documented:
                notes.append(f"{entry}: no change-request reference for {account.value}")
            elif not own_mail:
                notes.append(f"{entry}: request {documented.value} exists but no message from the employee is held")
            elif holders and not same:
                notes.append(f"{entry}: request {documented.value} exists but the new account is held by {holders[0]}")
            elif other:
                notes.append(f"{entry}: documented change ({documented.value}), but the hypothesis has other S1 acts")
            else:
                held = "held by the same person" if same else "holder record of the new account not held"
                return ("veto", f"{entry}: change of {self.name(owner)} to {account.value} has request"
                        f" {documented.value} and the employee's own message; new account {held}",
                        {"entry_number": entry, "document_id": documented.document_id,
                         "field_label": documented.label, "field_value": documented.value})
        if missing:
            return "missing", ", ".join(sorted(set(missing))), {}
        return "clear", "; ".join(notes), {}

    # ------------------------------------------------------------------ rule F
    def _has_right(self, pid: str, role_key: str) -> Optional[str]:
        role = self.persons.get(pid, ("", None))[1]
        words = CONFIG["role_right_words"].get(role_key, [])  # type: ignore[union-attr]
        if not role or not words:
            return None
        for r in self.con.execute("SELECT right FROM access_right WHERE role = ?", (role,)):
            if any(w in norm(r[0]) for w in words):
                return r[0]
        return None

    def _within_limit(self, pid: str, row: Optional[sqlite3.Row]) -> bool:
        limit = self.con.execute("SELECT approval_limit FROM role_limit WHERE role = ?",
                                 (self.persons.get(pid, ("", None))[1],)).fetchone()
        return row is not None and limit is not None and (limit[0] is None or row["amount"] <= limit[0])

    def _role_records(self, hid: int, person: str, entries: Sequence[str]) -> None:
        """Every other person on the hypothesis's entries: did_their_job when routine or within rights, else open."""
        by_label = {label: role for role, labels in CONFIG["role_labels"].items() for label in labels}  # type: ignore[union-attr]
        subject_labels = set(cfg_list("subject_labels"))
        out: Dict[Tuple[str, str], Tuple[str, str]] = {}

        def put(pid: str, role: str, verdict: str, reason: str) -> None:
            if (pid, role) not in out or (verdict == "open" and out[(pid, role)][0] != "open"):
                out[(pid, role)] = (verdict, reason)

        for entry in entries:
            row = self.entry(entry)
            busy = set(self.acts_on[entry]) | self.sod_people[entry] | set(self.s2_on[entry])
            for column, role, key in (("preparer_id", "ledger preparer", "prepare"),
                                      ("approver_id", "ledger approver", "approve"),
                                      ("employee_id", "ledger employee", "")):
                pid = row[column] if row is not None else None
                if not pid or pid == person:
                    continue
                right = self._has_right(pid, key)
                if pid in busy:
                    put(pid, role, "open", f"{entry}: has a non-routine act or benefit link of their own")
                elif not key:
                    put(pid, role, "did_their_job", f"{entry}: the entry pays or concerns this person")
                elif key == "approve" and self._within_limit(pid, row):
                    put(pid, role, "did_their_job", f"{entry}: amount is within the role's approval limit")
                elif right:
                    put(pid, role, "did_their_job", f"{entry}: the role holds the right '{right}'")
                else:
                    put(pid, role, "open", f"{entry}: no access right or approval limit found for this role")
            for d in self.entry_docs.get(entry, []):
                for f in d.fields:
                    pid = f.person_id
                    if not pid or pid == person:
                        continue
                    key = by_label.get(f.nl, "")
                    role = key or f.nl
                    n, named, _blank = self.stats[(d.kind, f.nl)]
                    right = self._has_right(pid, key)
                    acted = any(a.doc.id == d.id and a.field.id == f.id for a in self.acts_on[entry].get(pid, []))
                    if pid in busy and (acted or pid in self.sod_people[entry] or pid in self.s2_on[entry]):
                        put(pid, role, "open", f"{entry}: has a non-routine act or benefit link of their own")
                    elif f.nl in subject_labels:
                        put(pid, role, "did_their_job", f"{d.kind}: the document is about this person")
                    elif not key and not self.is_actor_label(f.nl):
                        put(pid, "mentioned", "did_their_job",
                            f"{d.kind}: named in '{f.label}', a field that records no act by this person")
                    elif key == "approve" and self._within_limit(pid, row):
                        put(pid, role, "did_their_job", f"{d.kind}: amount is within the role's approval limit")
                    elif self.field_class(d.kind, f.nl) == "routine":
                        put(pid, role, "did_their_job",
                            f"{d.kind}: routine field, names a person in {named} of {n} documents")
                    elif right:
                        put(pid, role, "did_their_job", f"{d.kind}: the role holds the right '{right}'")
                    else:
                        put(pid, role, "open", f"{d.kind}: '{f.label}' is not a routine field and no matching"
                                               f" access right was found")
        for (pid, role), (verdict, reason) in sorted(out.items()):
            ev.set_role_record(self.con, hid, pid, role, verdict, reason)
            self.role_counts[verdict] += 1

    # ------------------------------------------------------------------ run
    def run(self) -> None:
        unparsed = sum(1 for d in self.docs.values() if not d.parsed)
        if unparsed:
            self.skip(f"all rules: {unparsed} of {len(self.docs)} documents have no parsed fields (PDF or image)")
        found = self.collect_acts()
        self.write_acts(found)
        self.clear_impersonated()
        self.self_dealing()
        self.collisions()
        self.link_actors()
        self.contradictions()
        self.incentives()
        self.reused_receipts()
        self.shared_counterparty_accounts()
        self.switched_and_restored()
        self.paid_after_leave()
        self.second_pass()


# ---------------------------------------------------------------------------- verification
_CLAIM_COLS = ("id", "hypothesis_id", "kind", "slot", "entry_number", "document_id", "field_label",
               "field_value", "source")


def verify_claim(con: sqlite3.Connection, evidence_row) -> Tuple[bool, str]:
    """Re-check a slot claim against doc_field: document held, label and value present, person on the field.

    `evidence_row` is an evidence row as a sqlite3.Row or a mapping (columns of _CLAIM_COLS). Rows that
    are not S1..S3 claims pass. S1 also needs the hypothesis person's id on that exact field.
    """
    row = {c: evidence_row[c] for c in _CLAIM_COLS}
    if row["slot"] not in DOC_SLOTS:
        return True, "not a document slot claim"
    if row["source"] != "doc" or not row["document_id"]:
        return False, "no document cited"
    if not con.execute("SELECT 1 FROM document WHERE document_id = ?", (row["document_id"],)).fetchone():
        return False, f"document {row['document_id']} is not held"
    if row["entry_number"] and not con.execute(
            "SELECT 1 FROM entry_document WHERE entry_number = ? AND document_id = ?",
            (row["entry_number"], row["document_id"])).fetchone():
        return False, f"entry {row['entry_number']} is not linked to document {row['document_id']}"
    if not row["field_label"]:
        return False, "no field cited"
    cells = con.execute("SELECT value, person_id FROM doc_field WHERE document_id = ? AND label = ?",
                        (row["document_id"], row["field_label"])).fetchall()
    if not cells:
        return False, f"label '{row['field_label']}' is not on document {row['document_id']}"
    matching = [c for c in cells if (c[0] or "") == (row["field_value"] or "")]
    if not matching:
        return False, f"value of '{row['field_label']}' on the document is not '{row['field_value']}'"
    if row["slot"] == "S1":
        person = con.execute("SELECT person_id FROM hypothesis WHERE id = ?", (row["hypothesis_id"],)).fetchone()
        pattern = load.person_id_pattern(con)
        if person is None or not any(c[1] == person[0] or person[0] in pattern.findall(c[0] or "") for c in matching):
            return False, f"person {person[0] if person else '?'} is not named on '{row['field_label']}'"
    return True, "ok"


def failed_claims(con: sqlite3.Connection) -> List[Tuple[int, int, str, str]]:
    """Every S1..S3 claim in the evidence table that does not verify: (evidence id, hypothesis, kind, why)."""
    old = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute(f"SELECT {', '.join(_CLAIM_COLS)} FROM evidence WHERE slot IN ('S1','S2','S3')"
                           " ORDER BY id").fetchall()
        return [(r["id"], r["hypothesis_id"], r["kind"], why) for r in rows
                for ok, why in [verify_claim(con, r)] if not ok]
    finally:
        con.row_factory = old


# ---------------------------------------------------------------------------- CLI
def run(con: sqlite3.Connection) -> Engine:
    """Run every document rule on an open database and return the engine with its counters."""
    engine = Engine(con)
    engine.run()
    return engine


def summary(con: sqlite3.Connection, engine: Engine) -> str:
    """Short text report: rules fired, hypotheses, slots, vetoes, failed claims, what could not be evaluated."""
    out = [f"documents {len(engine.docs)}, linked entries {len(engine.entry_docs)}, evidence rows written"
           f" {engine.new_rows} new, {sum(engine.fired.values()) - engine.new_rows} already stored",
           "rules fired by kind:"]
    out += [f"  {kind:<34} {count}" for kind, count in sorted(engine.fired.items())] or ["  none"]
    results = {r.hypothesis_id: r for r in ev.rank(con)} if engine.touched else {}
    touched = [results[h] for h in sorted(engine.touched) if h in results]
    out.append(f"hypotheses touched: {len(touched)}")
    for r in sorted(touched, key=lambda r: (-r.score_db, r.hypothesis_id)):
        slots = " ".join(f"{s}{'+' if r.slots[s].filled else '-'}" for s in ev.SLOTS)
        out.append(f"  [{r.hypothesis_id}] {engine.name(r.person_id)} x {r.act}" + (f" x {r.party}" if r.party else "")
                   + f": {r.score_db:+.1f} dB, {slots}, {r.status}")
    out.append("slots filled: " + ", ".join(f"{s} on {sum(1 for r in touched if r.slots[s].filled)}" for s in ev.SLOTS))
    out.append(f"role records: {engine.role_counts['did_their_job']} did_their_job, {engine.role_counts['open']} open")
    out.append(f"vetoes: {len(engine.vetoes)}")
    out += [f"  [{hid}] {kind}: {text}" for hid, kind, text in engine.vetoes]
    out.append(f"S4 not filled for lack of documents: {len(engine.pending)}")
    out += [f"  [{hid}] missing {text}" for hid, text in engine.pending]
    out += [f"  WARNING [{hid}] has an innocence_checked row from an earlier run, but a check now lacks: {text}."
            f" Do not accuse on this S4" for hid, text in engine.stale]
    failed = failed_claims(con)
    out.append(f"claims that failed verification: {len(failed)}")
    out += [f"  evidence {eid} (hypothesis {hid}, {kind}): {why}" for eid, hid, kind, why in failed]
    out.append(f"could not evaluate: {len(engine.skipped)} kinds of gap")
    for what, count in sorted(engine.skipped.items()):
        examples = engine.examples.get(what)
        out.append(f"  {count:>4} x {what}" + (f"  e.g. {'; '.join(examples)}" if examples else ""))
    return "\n".join("".join(ch if ch.isprintable() or ch == "\n" else " " for ch in line) for line in out)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m engine.detect_docs", description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset", help="folder under data/, e.g. practice")
    args = parser.parse_args(argv)
    if not db.db_path(args.dataset).exists():
        print(f"no database at {db.db_path(args.dataset)}: run the loader first", file=sys.stderr)
        return 1
    con = db.connect(args.dataset)
    try:
        if not con.execute("SELECT 1 FROM doc_field LIMIT 1").fetchone():
            print("no parsed documents yet: run python3 -m engine.docparse first")
            return 0
        engine = run(con)
        print(summary(con, engine))
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
