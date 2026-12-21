"""
Stage 3 - Validation. Pure Python, no model. Checks the invoice against itself.

If tax is embedded in the prices, the gross is unpacked into net + tax here so
every later stage compares like with like.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from .models import Check, InvoiceData, STATUS_FAIL, STATUS_PASS, STATUS_WARN, inr, money

ROUNDING_SLACK = Decimal("1.00")   # rupees
GST_RATE = Decimal("0.18")
STALE_DAYS = 180


def validate(inv: InvoiceData, today: date | None = None) -> list:
    today = today or date.today()
    checks: list = []

    # --- required fields ---------------------------------------------------
    missing = [label for label, val in [
        ("vendor name", inv.vendor_name),
        ("invoice total", inv.total),
        ("invoice date", inv.invoice_date),
    ] if not val]
    checks.append(Check("Required fields", STATUS_FAIL if missing else STATUS_PASS,
                        "Missing: " + ", ".join(missing) if missing
                        else "vendor, total and date all present"))

    checks.append(Check("Invoice number", STATUS_PASS if inv.invoice_no else STATUS_FAIL,
                        f"Invoice no. {inv.invoice_no}" if inv.invoice_no
                        else "No invoice number on the document - "
                             "duplicate control is impossible without one"))

    # --- tax-inclusive unpacking ------------------------------------------
    if inv.tax_inclusive and inv.total is not None:
        net = money(inv.total / (Decimal("1") + GST_RATE))
        tax = money(inv.total - net)
        inv.subtotal, inv.tax = net, tax
        inv.notes.append(
            f"Rates are tax-inclusive: gross {inr(inv.total)} unpacked to "
            f"net {inr(net)} + GST {inr(tax)}")
        checks.append(Check("Tax treatment", STATUS_PASS,
                            f"Inclusive pricing unpacked - net {inr(net)}, GST {inr(tax)}"))
    else:
        checks.append(Check("Tax treatment", STATUS_PASS, "Tax shown separately"))

    # --- line items sum to the subtotal ------------------------------------
    amounts = [li.amount for li in inv.line_items if li.amount is not None]
    if amounts and inv.subtotal is not None:
        line_sum = money(sum(amounts))
        target = money(inv.total) if inv.tax_inclusive else money(inv.subtotal)
        label = "gross total" if inv.tax_inclusive else "subtotal"
        diff = money(abs(line_sum - target))
        checks.append(Check(
            "Line items sum",
            STATUS_PASS if diff <= ROUNDING_SLACK else STATUS_FAIL,
            f"{len(amounts)} lines total {inr(line_sum)} vs {label} {inr(target)}"
            + ("" if diff <= ROUNDING_SLACK else f" - off by {inr(diff)}")))
    else:
        checks.append(Check("Line items sum", STATUS_WARN,
                            "No itemised lines to check (bundled invoice)"))

    # --- subtotal + tax == total -------------------------------------------
    if None not in (inv.subtotal, inv.tax, inv.total):
        diff = money(abs(money(inv.subtotal + inv.tax) - inv.total))
        checks.append(Check(
            "Arithmetic",
            STATUS_PASS if diff <= ROUNDING_SLACK else STATUS_FAIL,
            f"{inr(inv.subtotal)} + {inr(inv.tax)} = {inr(inv.total)}"
            + ("" if diff <= ROUNDING_SLACK else f" - off by {inr(diff)}")))
    else:
        checks.append(Check("Arithmetic", STATUS_WARN,
                            "Cannot verify - subtotal, tax or total is missing"))

    # --- currency ----------------------------------------------------------
    checks.append(Check("Currency", STATUS_PASS if inv.currency == "INR" else STATUS_FAIL,
                        f"{inv.currency}" + ("" if inv.currency == "INR"
                                             else " - out of scope, INR only")))

    # --- date sanity -------------------------------------------------------
    if inv.invoice_date:
        try:
            d = datetime.strptime(inv.invoice_date, "%Y-%m-%d").date()
            age = (today - d).days
            if age < 0:
                checks.append(Check("Invoice date", STATUS_WARN,
                                    f"Dated {inv.invoice_date} - in the future"))
            elif age > STALE_DAYS:
                checks.append(Check("Invoice date", STATUS_WARN,
                                    f"Dated {inv.invoice_date} - {age} days old"))
            else:
                checks.append(Check("Invoice date", STATUS_PASS,
                                    f"{inv.invoice_date} ({age} days old)"))
        except ValueError:
            checks.append(Check("Invoice date", STATUS_FAIL,
                                f"Unparseable date '{inv.invoice_date}'"))
    return checks
