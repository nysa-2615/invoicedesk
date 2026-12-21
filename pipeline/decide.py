"""
Stage 6 - Decision.

A direct transcription of docs/RULES.md. Evaluated top to bottom, first match
wins. No model is involved in choosing the outcome: the same invoice and the
same reference data always produce the same decision.

The model is used afterwards, and only to put the result into plain English
for a non-technical AP user. It is given the rule outputs and nothing else,
so it cannot invent a reason the rules did not produce.
"""
from __future__ import annotations

import os

from .models import (APPROVE, Check, Decision, DuplicateResult, HOLD, InvoiceData,
                     MatchResult, REJECT, STATUS_FAIL, inr)

MODEL = "claude-sonnet-4-5"


def _check(checks: list, name: str) -> Check | None:
    return next((c for c in checks if c.name == name), None)


def decide(inv: InvoiceData, checks: list, m: MatchResult, dup: DuplicateResult) -> Decision:
    def D(outcome, rule, reason, next_step):
        return Decision(outcome=outcome, rule_id=rule, reasons=[reason], next_step=next_step)

    # R1 - duplicate
    if dup.is_duplicate:
        return D(REJECT, "R1",
                 f"Duplicate of {dup.prior_invoice_no} (processed {dup.prior_date}) - {dup.basis}",
                 "Do not pay. Tell the vendor this bill was already received.")

    # R2 - vendor on the master but not approved
    if m.vendor_id and m.vendor_status != "approved":
        return D(REJECT, "R2",
                 f"Vendor {m.vendor_name} ({m.vendor_id}) is '{m.vendor_status}' in the vendor master",
                 "Do not pay. Route to procurement to confirm the vendor's standing.")

    # R3 - vendor not on the master at all
    if not m.vendor_id:
        return D(HOLD, "R3",
                 f"Vendor \"{inv.vendor_name}\" is not in the vendor master "
                 f"(closest match scored {m.vendor_match_score})",
                 "Confirm who this vendor is and onboard them, or reject the invoice.")

    # R4 - currency
    if inv.currency != "INR":
        return D(HOLD, "R4", f"{inv.currency} invoice - this process handles INR only",
                 "Route to the FX desk.")

    # R5 - required fields
    req = _check(checks, "Required fields")
    if req and req.status == STATUS_FAIL:
        return D(HOLD, "R5", req.detail, "Ask the vendor to reissue with the missing field.")

    # R6 - no invoice number
    if not inv.invoice_no:
        return D(HOLD, "R6",
                 "No invoice number on the document - this invoice cannot be "
                 "protected against being paid twice",
                 "Ask the vendor for the invoice number before paying.")

    # R7 - arithmetic
    for name in ("Line items sum", "Arithmetic"):
        c = _check(checks, name)
        if c and c.status == STATUS_FAIL:
            return D(HOLD, "R7", f"{name} does not tie: {c.detail}",
                     "Query the amounts with the vendor.")

    # R8 / R9 - PO confidence
    if m.po_confidence == "NONE":
        return D(HOLD, "R8",
                 f"No matching purchase order ({m.po_match_method})",
                 "Possible non-PO spend - get a budget owner to approve it.")
    if m.po_confidence == "AMBIGUOUS":
        return D(HOLD, "R8",
                 f"More than one PO could be the parent: {', '.join(m.candidates)}",
                 "Confirm with the vendor which PO this invoice is against.")
    if m.po_confidence == "MEDIUM":
        return D(HOLD, "R9",
                 f"Likely {m.po_number}, {m.po_match_method} "
                 f"(invoice {inr(inv.total)} against {inr(m.remaining)} remaining)",
                 f"Confirm this invoice belongs to {m.po_number}, then release.")

    # R10 - PO exhausted
    if m.po_status == "closed" or (m.remaining is not None and m.remaining <= 0):
        return D(HOLD, "R10",
                 f"{m.po_number} is fully billed ({inr(m.billed_to_date)} of {inr(m.po_amount)})",
                 "Raise a new PO or a change order.")

    # R11 - over the PO beyond tolerance
    if m.variance is not None and m.variance > 0 and m.variance > m.tolerance:
        return D(HOLD, "R11",
                 f"Exceeds {m.po_number} by {inr(m.variance)} ({m.variance_pct}%) - "
                 f"over the {inr(m.tolerance)} tolerance. "
                 f"{inr(m.billed_to_date)} already billed against {inr(m.po_amount)}",
                 f"Get the PO raised, or ask the vendor to credit {inr(m.variance)}.")

    # R12 - clean
    under = (m.variance is not None and m.variance < 0)
    return D(APPROVE, "R12",
             f"Matched {m.po_number}; {inr(inv.total)} against {inr(m.remaining)} remaining"
             + (f" ({inr(abs(m.variance))} under)" if under else
                f" (within the {inr(m.tolerance)} tolerance)"),
             "Queue for payment.")


# ---------------------------------------------------------------- prose ----

EXPLAIN_PROMPT = """You write one short paragraph for an accounts-payable clerk who is
not technical. You are given the result of a rules engine. Explain the decision in
plain English: what the invoice is, what was checked, and what they should do next.

Hard rules:
- Use ONLY the facts below. Do not add, infer or soften anything.
- 2 to 3 sentences. No bullet points, no headings, no preamble.
- Write amounts the way they are written below.
- Address the clerk directly and plainly."""


def explain(inv: InvoiceData, m: MatchResult, d: Decision, use_llm: bool = True) -> str:
    facts = "\n".join([
        f"Decision: {d.outcome} (rule {d.rule_id})",
        f"Vendor: {m.vendor_name or inv.vendor_name}",
        f"Invoice: {inv.invoice_no or 'no number'} dated {inv.invoice_date or 'unknown'}",
        f"Amount: {inr(inv.total)}",
        f"Purchase order: {m.po_number or 'none matched'}"
        + (f" (confidence {m.po_confidence})" if m.po_number else ""),
        "Reasons: " + "; ".join(d.reasons),
        f"Recommended next step: {d.next_step}",
    ])
    if use_llm and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            from anthropic import Anthropic
            resp = Anthropic().messages.create(
                model=MODEL, max_tokens=300, temperature=0,
                messages=[{"role": "user", "content": EXPLAIN_PROMPT + "\n\nFACTS:\n" + facts}])
            return resp.content[0].text.strip()
        except Exception as e:                      # never let prose break a decision
            return _plain(inv, m, d) + f"\n(LLM explanation unavailable: {e})"
    return _plain(inv, m, d)


def _plain(inv: InvoiceData, m: MatchResult, d: Decision) -> str:
    verb = {APPROVE: "is cleared for payment", HOLD: "needs a human to look at it",
            REJECT: "must not be paid"}[d.outcome]
    who = m.vendor_name or inv.vendor_name or "this vendor"
    return (f"Invoice {inv.invoice_no or '(no number)'} from {who} for {inr(inv.total)} "
            f"{verb}. {d.reasons[0]} Next: {d.next_step}")
