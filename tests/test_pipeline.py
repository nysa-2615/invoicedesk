"""
One test per scenario, run against the generated invoices and the ground truth
in data/expected_outcomes.csv.

    pytest -q

These use the heuristic extraction backend so they run offline and in CI with
no API key. The scanned invoice is covered by its own test: the heuristic
backend cannot read it, and the process must hold it rather than crash.
"""
from __future__ import annotations

import csv
import glob
import os
import sys
from decimal import Decimal

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.duplicates import normalise_invoice_no
from pipeline.match import norm_name, resolve_vendor
from pipeline.reference import load_vendors
from pipeline.run import run_invoice
from pipeline.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INV = os.path.join(ROOT, "data", "invoices")


def inv_path(prefix: str) -> str:
    hits = sorted(glob.glob(os.path.join(INV, prefix + "*.pdf")))
    assert hits, f"no invoice starting {prefix}"
    return hits[0]


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "test.db"))


def run(path, store):
    return run_invoice(path, store, file_name=os.path.basename(path),
                       backend="heuristic", use_llm_prose=False)


# --------------------------------------------------------------- happy ----

def test_happy_path_approves(store):
    r = run(inv_path("01"), store)
    assert r.decision.outcome == "APPROVE"
    assert r.decision.rule_id == "R12"
    assert r.match.po_number == "PO-1041"
    assert r.match.po_confidence == "HIGH"
    assert r.invoice.total == Decimal("203314.00")


def test_every_stage_is_logged(store):
    r = run(inv_path("01"), store)
    assert [s.name for s in r.stages] == [
        "Intake", "Extract", "Validate", "Match", "Duplicate check", "Decide"]


def test_same_invoice_twice_gives_the_same_decision(tmp_path):
    a = run(inv_path("01"), Store(str(tmp_path / "a.db")))
    b = run(inv_path("01"), Store(str(tmp_path / "b.db")))
    assert a.decision.outcome == b.decision.outcome
    assert a.decision.reasons == b.decision.reasons


# -------------------------------------------------- edge 1: split PO ------

def test_split_po_first_invoice_approves(store):
    r = run(inv_path("04"), store)
    assert r.decision.outcome == "APPROVE"
    assert r.match.remaining == Decimal("105000.00")


def test_split_po_second_invoice_holds_on_running_total(store):
    run(inv_path("04"), store)                      # consumes part of PO-1043
    r = run(inv_path("05"), store)
    assert r.decision.outcome == "HOLD"
    assert r.decision.rule_id == "R11"
    assert r.match.variance == Decimal("5330.00")
    assert "5330" in r.decision.reasons[0].replace(",", "")


def test_split_po_second_invoice_alone_would_have_passed(store):
    """Proof the hold comes from the running total, not from this invoice."""
    r = run(inv_path("05"), store)                  # no prior run this time
    assert r.decision.outcome == "APPROVE"


# -------------------------------------------- edge 2: unreadable scan -----

def test_scanned_invoice_has_no_extractable_text():
    import pdfplumber
    with pdfplumber.open(inv_path("06")) as pdf:
        assert len((pdf.pages[0].extract_text() or "").strip()) == 0


def test_unreadable_document_holds_rather_than_crashing(store):
    r = run(inv_path("06"), store)
    assert r.decision.outcome == "HOLD"
    assert r.decision.rule_id == "R0"
    assert r.stages[1].status == "fail"             # extract failed, run continued


# --------------------------------------------- edge 3: tax inclusive -----

def test_tax_inclusive_within_tolerance_approves(store):
    r = run(inv_path("07"), store)
    assert r.decision.outcome == "APPROVE"
    assert r.invoice.tax_inclusive is True
    assert r.invoice.subtotal == Decimal("55237.29")
    assert r.invoice.tax == Decimal("9942.71")
    assert r.match.variance == Decimal("180.00")


def test_tax_inclusive_over_tolerance_holds(store):
    r = run(inv_path("08"), store)
    assert r.decision.outcome == "HOLD"
    assert r.decision.rule_id == "R11"
    assert r.match.variance == Decimal("900.00")


def test_tolerance_is_the_lower_of_percent_and_absolute(store):
    r = run(inv_path("07"), store)
    assert r.match.tolerance == Decimal("500.00")   # 2% of 65,000 = 1,300 -> capped


# ----------------------------------------------- edge 4: duplicate -------

def test_duplicate_with_reformatted_number_is_rejected(store):
    run(inv_path("02"), store)                      # INV-0042 processed
    r = run(inv_path("03"), store)                  # same bill, re-sent as "42"
    assert r.decision.outcome == "REJECT"
    assert r.decision.rule_id == "R1"
    assert r.duplicate.prior_invoice_no == "INV-0042"


def test_duplicate_not_flagged_without_the_prior_run(store):
    r = run(inv_path("03"), store)
    assert r.decision.outcome != "REJECT"


@pytest.mark.parametrize("a,b", [
    ("INV-0042", "42"), ("inv 0042", "INV-42"), ("INV/0042", "0042"),
    ("TAXINV-7", "7"), ("BILL-000123", "123"),
])
def test_invoice_number_normalisation(a, b):
    assert normalise_invoice_no(a) == normalise_invoice_no(b)


@pytest.mark.parametrize("a,b", [("INV-0042", "INV-0043"), ("42", "420")])
def test_normalisation_does_not_over_merge(a, b):
    assert normalise_invoice_no(a) != normalise_invoice_no(b)


# ------------------------------------------------- vendor resolution -----

def test_vendor_alias_resolves():
    v, method, _ = resolve_vendor("Blue Quill Stationery", load_vendors())
    assert v["vendor_id"] == "V004"
    assert method in ("alias", "exact")


def test_uppercase_and_suffix_variants_resolve():
    v, _, _ = resolve_vendor("ORION LOGISTICS LLP", load_vendors())
    assert v["vendor_id"] == "V003"


def test_unknown_vendor_is_not_forced_to_a_match():
    v, method, _ = resolve_vendor("Completely Different Traders", load_vendors())
    assert v is None and method == "none"


def test_blocked_vendor_is_rejected_before_amounts(store):
    r = run(inv_path("09"), store)
    assert r.decision.outcome == "REJECT"
    assert r.decision.rule_id == "R2"


# ------------------------------------------------------ ground truth -----

def test_all_invoices_match_expected_outcomes(store):
    """End to end, in file order, against data/expected_outcomes.csv."""
    expected = {r["file_name"]: r["expected_decision"]
                for r in csv.DictReader(open(os.path.join(ROOT, "data",
                                                          "expected_outcomes.csv")))}
    got = {}
    for p in sorted(glob.glob(os.path.join(INV, "*.pdf"))):
        got[os.path.basename(p)] = run(p, store).decision.outcome
    assert got == expected


# ------------------------------------------------------ currency format -----

@pytest.mark.parametrize("value,expected", [
    (Decimal("116820.00"), "INR 1,16,820.00"),
    ("45076.00", "INR 45,076.00"),          # SQLite returns TEXT
    (180, "INR 180.00"),
    (Decimal("-1686.00"), "-INR 1,686.00"),
    (None, "-"),
])
def test_indian_currency_format(value, expected):
    from pipeline.models import inr
    assert inr(value) == expected


# ------------------------------------------------------ uploaded ledgers -----

def test_uploaded_po_ledger_changes_the_decision(store):
    """The same invoice, checked against a different purchase-order file."""
    from pipeline.reference import load_pos, load_vendors, pos_from_text
    import csv, io

    rows = list(csv.DictReader(open(os.path.join(ROOT, "data", "purchase_orders.csv"))))
    for r in rows:
        if r["po_number"] == "PO-1041":
            r["po_amount_gross"] = "150000.00"
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=rows[0].keys())
    w.writeheader(); w.writerows(rows)

    path = inv_path("01")
    default = run_invoice(path, store, file_name="01", backend="heuristic",
                          use_llm_prose=False)
    assert default.decision.outcome == "APPROVE"

    store.reset()
    custom = run_invoice(path, store, file_name="01", backend="heuristic",
                         use_llm_prose=False, vendors=load_vendors(),
                         pos=pos_from_text(buf.getvalue()))
    assert custom.decision.outcome == "HOLD"
    assert custom.decision.rule_id == "R11"
    assert custom.match.variance == Decimal("53314.00")


def test_uploaded_vendor_file_is_validated():
    from pipeline.reference import ReferenceDataError, vendors_from_text
    with pytest.raises(ReferenceDataError) as e:
        vendors_from_text("po_number,vendor_id\nPO-1,V1\n")
    assert "missing required column" in str(e.value)

    with pytest.raises(ReferenceDataError) as e:
        vendors_from_text("vendor_id,vendor_name,status\nV1,Acme,open\n")
    assert "not understood" in str(e.value)


def test_uploaded_po_file_fills_in_sensible_defaults():
    from pipeline.reference import pos_from_text
    po = pos_from_text("po_number,vendor_id,po_amount_gross\nPO-9,V001,100000\n")[0]
    assert po["tolerance_abs"] == Decimal("500.00")
    assert po["tolerance_pct"] == Decimal("2.0")
    assert po["status"] == "open"
    assert po["amount_billed_to_date"] == Decimal("0")


def test_po_numbers_match_across_house_styles():
    from pipeline.match import norm_po
    assert norm_po("PO-1041") == norm_po("po 1041") == norm_po("PO1041")
    assert norm_po("310002177/74") == norm_po("310002177-74")
    # leading zeros are kept on purpose: these may be different orders
    assert norm_po("PO-0041") != norm_po("PO-41")
    # and a genuinely different number must never collide
    assert norm_po("3100021774") != norm_po("310002177/74")


def test_medium_match_says_why_the_printed_po_was_not_used():
    """'No PO number printed' and 'printed one we don't hold' need different follow-up."""
    from pipeline.match import match
    from pipeline.models import InvoiceData
    from pipeline.models import money

    base = dict(vendor_name="Shakti Packaging Pvt Ltd", invoice_no="X-1",
                invoice_date="2026-11-20", subtotal=money("173995.00"),
                tax=money("31314.00"), total=money("205000.00"), currency="INR")

    silent = match(InvoiceData(po_ref=None, **base))
    printed = match(InvoiceData(po_ref="BOGUS-999", **base))

    assert silent.po_confidence == printed.po_confidence == "MEDIUM"
    assert "no PO number printed" in silent.po_match_method
    assert "BOGUS-999" in printed.po_match_method
    assert "not in the PO ledger" in printed.po_match_method
