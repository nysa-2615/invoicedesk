# Edge cases

The brief: *"Design and build 2–4 edge cases of your own… Don't pick trivial ones. The edge
cases you choose tell us how well you understand the problem."*

Four, each chosen because it is a way a **real AP team loses real money**, and because each
one forces a different part of the process to behave differently.

---

## EDGE 1 — One PO, two invoices, and the second one breaks the cap
`04_orion_split_part1_INV-2026-0088.pdf` → `05_edge_split_po_overbill_INV-2026-0091.pdf`

Orion bills PO-1043 (₹1,05,000) in two parts. The first, ₹60,180, is clean and is approved.
The second, ₹50,150, is **also clean on its own** — correct arithmetic, right vendor, right
PO, a perfectly normal-looking invoice. Checked in isolation, a tired person approves it.

Together they come to ₹1,10,330: the PO is over-billed by ₹5,330 (5.08%).

**Expected:** HOLD — *"PO-1043 would be over-billed by ₹5,330 (5.08%) once this invoice is added."*

**What it proves:** the process tracks state across runs. It matches against the PO's
*remaining balance*, not its face value. This is the single most common way split billing
leaks money, and it is invisible to any process that looks at one document at a time.

---

## EDGE 2 — A scanned invoice with no invoice number and only a hinted PO
`06_edge_scanned_no_invoice_no_nimbus.pdf`

A genuine image-only PDF — rasterised, tilted, blurred, JPEG-compressed. `pdfplumber`
extracts **zero characters**, so the text path is useless and it has to go through the
vision model. There is no invoice number anywhere on it, and the only reference to the
order is prose: *"As per our order dated 03 Nov 2026."*

The process reads it, finds no PO number, falls back to matching on vendor + amount,
finds exactly one candidate (PO-1045, ₹1,18,000 against ₹1,16,820 — under the PO, so the money is fine) and
**still refuses to auto-approve it.**

**Expected:** HOLD — *"No invoice number; PO-1045 matched on vendor and amount only.
Low confidence — confirm before paying."*

**What it proves:** graceful degradation, and judgment over cleverness. The temptation is
to show off: the fuzzy match worked, the amount fits, approve it. But with no invoice
number there is no duplicate key, so approving it means this invoice can be paid twice.
Knowing when *not* to automate is the point.

---

## EDGE 3 — Tax embedded in the price, one inside tolerance and one outside
`07_..._within_tolerance_INV-2026-0121.pdf` · `08_..._over_tolerance_INV-2026-0124.pdf`

Shakti prints *"All rates shown are INCLUSIVE of GST @ 18%"* — 2,000 labels at ₹32.59 =
₹65,180 gross against a ₹65,000 PO. A process that reads the printed total and stops sees
₹180 over. A process that does not understand inclusive pricing reports a nonsense tax
figure. The correct read is net ₹55,237.29 + GST ₹9,942.71, and ₹180 is inside the ₹500
absolute tolerance. **APPROVE**, with the unpacking shown.

The twin invoice is the same logic with a different answer: BlueQuill, ₹30,900 inclusive
against a ₹30,000 PO — ₹900 over, outside both the 2% and the ₹500 cap. **HOLD.**

**What it proves:** the tolerance rule is real logic with a boundary, not a switch that
approves anything close. Running both back to back in the demo shows the same code
reaching two different, correct conclusions.

---

## EDGE 4 — The same bill re-sent with a tidied-up invoice number
`03_edge_duplicate_bluequill_42.pdf` (after `02_bluequill_INV-0042.pdf`)

BlueQuill's `INV-0042` is processed and approved. Twelve days later the same bill arrives
again: a different layout (their ERP print instead of their template), the vendor name
spelled *"Blue Quill Stationery"*, the invoice number now just **`42`**, a new date, and
the same ₹45,076.

Three things have changed and nothing material has. Normalising the invoice number —
case, punctuation, leading zeros, `INV` prefix — collapses `INV-0042` and `42` to the same
key; the alias list collapses the two vendor spellings; the amount matches.

**Expected:** REJECT — *"Duplicate of INV-0042, processed 20 Nov 2026."*

**What it proves:** duplicate detection that survives real-world sloppiness. Exact-string
matching catches none of this, and a duplicate payment is the most expensive error in AP
because nobody notices until the vendor reconciles.

---

## Also handled, but not counted as edge cases

`09_blocked_vendor_zenith_INV-ZFM-556.pdf` — a valid PO exists, the arithmetic is perfect,
the vendor is marked `blocked` (contract expired). REJECT at rule R2, before any amount
is looked at. Included because it shows the rule order matters: vendor standing is checked
before the money.
