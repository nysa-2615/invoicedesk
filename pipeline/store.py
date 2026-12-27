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
  payload          TEXT,
  override_decision TEXT,
  override_reason   TEXT,
  override_by       TEXT,
  override_at       TEXT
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
        for col in ("override_decision", "override_reason", "override_by", "override_at"):
            try:                                   # migrate databases made before overrides
                self.conn.execute(f"ALTER TABLE runs ADD COLUMN {col} TEXT")
            except sqlite3.OperationalError:
                pass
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

    def resolve(self, run_id: int, decision: str, reason: str, by: str = "AP reviewer") -> None:
        """Record a human's resolution of a HOLD. The original decision is never
        overwritten - the override sits alongside it, so the audit trail shows
        both what the process said and what the person did."""
        self.conn.execute(
            "UPDATE runs SET override_decision=?, override_reason=?, override_by=?, "
            "override_at=? WHERE id=?",
            (decision, reason, by, datetime.now().isoformat(timespec="seconds"), run_id))
        self.conn.commit()

    def effective_decision(self, row: dict) -> str:
        return row.get("override_decision") or row["decision"]

    def impact(self) -> dict:
        """Money terms, for the dashboard. This is what a finance buyer cares about."""
        import json as _json
        dup_blocked = Decimal("0")
        over_caught = Decimal("0")
        blocked_vendor = Decimal("0")
        auto, total = 0, 0
        for r in self.all_runs():
            total += 1
            if r["decision"] in ("APPROVE", "REJECT"):
                auto += 1
            amt = Decimal(r["total"]) if r["total"] else Decimal("0")
            if r["rule_id"] == "R1":
                dup_blocked += amt
            elif r["rule_id"] == "R2":
                blocked_vendor += amt
            elif r["rule_id"] == "R11":
                try:
                    v = _json.loads(r["payload"])["match"]["variance"]
                    over_caught += Decimal(v)
                except Exception:
                    pass
        return {"duplicate_blocked": dup_blocked, "overbilling_caught": over_caught,
                "blocked_vendor": blocked_vendor, "auto_decided": auto, "total": total}

    # ---- dashboard -------------------------------------------------------
    def all_runs(self) -> list:
        cur = self.conn.execute("SELECT * FROM runs ORDER BY id DESC")
        return [dict(r) for r in cur.fetchall()]

    def get_run(self, run_id: int):
        cur = self.conn.execute("SELECT * FROM runs WHERE id=?", (run_id,))
        row = cur.fetchone()
        return dict(row) if row else None

    def override_patterns(self) -> list:
        """Where the rules and the humans disagree, rule by rule.

        A rule that is overridden most of the time is not protecting anyone -
        it is generating work. This is the process telling its owner which of
        its own thresholds to revisit, from data it already collects.
        """
        cur = self.conn.execute(
            "SELECT rule_id, decision, COUNT(*) AS fired, "
            "SUM(CASE WHEN override_decision IS NOT NULL "
            "         AND override_decision != '' THEN 1 ELSE 0 END) AS overridden "
            "FROM runs GROUP BY rule_id, decision ORDER BY fired DESC")
        out = []
        for r in cur.fetchall():
            fired = r["fired"] or 0
            over = r["overridden"] or 0
            if not fired:
                continue
            out.append({"rule_id": r["rule_id"], "decision": r["decision"],
                        "fired": fired, "overridden": over,
                        "rate": over / fired})
        return out

    def counts(self) -> dict:
        cur = self.conn.execute("SELECT decision, COUNT(*) c FROM runs GROUP BY decision")
        return {r["decision"]: r["c"] for r in cur.fetchall()}

    def reset(self) -> None:
        """Clear history so a demo can be run again from a clean slate."""
        self.conn.execute("DELETE FROM runs")
        self.conn.execute("DELETE FROM sqlite_sequence WHERE name='runs'")
        self.conn.commit()
