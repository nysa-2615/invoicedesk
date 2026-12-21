"""Shared data structures. Money is Decimal everywhere - never float."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

TWO = Decimal("0.01")


def money(x) -> Decimal:
    if x is None:
        return None
    return Decimal(str(x)).quantize(TWO, rounding=ROUND_HALF_UP)


def inr(x) -> str:
    """Indian-format currency string: 1,16,820.00
    Accepts Decimal, float, int or a numeric string - SQLite hands amounts
    back as TEXT, so coercion happens here rather than at every call site."""
    if x is None or x == "":
        return "-"
    x = money(x)
    neg = x < 0
    s = f"{abs(x):.2f}"
    whole, dec = s.split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    return ("-" if neg else "") + f"INR {whole}.{dec}"


@dataclass
class LineItem:
    description: str
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    amount: Optional[Decimal] = None


@dataclass
class InvoiceData:
    """What stage 2 pulls out of the document. Missing means None, never a guess."""
    vendor_name: Optional[str] = None
    invoice_no: Optional[str] = None
    invoice_date: Optional[str] = None          # ISO yyyy-mm-dd
    po_ref: Optional[str] = None                # explicit PO number printed on the page
    po_hint: Optional[str] = None               # vague prose reference, if any
    line_items: list = field(default_factory=list)
    subtotal: Optional[Decimal] = None
    tax: Optional[Decimal] = None
    total: Optional[Decimal] = None
    currency: str = "INR"
    tax_inclusive: bool = False
    gstin: Optional[str] = None
    source_type: str = "text"                   # text | scan
    extractor: str = ""                         # llm:<model> | heuristic
    notes: list = field(default_factory=list)


STATUS_PASS, STATUS_WARN, STATUS_FAIL = "pass", "warn", "fail"


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""


@dataclass
class MatchResult:
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    vendor_status: Optional[str] = None
    vendor_match_method: str = ""               # exact | alias | fuzzy | none
    vendor_match_score: Optional[float] = None
    po_number: Optional[str] = None
    po_confidence: str = "NONE"                 # HIGH | MEDIUM | AMBIGUOUS | NONE
    po_match_method: str = ""
    po_amount: Optional[Decimal] = None
    billed_to_date: Optional[Decimal] = None
    remaining: Optional[Decimal] = None
    variance: Optional[Decimal] = None          # positive = over the remaining balance
    variance_pct: Optional[Decimal] = None
    tolerance: Optional[Decimal] = None
    po_status: Optional[str] = None
    candidates: list = field(default_factory=list)


@dataclass
class DuplicateResult:
    is_duplicate: bool = False
    key: str = ""
    prior_invoice_no: Optional[str] = None
    prior_date: Optional[str] = None
    prior_run_id: Optional[int] = None
    basis: str = ""


APPROVE, HOLD, REJECT = "APPROVE", "HOLD", "REJECT"


@dataclass
class Decision:
    outcome: str = HOLD
    rule_id: str = ""
    reasons: list = field(default_factory=list)
    next_step: str = ""
    explanation: str = ""                       # written by the LLM, or a plain fallback


@dataclass
class StageLog:
    name: str
    status: str = STATUS_PASS
    detail: str = ""
    ms: int = 0


@dataclass
class RunResult:
    file_name: str = ""
    run_id: Optional[int] = None
    created_at: str = ""
    invoice: InvoiceData = field(default_factory=InvoiceData)
    checks: list = field(default_factory=list)
    match: MatchResult = field(default_factory=MatchResult)
    duplicate: DuplicateResult = field(default_factory=DuplicateResult)
    decision: Decision = field(default_factory=Decision)
    stages: list = field(default_factory=list)
    error: Optional[str] = None

    def to_dict(self) -> dict:
        def enc(o):
            if isinstance(o, Decimal):
                return str(o)
            if isinstance(o, dict):
                return {k: enc(v) for k, v in o.items()}
            if isinstance(o, list):
                return [enc(v) for v in o]
            return o
        return enc(asdict(self))
