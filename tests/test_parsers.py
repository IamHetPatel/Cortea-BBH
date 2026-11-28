"""Gate 0 Parser tests: all 88 Practice records + all 8 field_guide files + edge quirks."""

from __future__ import annotations

from pathlib import Path

from tickmark.parsers.csv_parser import parse_csv_file
from tickmark.parsers.dates import canonical_doc_key, parse_date
from tickmark.parsers.html_parser import parse_html_file
from tickmark.parsers.pdf_vision_parser import parse_pdf_file
from tickmark.parsers.policy_extractor import extract_company_baseline

REPO = Path("/home/luca/uni/bbh")
RECORDS = REPO / "data" / "records"
FIELD_GUIDE = REPO / "api_data" / "field_guide"


def test_parse_all_88_practice_records_zero_errors() -> None:
    files = [f for f in sorted(RECORDS.rglob("*")) if f.is_file()]
    assert len(files) == 88
    baseline = extract_company_baseline(RECORDS)
    assert baseline.records_parsed_count == 88
    assert baseline.records_error_count == 0
    assert baseline.expense_second_approval_from == 500.0
    assert baseline.expense_receipt_required_from == 60.0
    assert baseline.payment_run_weekdays == [2, 4]
    assert len(baseline.covenants) >= 16  # 8 quarterly certs * 2 ratios


def test_trial_balance_duplicate_period_and_ragged_footers() -> None:
    pc = parse_csv_file(RECORDS / "trial_balance" / "2025.csv")
    assert len(pc.banner_map["Period"]) == 2
    assert len(pc.rows) == 40
    assert len(pc.footers) == 3
    footer_keys = [k for k, _ in pc.footers]
    assert footer_keys == ["Total debits", "Total credits", "Net of closing balances"]
    assert not pc.has_further_pages


def test_parse_all_8_field_guide_files() -> None:
    fg_files = sorted(FIELD_GUIDE.iterdir())
    assert len(fg_files) == 8

    po = parse_html_file(FIELD_GUIDE / "01-purchase-order.html")
    assert po.doc_type == "t-purchase_order"
    assert po.cells["Requested by"] == "Zara K. Pemwood (p-00031)"
    assert "p-00031" in po.entities["person_ids"]

    inv = parse_pdf_file(FIELD_GUIDE / "02-supplier-invoice.pdf")
    assert not inv.used_vlm
    assert "Dorway Bearings LLC" in inv.text
    assert "2,524.28" in inv.text

    grn = parse_html_file(FIELD_GUIDE / "03-goods-receipt-and-stores-log.html")
    assert grn.doc_type == "t-acceptance_record"
    assert grn.has_empty_sentinel is True

    reg = parse_html_file(FIELD_GUIDE / "04-registry-extract-supplier.html")
    assert reg.doc_type == "t-registry_extract"
    assert "REG-22900884" in reg.entities["registry_nos"]
    assert reg.tables[0]["rows"][0]["Name"] == "Zara K. Pemwood"

    sup = parse_csv_file(FIELD_GUIDE / "05-supplier-master-record.csv")
    assert sup.rows[0]["Remittance account"] == "ACCT-924702131267"

    disc_empty = parse_csv_file(FIELD_GUIDE / "06-disclosures-register-requester.csv")
    assert disc_empty.is_empty_sentinel is True
    assert disc_empty.rows == []

    mail = parse_html_file(FIELD_GUIDE / "07-correspondence-supplier.html")
    assert mail.doc_type == "t-email_thread"
    assert len(mail.messages) == 5

    disc_innocent = parse_csv_file(FIELD_GUIDE / "08-innocent-disclosures-register.csv")
    assert disc_innocent.is_empty_sentinel is False
    assert disc_innocent.rows[0]["Supplier ID"] == "supplier-00484"


def test_date_formats_and_canonical_doc_key() -> None:
    assert str(parse_date("2025-02-05")) == "2025-02-05"
    assert str(parse_date("02/05/2025")) == "2025-02-05"
    assert str(parse_date("May 19, 2006")) == "2006-05-19"
    assert str(parse_date("30 January 2025")) == "2025-01-30"

    assert canonical_doc_key("R-INV-658329") == "INV-658329"
    assert canonical_doc_key("CR-INV-849079") == "INV-849079"
    assert canonical_doc_key("IN241699-1") == "IN241699"
    assert canonical_doc_key("INV-670886/2") == "INV-670886"
    assert canonical_doc_key("INV-926068-A") == "INV-926068"
    assert canonical_doc_key("A620365R") == "A620365"
    # Must NOT strip legitimate YYYY-NNNN format!
    assert canonical_doc_key("2025-1042") == "2025-1042"
