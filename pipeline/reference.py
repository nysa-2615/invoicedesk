"""
Vendor master and PO ledger.

Loaded from the CSVs in data/ by default, but either can be replaced at
runtime - the UI lets you upload your own, so an invoice can be checked
against a different ledger without touching the files on disk.
"""
from __future__ import annotations

import csv
import io
import os
from decimal import Decimal, InvalidOperation

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")

VENDOR_REQUIRED = ["vendor_id", "vendor_name", "status"]
PO_REQUIRED = ["po_number", "vendor_id", "po_amount_gross"]

VENDOR_TEMPLATE = (
    "vendor_id,vendor_name,aliases,status,country,currency,gstin,payment_terms,notes\n"
    "V001,Example Supplies Pvt Ltd,\"Example Supplies;Example\",approved,India,INR,"
    "07AABCS1429B1ZQ,NET30,Sample row\n"
    "V002,Dormant Traders Pvt Ltd,\"Dormant Traders\",blocked,India,INR,,NET30,"
    "Contract lapsed - do not pay\n")

PO_TEMPLATE = (
    "po_number,vendor_id,vendor_name,po_date,po_amount_gross,currency,"
    "amount_billed_to_date,status,tolerance_pct,tolerance_abs,description\n"
    "PO-2001,V001,Example Supplies Pvt Ltd,2026-11-01,100000.00,INR,0.00,open,"
    "2.0,500.00,Sample purchase order\n")


class ReferenceDataError(ValueError):
    """Raised when an uploaded CSV cannot be used, with a reason a person can act on."""


def _check_columns(rows_reader, required: list, what: str) -> None:
    present = rows_reader.fieldnames or []
    missing = [c for c in required if c not in present]
    if missing:
        raise ReferenceDataError(
            f"This {what} file is missing required column(s): {', '.join(missing)}.\n"
            f"Found: {', '.join(present) or 'nothing'}.")


def parse_vendors(stream) -> list:
    reader = csv.DictReader(stream)
    _check_columns(reader, VENDOR_REQUIRED, "vendor")
    out = []
    for i, r in enumerate(reader, 2):
        if not (r.get("vendor_id") or "").strip():
            continue
        r["aliases"] = [a.strip() for a in (r.get("aliases") or "").split(";") if a.strip()]
        r["status"] = (r.get("status") or "").strip().lower()
        if r["status"] not in ("approved", "blocked", "pending", "inactive"):
            raise ReferenceDataError(
                f"Row {i}: status '{r['status']}' is not understood. "
                "Use approved, blocked, pending or inactive.")
        r.setdefault("currency", "INR")
        out.append(r)
    if not out:
        raise ReferenceDataError("No vendor rows found in that file.")
    return out


def parse_pos(stream) -> list:
    reader = csv.DictReader(stream)
    _check_columns(reader, PO_REQUIRED, "purchase order")
    out = []
    for i, r in enumerate(reader, 2):
        if not (r.get("po_number") or "").strip():
            continue
        def dec(col, default):
            raw = (r.get(col) or "").strip()
            if not raw:
                return Decimal(default)
            try:
                return Decimal(raw.replace(",", "").replace("INR", "").strip())
            except InvalidOperation:
                raise ReferenceDataError(f"Row {i}: '{raw}' in {col} is not a number.")
        r["po_amount_gross"] = dec("po_amount_gross", "0")
        r["amount_billed_to_date"] = dec("amount_billed_to_date", "0")
        r["tolerance_pct"] = dec("tolerance_pct", "2.0")
        r["tolerance_abs"] = dec("tolerance_abs", "500.00")
        r["status"] = ((r.get("status") or "open").strip().lower())
        r.setdefault("po_date", "")
        r.setdefault("currency", "INR")
        out.append(r)
    if not out:
        raise ReferenceDataError("No purchase-order rows found in that file.")
    return out


def _from_text(text: str, parser):
    return parser(io.StringIO(text))


def vendors_from_text(text: str) -> list:
    return _from_text(text, parse_vendors)


def pos_from_text(text: str) -> list:
    return _from_text(text, parse_pos)


def load_vendors(path: str | None = None) -> list:
    with open(path or os.path.join(DATA, "vendors.csv"), newline="") as f:
        return parse_vendors(f)


def load_pos(path: str | None = None) -> list:
    with open(path or os.path.join(DATA, "purchase_orders.csv"), newline="") as f:
        return parse_pos(f)


def cross_check(vendors: list, pos: list) -> list:
    """Warnings a person would want before running against this ledger."""
    notes = []
    ids = {v["vendor_id"] for v in vendors}
    orphans = sorted({p["po_number"] for p in pos if p["vendor_id"] not in ids})
    if orphans:
        notes.append(
            f"{len(orphans)} purchase order(s) reference a vendor_id that is not in the "
            f"vendor file: {', '.join(orphans[:5])}{'…' if len(orphans) > 5 else ''}. "
            "Invoices against these will be held as an unknown vendor.")
    novendor = sorted(ids - {p["vendor_id"] for p in pos})
    if novendor:
        notes.append(f"{len(novendor)} vendor(s) have no purchase order: "
                     f"{', '.join(novendor[:5])}{'…' if len(novendor) > 5 else ''}.")
    return notes
