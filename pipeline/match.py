"""
Stage 4 - Matching against the vendor master and the PO ledger.

Vendor:  exact -> alias -> fuzzy (>= 0.85). Below that we do not guess.
PO:      printed PO number           -> HIGH
         vendor + amount, unique     -> MEDIUM
         vendor + amount, several    -> AMBIGUOUS
         nothing                     -> NONE

A PO's remaining balance is its face value minus everything already billed
against it - the CSV opening balance plus every invoice this process has
already APPROVED. That is what makes split billing detectable.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from difflib import SequenceMatcher

from .models import InvoiceData, MatchResult, money
from .reference import load_pos, load_vendors

FUZZY_FLOOR = 0.85
CANDIDATE_WINDOW = Decimal("0.10")      # +/-10% of the PO value to be a candidate

_SUFFIXES = r"\b(pvt|private|ltd|limited|llp|l\.l\.p|inc|co|company|corp|fz|llc)\b"


def norm_po(raw: str | None) -> str:
    """PO numbers for comparison: case, spaces and punctuation are house style.

    Deliberately NOT as aggressive as normalise_invoice_no - leading zeros are
    kept, because PO-0041 and PO-41 are plausibly different orders in a system
    that pads its numbers.
    """
    if not raw:
        return ""
    s = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    s = re.sub(r"^PO(?=\d)", "", s)
    return s


def norm_name(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(_SUFFIXES, " ", s)
    return re.sub(r"\s+", "", s)


def resolve_vendor(printed: str | None, vendors: list) -> tuple:
    """-> (vendor_row | None, method, score)"""
    if not printed:
        return None, "none", None
    target = norm_name(printed)

    for v in vendors:
        if norm_name(v["vendor_name"]) == target:
            return v, "exact", 1.0
    for v in vendors:
        for a in v["aliases"]:
            if norm_name(a) == target:
                return v, "alias", 1.0

    best, best_score = None, 0.0
    for v in vendors:
        for cand in [v["vendor_name"], *v["aliases"]]:
            score = SequenceMatcher(None, target, norm_name(cand)).ratio()
            if score > best_score:
                best, best_score = v, score
    if best_score >= FUZZY_FLOOR:
        return best, "fuzzy", round(best_score, 3)
    return None, "none", round(best_score, 3)


def match(inv: InvoiceData, billed_extra: dict | None = None,
          vendors: list | None = None, pos: list | None = None) -> MatchResult:
    """billed_extra: {po_number: Decimal} already approved by earlier runs."""
    vendors = vendors if vendors is not None else load_vendors()
    pos = pos if pos is not None else load_pos()
    billed_extra = billed_extra or {}

    r = MatchResult()
    v, method, score = resolve_vendor(inv.vendor_name, vendors)
    r.vendor_match_method, r.vendor_match_score = method, score
    if v:
        r.vendor_id, r.vendor_name, r.vendor_status = v["vendor_id"], v["vendor_name"], v["status"]

    def remaining_of(po) -> Decimal:
        billed = po["amount_billed_to_date"] + billed_extra.get(po["po_number"], Decimal("0"))
        return money(po["po_amount_gross"] - billed)

    chosen = None
    # a) explicit PO number on the document
    if inv.po_ref:
        ref = inv.po_ref.strip().upper()
        for po in pos:
            if po["po_number"].upper() == ref:
                chosen, r.po_confidence, r.po_match_method = po, "HIGH", "PO number printed on the invoice"
                break
        if not chosen:
            # Same PO, different house style: the invoice prints 3100021774,
            # the procurement system holds 310002177/74. Punctuation and an
            # optional "PO" prefix are formatting, not identity - exactly the
            # reasoning normalise_invoice_no() already applies to invoice
            # numbers. Digits and letters must still agree exactly.
            nref = norm_po(inv.po_ref)
            hits = [po for po in pos if nref and norm_po(po["po_number"]) == nref]
            if len(hits) == 1:
                chosen, r.po_confidence = hits[0], "HIGH"
                r.po_match_method = ("PO number printed on the invoice "
                                     f"(as '{inv.po_ref}'; ledger holds '{hits[0]['po_number']}')")
            elif len(hits) > 1:
                r.po_match_method = (f"'{inv.po_ref}' matches {len(hits)} POs once "
                                     "punctuation is ignored - too ambiguous to use")
            else:
                r.po_match_method = f"'{inv.po_ref}' is not in the PO ledger"

    # b) fall back to vendor + amount, restricted to POs raised on or before
    #    the invoice date - a PO cut after the invoice cannot be its parent
    if not chosen and r.vendor_id and inv.total is not None:
        cands = []
        for po in pos:
            if po["vendor_id"] != r.vendor_id or po["status"] != "open":
                continue
            if inv.invoice_date:
                try:
                    if datetime.strptime(po["po_date"], "%Y-%m-%d").date() > \
                       datetime.strptime(inv.invoice_date, "%Y-%m-%d").date():
                        continue
                except ValueError:
                    pass
            rem = remaining_of(po)
            if rem <= 0:
                continue
            if abs(inv.total - rem) <= rem * CANDIDATE_WINDOW:
                cands.append(po)
        r.candidates = [c["po_number"] for c in cands]
        if len(cands) == 1:
            chosen, r.po_confidence = cands[0], "MEDIUM"
            # Say which of the two situations this is. "No PO number printed"
            # and "the printed number is not one of ours" need different
            # follow-up from AP, so the audit trail must not blur them.
            if inv.po_ref:
                r.po_match_method = (f"matched on vendor and amount - the number printed "
                                     f"on the invoice, '{inv.po_ref}', is not in the PO ledger")
            else:
                r.po_match_method = "matched on vendor and amount - no PO number printed"
        elif len(cands) > 1:
            r.po_confidence = "AMBIGUOUS"
            r.po_match_method = f"{len(cands)} POs fit this vendor and amount: " + ", ".join(r.candidates)
        else:
            r.po_match_method = r.po_match_method or "no open PO fits this vendor and amount"

    if chosen:
        r.po_number = chosen["po_number"]
        r.po_status = chosen["status"]
        r.po_amount = money(chosen["po_amount_gross"])
        r.billed_to_date = money(chosen["amount_billed_to_date"]
                                 + billed_extra.get(chosen["po_number"], Decimal("0")))
        r.remaining = remaining_of(chosen)
        r.tolerance = money(min(chosen["po_amount_gross"] * chosen["tolerance_pct"] / 100,
                                chosen["tolerance_abs"]))
        if inv.total is not None:
            r.variance = money(inv.total - r.remaining)          # + = over
            # expressed against the PO's face value, not the remaining balance:
            # "over-billed by 5.08% of the PO" is what an AP clerk can act on
            r.variance_pct = money(r.variance / r.po_amount * 100) if r.po_amount else None
    return r
