# Decision rules

Evaluated **top to bottom. First match wins.** Deterministic — no model involved.
Written as a table on purpose: the interviewer can read it in thirty seconds, and the
code in `pipeline/decide.py` is a direct transcription of it.

| # | Condition | Decision | Reason shown to the AP user |
|---|---|---|---|
| R0 | The document could not be read at all | **HOLD** | Unreadable document — re-scan it or key it in by hand |
| R1 | Normalised invoice no. + vendor + total already processed | **REJECT** | Duplicate of {prior_invoice} processed on {date} |
| R2 | Vendor resolves to a master record with status ≠ `approved` | **REJECT** | Vendor {name} is {status} — {master note} |
| R3 | Vendor cannot be resolved at all (no alias, fuzzy < 0.85) | **HOLD** | Unknown vendor "{printed name}" — not in the vendor master |
| R4 | Currency ≠ INR | **HOLD** | {currency} invoice — out of scope, route to the FX desk |
| R5 | Any required field missing (vendor, total, date) | **HOLD** | Missing {field} — cannot verify without it |
| R6 | Invoice number missing | **HOLD** | No invoice number — duplicate control cannot be guaranteed |
| R7 | Σ line items ≠ subtotal, or subtotal + tax ≠ total (> ₹1) | **HOLD** | Arithmetic does not tie: {detail}, difference ₹{diff} |
| R8 | No PO found (confidence NONE) | **HOLD** | No matching PO — possible non-PO spend, needs approval |
| R9 | PO matched on vendor + amount only (confidence MEDIUM) | **HOLD** | Likely {po}, matched without a PO number — confirm before paying |
| R10 | PO status is `closed` or already fully billed | **HOLD** | {po} is fully billed ({billed} of {amount}) |
| R11 | Variance over PO remaining > **both** tolerances | **HOLD** | Exceeds {po} by ₹{diff} ({pct}%) — over the {pct_tol}% / ₹{abs_tol} tolerance |
| R12 | Everything above passed | **APPROVE** | Matched {po}; ₹{total} against ₹{remaining} available, within tolerance |

## Tolerance

```
tolerance = min(po_amount × tolerance_pct, tolerance_abs)
```

Default **2% or ₹500, whichever is lower**, read per-PO from `purchase_orders.csv`
(PO-1057 carries a negotiated 5% / ₹2,000 to prove the rule is data-driven, not hard-coded).

Tolerance applies to **over-billing only**. Taking the **lower** of the two is deliberate: a percentage alone lets a large PO absorb a
real error, an absolute alone is punishing on small ones. Under-billing is approved at any size — the company pays less than it committed, so there is nothing for a human to decide.

## Hold is not a failure state

Every HOLD carries the specific question a human has to answer, and the evidence to answer
it with (the candidate PO, the arithmetic difference, the prior invoice). A hold that just
says "needs review" has moved work, not removed it.

## Escalation of severity

REJECT is reserved for the two cases where paying would be *wrong* — a duplicate, or a
vendor we have decided not to pay. Everything else that is merely *uncertain* is a HOLD.
The process never silently rejects something a human might have approved.

## R0 — when extraction itself fails

A document the process cannot read is held, not crashed on and not rejected. The run
still produces a trace, a decision and a history entry; the Extract stage is simply
marked failed with the reason. An AP process that falls over on a bad scan is worse
than one that says "I couldn't read this, here it is".
