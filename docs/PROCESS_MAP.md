# InvoiceDesk — process map
**PS-1 · Invoice processing — from PDF to decision**

> Written before any pipeline code. Zamp's guidance #1: map the process on paper first.

---

## Who this is for

Priya, an AP executive at a mid-size consumer-goods company. She opens ~400 vendor
invoices a month out of a shared inbox, finds the PO in a spreadsheet, checks the
numbers, and decides: pay, chase, or refuse. She is not technical. She is accountable
if a duplicate goes out the door.

**What she needs from a machine:** a decision she can defend to her controller, with the
reasoning in front of her — not a black box that says "92% confident".

## The one design decision everything else follows from

> **The LLM reads and writes. It never decides.**

| | Who does it | Why |
|---|---|---|
| Reading a messy PDF into structured fields | LLM (incl. vision for scans) | This is genuinely hard and LLMs are good at it |
| Deciding approve / hold / reject | Deterministic Python rules | Must be repeatable, auditable, and the same every run |
| Writing the explanation a human reads | LLM, from the rule outputs only | Plain English beats rule codes for a non-technical buyer |

An AP decision that changes between two runs of the same invoice is not usable in
finance. So the LLM is used exactly where fuzziness is the point, and nowhere else.

---

## Input → output

**Input:** one invoice PDF (text or scanned image).
**Reference data:** `vendors.csv` (approved vendor master), `purchase_orders.csv` (open POs,
amounts, tolerances), and the run history of everything processed before.
**Output:** one of three decisions, each with reasons, plus a full visible trace of
every stage.

```
APPROVE   → queue for payment
HOLD      → route to a human, with the specific question to answer
REJECT    → do not pay, tell the vendor why
```

---

## The six stages

```
 PDF
  │
  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ 1 · INTAKE          pdfplumber reads the page                           │
│                     > 40 chars of text?  ──yes──► text path             │
│                                          ──no───► scan path (vision)    │
│                     out: raw text or page image, source_type            │
└─────────────────────────────────────────────────────────────────────────┘
  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ 2 · EXTRACT         LLM with a fixed JSON schema                        │
│                     vendor_name, invoice_no, invoice_date, po_ref,      │
│                     line_items[], subtotal, tax, total, currency,       │
│                     tax_inclusive (bool), field_confidence{}            │
│                     Missing field → null. Never a guess.                │
│                     out: InvoiceData                                    │
└─────────────────────────────────────────────────────────────────────────┘
  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ 3 · VALIDATE        pure Python, no LLM                                 │
│                     • required fields present?                          │
│                     • Σ line items == subtotal (±₹1 rounding)?          │
│                     • subtotal + tax == total?                          │
│                     • if tax_inclusive: unpack gross → net + tax        │
│                     • invoice date sane (not future, not > 180d old)?   │
│                     • currency == INR?                                  │
│                     out: list of checks, each pass / warn / fail        │
└─────────────────────────────────────────────────────────────────────────┘
  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ 4 · MATCH           vendor master + PO ledger                           │
│                     a) resolve vendor (exact → alias → fuzzy ≥ 0.85)    │
│                     b) vendor status approved / blocked?                │
│                     c) find PO:                                         │
│                        printed PO number      → confidence HIGH         │
│                        vendor + amount unique → confidence MEDIUM       │
│                        nothing                → confidence NONE         │
│                     d) remaining = po_amount − billed_to_date           │
│                        (billed_to_date includes earlier APPROVED runs)  │
│                     e) variance = invoice_total − remaining             │
│                     out: PO, confidence, variance in ₹ and %            │
└─────────────────────────────────────────────────────────────────────────┘
  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ 5 · DUPLICATE       against SQLite run history                          │
│                     key = normalise(invoice_no) + vendor_id + total     │
│                     normalise: strip prefixes, zeros, punctuation,      │
│                     case  →  "INV-0042" and "42" collide                │
│                     also: same vendor + same total + same date          │
│                     out: duplicate yes/no + the run it duplicates       │
└─────────────────────────────────────────────────────────────────────────┘
  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ 6 · DECIDE          rules table (see RULES.md) — first match wins       │
│                     then LLM writes 1–2 sentences from the check        │
│                     results only, nothing else in its context           │
│                     out: APPROVE | HOLD | REJECT + reasons + next step  │
└─────────────────────────────────────────────────────────────────────────┘
  ▼
 Decision card + run written to history
```

Every stage appends to a run log: stage name, inputs, outputs, status, duration in ms.
That single log is what the live run view animates and what the dashboard stores — the
UI is a view over the trace, never a separate story.

---

## Decision points, stated plainly

1. **Text or scan?** — character count, stage 1.
2. **Is this vendor someone we pay at all?** — stage 4b. Hard stop if not.
3. **Which PO is this against, and how sure are we?** — stage 4c. Confidence changes
   the decision, not just a label.
4. **Does the money tie out — within the invoice, and against the PO?** — stages 3 and 4e.
5. **Have we seen this before?** — stage 5. Hard stop if yes.
6. **Approve, hold, or reject?** — stage 6.

## What is deliberately out of scope for v1

Named here so it is a stated choice, not an oversight:

- Email intake (the inbox) — the UI takes an upload instead.
- Multi-currency. V006 (UAE, AED) exists in the master to make the boundary visible; the
  process holds anything that is not INR rather than converting.
- Multi-page invoices and credit notes.
- Writing back to an ERP. The output is a decision and a reason; posting it is the next step.
