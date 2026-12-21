"""Run history in SQLite. This is what makes the process stateful:
duplicate detection and PO consumption both read from here."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from decimal import Decimal

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "data", "runs.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at       TEXT NOT NULL,
  file_name        TEXT,
  vendor_id        TEXT,
  vendor_name      TEXT,
  invoice_no       TEXT,
  invoice_no_norm  TEXT,
  invoice_date     TEXT,
  po_number        TEXT,
  total            TEXT,
  decision         TEXT,
  rule_id          TEXT,
  reasons          TEXT,
  payload          TEXT
);
CREATE INDEX IF NOT EXISTS idx_dup ON runs(vendor_id, invoice_no_norm, total);
CREATE INDEX IF NOT EXISTS idx_po  ON runs(po_number, decision);
"""


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or DB_PATH
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---- reads used by the pipeline ------------------------------------
    def find_prior(self, vendor_id, invoice_no_norm, total):
        cur = self.conn.execute(
            "SELECT * FROM runs WHERE vendor_id=? AND invoice_no_norm=? AND total=? "
            "AND decision IN ('APPROVE','HOLD') ORDER BY id LIMIT 1",
            (vendor_id, invoice_no_norm, str(Decimal(total))))
        row = cur.fetchone()
        return dict(row) if row else None

    def find_same_vendor_amount_date(self, vendor_id, total, invoice_date):
        if not invoice_date:
            return None
        cur = self.conn.execute(
            "SELECT * FROM runs WHERE vendor_id=? AND total=? AND invoice_date=? "
            "AND decision IN ('APPROVE','HOLD') ORDER BY id LIMIT 1",
            (vendor_id, str(Decimal(total)), invoice_date))
        row = cur.fetchone()
        return dict(row) if row else None

    def billed_by_po(self) -> dict:
        """Everything this process has APPROVED, per PO."""
        cur = self.conn.execute(
            "SELECT po_number, total FROM runs WHERE decision='APPROVE' AND po_number IS NOT NULL")
        out: dict = {}
        for r in cur.fetchall():
            out[r["po_number"]] = out.get(r["po_number"], Decimal("0")) + Decimal(r["total"])
        return out

    # ---- writes ----------------------------------------------------------
    def save(self, result) -> int:
        inv, m, d = result.invoice, result.match, result.decision
        from .duplicates import normalise_invoice_no
        cur = self.conn.execute(
            "INSERT INTO runs (created_at,file_name,vendor_id,vendor_name,invoice_no,"
            "invoice_no_norm,invoice_date,po_number,total,decision,rule_id,reasons,payload)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (datetime.now().isoformat(timespec="seconds"), result.file_name,
             m.vendor_id, m.vendor_name or inv.vendor_name, inv.invoice_no,
             normalise_invoice_no(inv.invoice_no), inv.invoice_date, m.po_number,
             str(inv.total) if inv.total is not None else None,
             d.outcome, d.rule_id, json.dumps(d.reasons),
             json.dumps(result.to_dict())))
        self.conn.commit()
        return cur.lastrowid

    # ---- dashboard -------------------------------------------------------
    def all_runs(self) -> list:
        cur = self.conn.execute("SELECT * FROM runs ORDER BY id DESC")
        return [dict(r) for r in cur.fetchall()]

    def get_run(self, run_id: int):
        cur = self.conn.execute("SELECT * FROM runs WHERE id=?", (run_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def counts(self) -> dict:
        cur = self.conn.execute("SELECT decision, COUNT(*) c FROM runs GROUP BY decision")
        return {r["decision"]: r["c"] for r in cur.fetchall()}

    def reset(self) -> None:
        """Clear history so a demo can be run again from a clean slate."""
        self.conn.execute("DELETE FROM runs")
        self.conn.execute("DELETE FROM sqlite_sequence WHERE name='runs'")
        self.conn.commit()
