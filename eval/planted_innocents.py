"""Planted-innocent cases: every person here is innocent by design, so nobody may come out accusable.

Each case builds a tiny in-memory dataset around an innocent look-alike (a clerk keying invoices as her
job, a household account, a namesake account holder, a shared office address, a declared interest, a
covering delegation, ...) and runs engine.detect_docs + engine.evidence on it. No practice data, no
network. Written by the adversarial false-accusation review of 28 Nov; extend it whenever a new rule
can fill S2 or S3.

Run:  python3 eval/planted_innocents.py [-v] [case letters...]     exit 1 when anyone is accusable
"""
import io
import contextlib
import sqlite3
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from engine import db, detect_docs as dd, evidence as ev  # noqa: E402

ACCUSABLE = []   # (case title, person id) of every accusable result

A, B, C, D, M = "p-00001", "p-00002", "p-00003", "p-00004", "p-00005"
NAMES = {A: "Ann A. Alpha", B: "Bob B. Beta", C: "Cy C. Gamma", D: "Di D. Delta", M: "Max M. Manager"}


class Case:
    def __init__(self, title: str, roles=None) -> None:
        self.title = title
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        roles = roles or {}
        self.con.executemany("INSERT INTO person (person_id, name, role) VALUES (?, ?, ?)",
                             [(p, n, roles.get(p, "clerk")) for p, n in NAMES.items()] +
                             [(f"p-{i:05d}", f"Filler {i}", None) for i in range(6, 60)])
        self.n = 0

    def entry(self, number, kind="ap_invoice", party="Acme Ltd", date="2025-03-10", amount=100.0,
              preparer=None, approver=None, employee=None, ref="INV-1", party_id=None):
        self.con.execute(
            "INSERT INTO entry (entry_number, posting_date, source, amount, preparer_id, approver_id, party_name,"
            " ref, employee_id, memo_kind, party_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (number, date, "Any", amount, preparer, approver, party, ref, employee, kind, party_id))
        return number

    def doc(self, kind, fields, entries=()):
        self.n += 1
        doc_id = f"doc-{self.n:03d}"
        self.con.execute("INSERT INTO document (document_id, kind, filename, parsed) VALUES (?,?,?,1)",
                         (doc_id, kind, doc_id + ".html"))
        for number in entries:
            self.con.execute("INSERT INTO entry_document VALUES (?, ?)", (number, doc_id))
        pattern = dd.load.PERSON_ID_RE
        for f in fields:
            label, value = f[0], f[1]
            row = f[2] if len(f) > 2 else None
            section = f[3] if len(f) > 3 else ""
            ids = pattern.findall(value or "") or [None]
            for pid in ids:        # like docparse.expand: one row per person id
                self.con.execute("INSERT INTO doc_field (document_id, section, row_index, label, value, person_id)"
                                 " VALUES (?,?,?,?,?,?)", (doc_id, section, row, label, value, pid))
        return doc_id

    def blanks(self, kind, label, count=5):
        for _ in range(count):
            self.doc(kind, [(label, "None recorded")])

    def disclosure(self, filed="2020-01-01", person=M, supplier="Unrelated Co", supplier_id=None):
        self.con.execute("INSERT INTO disclosure VALUES (?, ?, ?, ?, 'x')", (filed, person, supplier, supplier_id))

    def free(self, person, act, party, kind, group):
        hid = ev.get_or_create_hypothesis(self.con, person, act, party)
        ev.add_evidence(self.con, hid, kind, group, source="free")

    def run(self, show=None, verbose=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            eng = dd.run(self.con)
        print(f"\n=== {self.title}")
        res = ev.rank(self.con, culprits=6)
        ACCUSABLE.extend((self.title, r.person_id) for r in res if r.status == "accusable")
        for r in res:
            if show and r.person_id not in show:
                continue
            slots = " ".join(f"{s}{'+' if r.slots[s].filled else '-'}" for s in ev.SLOTS)
            print(f"  [{r.hypothesis_id}] {NAMES.get(r.person_id, r.person_id)} ({r.person_id}) x {r.act} x {r.party!r}:"
                  f" {slots} {r.status}")
            if verbose:
                for b in r.breakdown:
                    if b.slot != "none" or b.kind.startswith("veto") or b.kind == "innocence_pending":
                        row = self.con.execute("SELECT entry_number, document_id, field_label, field_value, note FROM evidence WHERE id=?", (b.evidence_id,)).fetchone()
                        print(f"      {b.evidence_id} {b.kind} slot={b.slot} {row[0]} {row[1]} {row[2]!r}={row[3]!r}"
                              + (f" note={row[4][:150]!r}" if row[4] else ""))
        failed = dd.failed_claims(self.con)
        if failed:
            print("  FAILED CLAIMS:", failed)
        return eng, res


# ------------------------------------------------------------------ (a) AP clerk keys every invoice
def case_a():
    c = Case("(a1) AP clerk A prepares every invoice; supplier invoice/PO amounts disagree on one (fraud by nobody named)")
    c.disclosure()
    for i in range(6):
        e = c.entry(f"GJ-{i}", ref=f"INV-{i}", preparer=A, approver=M, amount=100.0 + i)
        c.doc("ap_voucher", [("Journal entry", e), ("Prepared by", f"{NAMES[A]} ({A})"),
                             ("Approved by", f"{NAMES[M]} ({M})"), ("Duplicate check overridden by", "None recorded")], (e,))
    c.doc("purchase_order", [("Order total", "USD 100.00")], ("GJ-0",))
    c.doc("supplier_invoice", [("Total due", "USD 150.00")], ("GJ-0",))
    c.free(A, "payables", "Acme Ltd", "preparer_on_entries", "free:prep:A")
    c.free(M, "payables", "Acme Ltd", "approver_on_entries", "free:appr:M")
    c.run(verbose=True)

    c = Case("(a2) clerk A keys every beneficiary account manually (her job); vendor master shows a different account")
    c.disclosure()
    c.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Remittance account", "ACCT-1", 0)])
    for i in range(3):
        e = c.entry(f"GJ-{i}", kind="ap_payment", ref=f"INV-{i}", preparer=A, approver=M)
        c.doc("payment_instruction", [("Journal entry", e), ("Supplier", "Acme Ltd (supplier-1)"),
                                      ("Beneficiary account", "ACCT-2" if i == 0 else "ACCT-1"),
                                      ("Beneficiary account keyed manually by", f"{NAMES[A]} ({A})")], (e,))
    c.free(A, "payables", "Acme Ltd", "preparer_on_entries", "free:prep:A")
    c.run(verbose=True)

    c = Case("(a3) clerk A: 'Payment method: manual cheque' + 'Payment entered by A' (routine manual payment)")
    c.disclosure()
    e = c.entry("GJ-1", kind="ap_payment", preparer=A, approver=M)
    c.doc("payment_record", [("Journal entry", e), ("Payment method", "manual cheque"),
                             ("Payment entered by", f"{NAMES[A]} ({A})")], (e,))
    c.run(verbose=True)

    c = Case("(a4) policy-style label containing a bypass word names a routine role holder")
    c.disclosure()
    e = c.entry("GJ-1", kind="ap_invoice", preparer=A, approver=M)
    c.doc("ap_voucher", [("Journal entry", e), ("Manual journal reviewer", f"{NAMES[A]} ({A})")], (e,))
    c.run(verbose=True)


# ------------------------------------------------------------------ (b) approver shown clean papers
def case_b():
    c = Case("(b1) clerk A overrides duplicate check; approver B shown clean papers")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=B)
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.doc("approval_record", [("Journal entry", e), ("Shown to the approver", "supplier invoice INV-1", 0),
                              ("Shown to the approver", "purchase order PO-1", 1)], (e,))
    c.free(B, "payables", "Acme Ltd", "approver_on_entries", "free:appr")
    c.run(verbose=True)

    c = Case("(b2) as b1 but a clean paper's wording contains a flag word ('three-way match: no exceptions')")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=B)
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.doc("approval_record", [("Journal entry", e), ("Shown to the approver", "supplier invoice INV-1", 0),
                              ("Shown to the approver", "three-way match report: no exceptions", 1)], (e,))
    c.blanks("release_form", "Released by")
    c.doc("release_form", [("Journal entry", e), ("Released by", f"{NAMES[B]} ({B})")], (e,))  # B's routine release, rare field
    c.free(B, "payables", "Acme Ltd", "approver_on_entries", "free:appr")
    c.run(verbose=True)


# ------------------------------------------------------------------ (c) declared interest
def case_c():
    def base(title, disc_name, disc_id, party_id, filed="2020-01-01"):
        c = Case(title)
        e = c.entry("GJ-1", preparer=A, approver=M, party_id=party_id)
        c.doc("personnel_file", [("Person ID", C), ("Home address", "9 Elm Road; Tolland")])
        c.doc("registry", [("Entity", "Acme Ltd"), ("Registered address", "9 Elm Road, Tolland"),
                           ("Name", NAMES[C], 0, "Directors and officers")], (e,))
        c.doc("purchase_order", [("Journal entry", e), ("Requested by", f"{NAMES[C]} ({C})")], (e,))
        c.doc("goods_receipt", [("Journal entry", e), ("Accepted by", f"{NAMES[C]} ({C})"),
                                ("Stores log entry", "None recorded", 0), ("Logged by", "-", 0)], (e,))
        c.disclosure(filed=filed, person=C, supplier=disc_name, supplier_id=disc_id)
        return c
    base("(c1) C declared interest in 'Acme Ltd' (2020) before first invoice; C requests+accepts", "Acme Ltd", None, None).run(show=[C], verbose=True)
    base("(c2) same, register spells supplier 'Acme Limited', supplier_id given but entry.party_id unresolved",
         "Acme Limited", "supplier-1", None).run(show=[C], verbose=True)
    base("(c3) same, register spells 'Acme Limited' and ids match", "Acme Limited", "supplier-1", "supplier-1").run(show=[C])


# ------------------------------------------------------------------ (d) delegated approver
def case_d():
    def base(title, deleg=True, limit=None, extra_s1=False, amount=100.0):
        c = Case(title, roles={D: "analyst"})
        if limit is not None:
            c.con.execute("INSERT INTO role_limit VALUES ('analyst', 'Analyst', ?, '')", (limit,))
        c.disclosure()
        e = c.entry("GJ-1", kind="wire", preparer=B, approver=D, amount=amount)
        if deleg:
            c.con.execute("INSERT INTO delegation VALUES (?, ?, '2025-01-01', '2025-12-31', 'payments')", (M, D))
        c.doc("voucher", [("Journal entry", e), ("Approval route", "override"),
                          ("Approval recorded by", f"{NAMES[D]} ({D})")], (e,))
        if extra_s1:
            c.blanks("wire_form", "Released by")
            c.doc("wire_form", [("Journal entry", e), ("Released by", f"{NAMES[D]} ({D})")], (e,))
        return c
    base("(d1) delegated approver D, within delegation, not own entry").run(show=[D], verbose=True)
    base("(d2) delegation register NOT loaded (empty table)", deleg=False).run(show=[D], verbose=True)
    base("(d3) delegation covers, amount above delegate's own role limit (delegation conveys delegator's authority)",
         limit=50.0).run(show=[D], verbose=True)
    base("(d4) delegation covers, but D also has a non-approval S1 (routine release, rare field)",
         extra_s1=True).run(show=[D], verbose=True)


# ------------------------------------------------------------------ (e) honest duplicate voided
def case_e():
    c = Case("(e1) honest duplicate E2 voided by adjustment E3 that clerk A prepared; all three held")
    c.disclosure()
    c.entry("GJ-1", preparer=A, approver=M, ref="INV-1", date="2025-03-10")
    c.entry("GJ-2", preparer=A, approver=M, ref="INV-1", date="2025-03-12")
    c.entry("GJ-3", kind="ap_adjustment", preparer=A, approver=M, ref="INV-1", date="2025-03-20")
    c.doc("ap_voucher", [("Journal entry", "GJ-2"), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], ("GJ-2",))
    c.doc("ap_voucher", [("Journal entry", "GJ-1"), ("Prepared by", f"{NAMES[A]} ({A})")], ("GJ-1",))
    c.doc("ap_adjustment_note", [("Adjustment journal", "GJ-3"), ("Prepared by", f"{NAMES[A]} ({A})"),
                                 ("Reason", "duplicate of INV-1 voided")], ("GJ-3",))
    c.run(show=[A], verbose=True)

    c = Case("(e2) same but only E2 held (adjustment E3 only in ledger)")
    c.disclosure()
    c.entry("GJ-1", preparer=A, approver=M, ref="INV-1", date="2025-03-10")
    c.entry("GJ-2", preparer=A, approver=M, ref="INV-1", date="2025-03-12")
    c.entry("GJ-3", kind="ap_adjustment", preparer=A, approver=M, ref="INV-1", date="2025-03-20")
    c.doc("ap_voucher", [("Journal entry", "GJ-2"), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], ("GJ-2",))
    c.run(show=[A])

    c = Case("(e3) duplicate refunded by supplier: refund booked as memo_kind 'supplier_refund' with ref 'RF-9' and partial-fee amount")
    c.disclosure()
    c.entry("GJ-1", preparer=A, approver=M, ref="INV-1", date="2025-03-10")
    c.entry("GJ-2", preparer=A, approver=M, ref="INV-1", date="2025-03-12")
    c.entry("GJ-3", kind="supplier_refund", preparer=None, approver=None, ref="RF-9", date="2025-04-02", amount=99.0)
    c.doc("ap_voucher", [("Journal entry", "GJ-2"), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], ("GJ-2",))
    c.run(show=[A], verbose=True)


# ------------------------------------------------------------------ (f) own bank change
def case_f():
    def base(title, mail_on_entry=True, changed_by=A):
        c = Case(title)
        c.disclosure()
        c.entry("GJ-1", kind="payroll", party="", employee=B, preparer=A)
        c.blanks("history", "Changed by")
        c.doc("history", [("Journal entry", "GJ-1"), ("Changed by", f"{NAMES[changed_by]} ({changed_by})", 0),
                          ("Record", B, 0), ("Old value", "ACCT-1", 0), ("New value", "ACCT-2", 0)], ("GJ-1",))
        c.doc("payslip", [("Person ID", B), ("Paid to account", "ACCT-2")], ("GJ-1",))
        c.doc("bank_change_register", [("Person ID", B), ("Old account", "ACCT-1", 0), ("New account", "ACCT-2", 0),
                                       ("Request", "BCR-9", 0)], ("GJ-1",))
        c.doc("account_holder", [("Account", "ACCT-2"), ("Account holder", NAMES[B]), ("Holder address", "9 Elm Road"),
                                 ("First payment", "GJ-1")], ("GJ-1",))
        c.doc("mail", [("From", f"{NAMES[B]} ({B})", 0), ("Body", "New bank details, ref BCR-9", 0)],
              ("GJ-1",) if mail_on_entry else ("GJ-99",))
        return c
    base("(f1) HR clerk A keys B's change; BCR ref, B's own mail, holder = B").run(verbose=True)
    base("(f2) B changed own account (self-service)", changed_by=B).run(verbose=True)
    c = base("(f3) as f1 but B's mail is held on another entry (bank-change request entry), not the payroll entry",
             mail_on_entry=False)
    c.entry("GJ-99", kind="payroll", party="", employee=B, date="2025-02-01")
    c.run(verbose=True)


# ------------------------------------------------------------------ (g) surname / namesakes
def case_g():
    for title, owner, addr in [
        ("(g1) registry owner shares only the surname", "Zed Beta", "77 Far Lane, Away"),
        ("(g2) registry owner same first+last, different middle initial", "Bob Q. Beta", "77 Far Lane, Away"),
        ("(g3) registry owner same first+last, no middle initial", "Bob Beta", "77 Far Lane, Away"),
        ("(g4) exact namesake, different address", "Bob B. Beta", "77 Far Lane, Away"),
    ]:
        c = Case(title)
        c.disclosure()
        e = c.entry("GJ-1", preparer=B, approver=M)
        c.doc("personnel_file", [("Person ID", B), ("Home address", "9 Elm Road; Tolland")])
        c.doc("registry", [("Entity", "Acme Ltd"), ("Registered address", addr), ("Name", owner, 0, "Shareholders")], (e,))
        c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[B]} ({B})")], (e,))
        c.run(show=[B])

    c = Case("(g5) exact-name namesake holds the supplier's bank account (different address); B keys payments manually")
    c.disclosure()
    c.doc("personnel_file", [("Person ID", B), ("Home address", "9 Elm Road; Tolland")])
    c.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Remittance account", "ACCT-1", 0)])
    e = c.entry("GJ-1", kind="ap_payment", preparer=B, approver=M)
    c.doc("payment_instruction", [("Journal entry", e), ("Supplier", "Acme Ltd (supplier-1)"),
                                  ("Beneficiary account", "ACCT-7"),
                                  ("Beneficiary account keyed manually by", f"{NAMES[B]} ({B})")], (e,))
    c.doc("account_holder", [("Account", "ACCT-7"), ("Account holder", NAMES[B]), ("Holder address", "77 Far Lane; Away"),
                             ("First payment", e)], (e,))
    c.run(show=[B], verbose=True)


# ------------------------------------------------------------------ (h) household
def case_h():
    c = Case("(h1) B's emergency contact (spouse, not staff) lives at B's own address; nothing else")
    c.disclosure()
    c.entry("GJ-1", kind="payroll", party="", employee=B, preparer=A)
    c.doc("personnel_file", [("Person ID", B), ("Home address", "9 Elm Road; Tolland"), ("Payroll account", "ACCT-1"),
                             ("Contact", "Rex R. Relative", 0, "Emergency contacts and household"),
                             ("Address", "9 Elm Road; Tolland", 0, "Emergency contacts and household")], ("GJ-1",))
    c.doc("account_holder", [("Account", "ACCT-1"), ("Account holder", NAMES[B]), ("Holder address", "9 Elm Rd, Tolland"),
                             ("First payment", "GJ-1")], ("GJ-1",))
    c.run(verbose=True)

    # household member who is ALSO staff (C, payroll clerk), innocent; plus an unrelated contradiction on D's payroll
    def spouse(title, joint=False, s3=True):
        c = Case(title)
        c.disclosure()
        c.entry("GJ-1", kind="payroll", party="", employee=B, preparer=C)
        c.entry("GJ-2", kind="payroll", party="", employee=D, preparer=C, date="2025-03-11")
        c.entry("GJ-3", kind="payroll", party="", employee=A, preparer=C, date="2025-03-12")
        c.doc("personnel_file", [("Person ID", B), ("Home address", "9 Elm Road; Tolland"),
                                 ("Payroll account", "ACCT-J" if joint else "ACCT-1"),
                                 ("Contact", NAMES[C], 0, "Emergency contacts and household"),
                                 ("Address", "9 Elm Road; Tolland", 0, "Emergency contacts and household")], ("GJ-1",))
        c.doc("personnel_file", [("Person ID", C), ("Home address", "9 Elm Road; Tolland"),
                                 ("Payroll account", "ACCT-J" if joint else "ACCT-3")])
        if not joint:
            c.doc("account_holder", [("Account", "ACCT-1"), ("Account holder", NAMES[B]),
                                     ("Holder address", "9 Elm Road; Tolland"), ("First payment", "GJ-1")], ("GJ-1",))
        # C's routine edit of A's hours: change log where 'Changed by' is usually blank
        c.blanks("history", "Changed by")
        c.doc("history", [("Journal entry", "GJ-3"), ("Changed by", f"{NAMES[C]} ({C})", 0), ("Record", A, 0),
                          ("Field", "hours", 0), ("Old value", "160", 0), ("New value", "168", 0)], ("GJ-3",))
        if s3:   # D's payroll account held by someone else (D's problem, C only prepared the run)
            c.doc("payslip", [("Person ID", D), ("Paid to account", "ACCT-4"), ("Prepared by", f"{NAMES[C]} ({C})")], ("GJ-2",))
            c.doc("account_holder", [("Account", "ACCT-4"), ("Account holder", "Una Known"),
                                     ("Holder address", "1 Far St"), ("First payment", "GJ-2")], ("GJ-2",))
        c.free(C, "payroll", "", "preparer_on_entries", "free:prep:C")
        return c
    spouse("(h2) spouse C is also staff (payroll clerk) at the same address; B's own salary account at their home").run(verbose=True)
    spouse("(h3) spouses B and C share a joint payroll account", joint=True).run(verbose=True)


# ------------------------------------------------------------------ own variants
def case_x():
    c = Case("(x1) person named in a 'Cc' field of correspondence that is usually blank")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=M)
    for _i in range(5):
        c.doc("entry_correspondence", [("From", f"{NAMES[A]} ({A})", 0), ("To", f"{NAMES[M]} ({M})", 0), ("Cc", "-", 0),
                                       ("Body", "status?", 0)])
    c.doc("entry_correspondence", [("From", f"{NAMES[A]} ({A})", 0), ("To", f"{NAMES[M]} ({M})", 0),
                                   ("Cc", f"{NAMES[B]} ({B})", 0), ("Body", "FYI", 0)], (e,))
    c.run(show=[B], verbose=True)

    c = Case("(x2) person id inside the free-text body of a message (body usually has no id)")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=M)
    for _i in range(5):
        c.doc("entry_correspondence", [("From", f"{NAMES[A]} ({A})", 0), ("Body", "please pay", 0)])
    c.doc("entry_correspondence", [("From", f"{NAMES[A]} ({A})", 0),
                                   ("Body", f"I asked {NAMES[B]} ({B}) to check it", 0)], (e,))
    c.run(show=[B], verbose=True)

    c = Case("(x3) personnel file section 'Work location' with 'Address' = company office; supplier invoice bills to the office")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=M)
    c.doc("personnel_file", [("Person ID", A), ("Home address", "5 Home St; Tolland"),
                             ("Address", "7751 Birch Road; Wexcombe", 0, "Work location")])
    c.doc("supplier_invoice", [("Journal entry", e), ("Supplier", "Acme Ltd"),
                               ("Billing address", "7751 Birch Road; Wexcombe")], (e,))
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.run(show=[A], verbose=True)

    c = Case("(x4) registry extract held on two entries of DIFFERENT suppliers (same doc id returned twice)")
    c.disclosure()
    e1 = c.entry("GJ-1", party="Acme Ltd", preparer=B)
    e2 = c.entry("GJ-2", party="Other Co", preparer=B, ref="INV-2")
    c.doc("personnel_file", [("Person ID", B), ("Home address", "9 Elm Road; Tolland")])
    c.doc("registry", [("Entity", "Acme Ltd"), ("Registered address", "9 Elm Road, Tolland"),
                       ("Name", NAMES[B], 0, "Members")], (e1, e2))
    c.run(show=[B], verbose=True)

    c = Case("(x5) many staff share one address string (company housing / c-o office) as home address; supplier registered there")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=M)
    for p in (A, B, C, D):
        c.doc("personnel_file", [("Person ID", p), ("Home address", "Staff Housing Block A; Wexcombe")])
    c.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Registered address", "Staff Housing Block A, Wexcombe", 0)], (e,))
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.run(verbose=True)

    c = Case("(x6) disclosure filed_on unparseable (NULL) next to a valid one -> crash?")
    c.disclosure(filed=None, person=A, supplier="Acme Ltd")
    c.disclosure(filed="2020-01-01", person=A, supplier="Acme Ltd")
    e = c.entry("GJ-1", preparer=A, approver=M)
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    try:
        c.run(show=[A])
    except Exception as exc:
        print("  CRASH:", type(exc).__name__, exc)

    c = Case("(x7) veto doc exists but not held: approval record not held -> S4 must stay open")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=B)
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.blanks("release_form", "Released by")
    c.doc("release_form", [("Journal entry", e), ("Released by", f"{NAMES[B]} ({B})")], (e,))
    c.run(show=[B], verbose=True)

    c = Case("(x8) approver's S1 on one entry; flag on another entry of same supplier where approval record shows clean papers")
    c.disclosure()
    e1 = c.entry("GJ-1", preparer=A, approver=B)
    e2 = c.entry("GJ-2", preparer=A, approver=B, ref="INV-2")
    c.doc("ap_voucher", [("Journal entry", e1), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e1,))
    c.doc("approval_record", [("Journal entry", e1), ("Shown to the approver", "supplier invoice INV-1", 0)], (e1,))
    c.blanks("release_form", "Released by")
    c.doc("release_form", [("Journal entry", e2), ("Released by", f"{NAMES[B]} ({B})")], (e2,))
    c.run(show=[B], verbose=True)


# ------------------------------------------------------------------ follow-up cases from the review
def case_y():
    c = Case("(g5b) namesake account holder (different address) + master linked + B keys payments manually")
    c.disclosure()
    c.doc("personnel_file", [("Person ID", B), ("Home address", "9 Elm Road; Tolland")])
    e = c.entry("GJ-1", kind="ap_payment", preparer=B, approver=M)
    c.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Remittance account", "ACCT-1", 0)], (e,))
    c.doc("payment_instruction", [("Journal entry", e), ("Supplier", "Acme Ltd (supplier-1)"), ("Beneficiary account", "ACCT-7"),
                                  ("Beneficiary account keyed manually by", f"{NAMES[B]} ({B})")], (e,))
    c.doc("account_holder", [("Account", "ACCT-7"), ("Account holder", NAMES[B]), ("Holder address", "77 Far Lane; Away"),
                             ("First payment", e)], (e,))
    c.run(show=[B], verbose=True)

    c = Case("(x5b) staff share a common address string; supplier registered there; clerk A overrides dup check; PO/invoice differ")
    c.disclosure()
    e = c.entry("GJ-1", preparer=A, approver=M)
    for p in (A, B, C, D):
        c.doc("personnel_file", [("Person ID", p), ("Home address", "Staff Housing Block A; Wexcombe")])
    c.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Registered address", "Staff Housing Block A, Wexcombe", 0)], (e,))
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.doc("purchase_order", [("Order total", "USD 100.00")], (e,))
    c.doc("supplier_invoice", [("Total due", "USD 150.00")], (e,))
    c.run(show=[A])

    # stale S4: run 1 writes S4; run 2 brings a bank-change S1 whose register is not held
    c = Case("(s1) stale S4: run 1 clean -> S4; run 2 adds A's change of B's bank account with no register held")
    c.disclosure()
    c.entry("GJ-1", kind="payroll", party="", employee=D, preparer=A)
    c.entry("GJ-2", kind="payroll", party="", employee=B, preparer=A, date="2025-04-10")
    c.blanks("history", "Changed by")
    c.doc("history", [("Journal entry", "GJ-1"), ("Changed by", f"{NAMES[A]} ({A})", 0), ("Record", D, 0),
                      ("Field", "hours", 0), ("Old value", "160", 0), ("New value", "168", 0)], ("GJ-1",))
    c.run(show=[A])
    c.doc("payslip", [("Person ID", B), ("Paid to account", "ACCT-2")], ("GJ-2",))
    c.doc("history", [("Journal entry", "GJ-2"), ("Changed by", f"{NAMES[A]} ({A})", 0), ("Record", B, 0),
                      ("Field", "payroll_bank_ref", 0), ("Old value", "ACCT-1", 0), ("New value", "ACCT-2", 0)], ("GJ-2",))
    eng, _ = c.run(show=[A], verbose=True)
    print("  engine.pending:", eng.pending, " stale:", eng.stale)

    c = Case("(c4) interest declared ON the day of the first invoice")
    e = c.entry("GJ-1", preparer=A, approver=M, date="2025-03-10")
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.disclosure(filed="2025-03-10", person=A, supplier="Acme Ltd")
    c.run(show=[A])

    c = Case("(c5) interest declared before the first invoice, but the declarer is on the hypothesis only via a sister supplier name variant in the ledger ('ACME LTD.')")
    e = c.entry("GJ-1", preparer=A, approver=M, date="2025-03-10", party="ACME LTD.")
    c.doc("ap_voucher", [("Journal entry", e), ("Duplicate check overridden by", f"{NAMES[A]} ({A})")], (e,))
    c.disclosure(filed="2020-01-01", person=A, supplier="Acme Ltd")
    c.run(show=[A])


def case_z():
    c = Case("(d5) delegated approver D: voucher override + the change-history row logging the same approval (practice 1475 layout)")
    c.disclosure()
    e = c.entry("GJ-1", kind="wire", preparer=B, approver=D)
    c.con.execute("INSERT INTO delegation VALUES (?, ?, '2025-01-01', '2025-12-31', 'standing journal approval')", (M, D))
    c.doc("journal_voucher", [("Journal entry", e), ("Prepared by", f"{NAMES[B]} ({B})"), ("Approved by", f"{NAMES[D]} ({D})"),
                              ("Approval route", "override"), ("Approval recorded by", f"{NAMES[D]} ({D})")], (e,))
    c.blanks("entry_change_history", "Changed by")
    c.doc("entry_change_history", [("Journal entry", e), ("Changed by", f"{NAMES[D]} ({D})", 0), ("Record", e, 0),
                                   ("Field", "approval", 0), ("Old value", "pending", 0), ("New value", f"approved as {D}", 0)], (e,))
    c.run(show=[D], verbose=True)


def main(argv) -> int:
    verbose = "-v" in argv
    which = [a for a in argv if a != "-v"] or ["a", "b", "c", "d", "e", "f", "g", "h", "x", "y", "z"]
    for w in which:
        if verbose:
            globals()[f"case_{w}"]()
        else:
            with contextlib.redirect_stdout(io.StringIO()):
                globals()[f"case_{w}"]()
    if ACCUSABLE:
        print(f"FAIL: {len(ACCUSABLE)} planted innocent(s) accusable:")
        for title, pid in ACCUSABLE:
            print(f"  {pid} in {title}")
        return 1
    print(f"OK: no planted innocent is accusable (case groups: {' '.join(which)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
