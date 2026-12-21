"""Vendor master and PO ledger, loaded from CSV."""
from __future__ import annotations

import csv
import os
from decimal import Decimal

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def load_vendors(path: str | None = None) -> list:
    path = path or os.path.join(DATA, "vendors.csv")
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            r["aliases"] = [a.strip() for a in (r.get("aliases") or "").split(";") if a.strip()]
            out.append(r)
    return out


def load_pos(path: str | None = None) -> list:
    path = path or os.path.join(DATA, "purchase_orders.csv")
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            r["po_amount_gross"] = Decimal(r["po_amount_gross"])
            r["amount_billed_to_date"] = Decimal(r["amount_billed_to_date"])
            r["tolerance_pct"] = Decimal(r["tolerance_pct"])
            r["tolerance_abs"] = Decimal(r["tolerance_abs"])
            out.append(r)
    return out
