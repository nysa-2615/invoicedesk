"""
Stage 5 - Duplicate detection.

Vendors re-send the same bill with a tidier reference. Exact string matching
catches none of it, and a double payment is the most expensive error in AP,
because nobody notices until the vendor reconciles months later.

  INV-0042 -> 42        BILL/2026/0042 -> 2026/42 -> 202642
"""
from __future__ import annotations

import re

from .models import DuplicateResult, InvoiceData, MatchResult, inr

PREFIXES = r"^(INV|INVOICE|BILL|TAXINV|TI|NO)"


def normalise_invoice_no(raw: str | None) -> str:
    if not raw:
        return ""
    s = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    prev = None
    while prev != s:                       # strip repeated prefixes: TAXINV, INVBILL...
        prev = s
        s = re.sub(PREFIXES, "", s)
    s = s.lstrip("0")
    return s or "0"


def check_duplicate(inv: InvoiceData, m: MatchResult, store) -> DuplicateResult:
    key = normalise_invoice_no(inv.invoice_no)
    r = DuplicateResult(key=key)
    if not key or inv.total is None or not m.vendor_id:
        r.basis = "not checkable - needs an invoice number, a total and a known vendor"
        return r

    prior = store.find_prior(vendor_id=m.vendor_id, invoice_no_norm=key, total=inv.total)
    if prior:
        r.is_duplicate = True
        r.prior_invoice_no = prior["invoice_no"]
        r.prior_date = prior["invoice_date"]
        r.prior_run_id = prior["id"]
        r.basis = (f"normalised number '{key}' + vendor {m.vendor_id} + {inr(inv.total)} "
                   f"already processed as {prior['invoice_no']} on {prior['invoice_date']}")
        return r

    same = store.find_same_vendor_amount_date(
        vendor_id=m.vendor_id, total=inv.total, invoice_date=inv.invoice_date)
    if same:
        r.is_duplicate = True
        r.prior_invoice_no = same["invoice_no"]
        r.prior_date = same["invoice_date"]
        r.prior_run_id = same["id"]
        r.basis = (f"same vendor, same amount and same date as {same['invoice_no']} "
                   f"- different number, almost certainly the same bill")
        return r

    r.basis = f"no prior run matches key '{key}'"
    return r
