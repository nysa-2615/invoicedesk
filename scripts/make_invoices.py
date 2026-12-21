"""
InvoiceDesk - test invoice generator (PS-1).

Creates realistic vendor invoice PDFs in three different layouts, plus one
degraded "scanned" invoice with no machine-readable text. Deterministic:
re-running produces the same files.

    python3 scripts/make_invoices.py

Output: data/invoices/*.pdf  and  data/expected_outcomes.csv
"""
from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "invoices")

GST_RATE = Decimal("0.18")


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def fmt(x) -> str:
    return f"{money(x):,.2f}"


@dataclass
class Line:
    desc: str
    qty: Decimal
    rate: Decimal

    @property
    def amount(self) -> Decimal:
        return money(self.qty * self.rate)


@dataclass
class Invoice:
    file_name: str
    vendor_name: str
    vendor_addr: list
    gstin: str
    invoice_no: str | None
    invoice_date: str
    po_ref: str | None          # printed PO reference, may be None or vague
    po_hint: str | None         # free-text hint printed instead of a PO number
    lines: list
    layout: str = "classic"     # classic | modern | minimal
    tax_inclusive: bool = False
    scanned: bool = False
    bank_line: str = "HDFC Bank · A/C 50200xxxxxx · IFSC HDFC0000123"
    note: str | None = None
    scenario: str = ""
    expected: str = ""
    expected_reason: str = ""

    # --- totals -----------------------------------------------------------
    @property
    def line_total(self) -> Decimal:
        return money(sum(l.amount for l in self.lines))

    @property
    def subtotal(self) -> Decimal:
        if self.tax_inclusive:
            return money(self.line_total / (Decimal("1") + GST_RATE))
        return self.line_total

    @property
    def tax(self) -> Decimal:
        if self.tax_inclusive:
            return money(self.line_total - self.subtotal)
        return money(self.subtotal * GST_RATE)

    @property
    def total(self) -> Decimal:
        if self.tax_inclusive:
            return self.line_total
        return money(self.subtotal + self.tax)


# ---------------------------------------------------------------------------
# Layout renderers
# ---------------------------------------------------------------------------

BUYER = ["Meridian Consumer Goods Pvt Ltd", "Plot 44, Udyog Vihar Phase IV",
         "Gurugram, Haryana 122015", "GSTIN 06AADCM1122F1ZX"]


def _draw_classic(c, inv: Invoice):
    w, h = A4
    y = h - 22 * mm
    c.setFont("Helvetica-Bold", 16)
    c.drawString(20 * mm, y, inv.vendor_name.upper())
    c.setFont("Helvetica", 8.5)
    for i, ln in enumerate(inv.vendor_addr):
        c.drawString(20 * mm, y - 6 * mm - i * 4.2 * mm, ln)
    if inv.gstin:
        c.drawString(20 * mm, y - 6 * mm - len(inv.vendor_addr) * 4.2 * mm, f"GSTIN: {inv.gstin}")

    c.setFont("Helvetica-Bold", 20)
    c.setFillColor(colors.HexColor("#1a3a5c"))
    c.drawRightString(w - 20 * mm, y, "TAX INVOICE")
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 9)
    meta = []
    if inv.invoice_no:
        meta.append(("Invoice No", inv.invoice_no))
    meta.append(("Invoice Date", inv.invoice_date))
    if inv.po_ref:
        meta.append(("Purchase Order", inv.po_ref))
    for i, (k, v) in enumerate(meta):
        c.drawRightString(w - 50 * mm, y - 8 * mm - i * 5 * mm, f"{k}:")
        c.setFont("Helvetica-Bold", 9)
        c.drawRightString(w - 20 * mm, y - 8 * mm - i * 5 * mm, v)
        c.setFont("Helvetica", 9)

    y = h - 58 * mm
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(20 * mm, y, "BILL TO")
    c.setFont("Helvetica", 8.5)
    for i, ln in enumerate(BUYER):
        c.drawString(20 * mm, y - 5 * mm - i * 4.2 * mm, ln)

    if inv.po_hint:
        c.setFont("Helvetica-Oblique", 8.5)
        c.drawRightString(w - 20 * mm, y - 5 * mm, inv.po_hint)

    # table
    ty = y - 30 * mm
    c.setFillColor(colors.HexColor("#1a3a5c"))
    c.rect(20 * mm, ty - 2 * mm, w - 40 * mm, 8 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(23 * mm, ty + 1 * mm, "DESCRIPTION")
    c.drawRightString(118 * mm, ty + 1 * mm, "QTY")
    c.drawRightString(148 * mm, ty + 1 * mm, "RATE (INR)")
    c.drawRightString(w - 23 * mm, ty + 1 * mm, "AMOUNT (INR)")
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 8.5)
    ry = ty - 8 * mm
    for l in inv.lines:
        c.drawString(23 * mm, ry, l.desc)
        c.drawRightString(118 * mm, ry, f"{l.qty:g}")
        c.drawRightString(148 * mm, ry, fmt(l.rate))
        c.drawRightString(w - 23 * mm, ry, fmt(l.amount))
        ry -= 6 * mm
    c.setStrokeColor(colors.HexColor("#999999"))
    c.line(20 * mm, ry + 2 * mm, w - 20 * mm, ry + 2 * mm)

    ry -= 6 * mm
    rows = [("Subtotal", inv.subtotal), (f"GST @ {GST_RATE*100:g}%", inv.tax)]
    for k, v in rows:
        c.drawRightString(148 * mm, ry, k)
        c.drawRightString(w - 23 * mm, ry, fmt(v))
        ry -= 5.5 * mm
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(148 * mm, ry - 1 * mm, "TOTAL DUE")
    c.drawRightString(w - 23 * mm, ry - 1 * mm, f"INR {fmt(inv.total)}")

    _footer(c, inv, ry - 20 * mm)


def _draw_modern(c, inv: Invoice):
    w, h = A4
    c.setFillColor(colors.HexColor("#0f766e"))
    c.rect(0, h - 32 * mm, w, 32 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(20 * mm, h - 16 * mm, inv.vendor_name)
    c.setFont("Helvetica", 8)
    c.drawString(20 * mm, h - 22 * mm, " · ".join(inv.vendor_addr[:2]))
    c.setFont("Helvetica-Bold", 13)
    c.drawRightString(w - 20 * mm, h - 16 * mm, "INVOICE")
    c.setFillColor(colors.black)

    y = h - 44 * mm
    c.setFont("Helvetica", 9)
    pairs = []
    if inv.invoice_no:
        pairs.append(("Invoice #", inv.invoice_no))
    pairs.append(("Date", inv.invoice_date))
    if inv.po_ref:
        pairs.append(("PO Ref", inv.po_ref))
    if inv.gstin:
        pairs.append(("GSTIN", inv.gstin))
    for i, (k, v) in enumerate(pairs):
        x = 20 * mm + (i % 2) * 85 * mm
        yy = y - (i // 2) * 9 * mm
        c.setFillColor(colors.HexColor("#6b7280"))
        c.setFont("Helvetica", 7.5)
        c.drawString(x, yy + 4 * mm, k.upper())
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(x, yy, v)

    c.setFont("Helvetica", 8.5)
    c.drawString(20 * mm, y - 26 * mm, "Billed to: " + BUYER[0] + ", " + BUYER[1])
    if inv.po_hint:
        c.setFont("Helvetica-Oblique", 8.5)
        c.drawString(20 * mm, y - 31 * mm, inv.po_hint)

    ty = y - 44 * mm
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(colors.HexColor("#6b7280"))
    c.drawString(20 * mm, ty, "ITEM")
    c.drawRightString(w - 20 * mm, ty, "AMOUNT (INR)")
    c.setStrokeColor(colors.HexColor("#d1d5db"))
    c.line(20 * mm, ty - 2 * mm, w - 20 * mm, ty - 2 * mm)
    c.setFillColor(colors.black)
    ry = ty - 9 * mm
    c.setFont("Helvetica", 9)
    for l in inv.lines:
        label = l.desc if l.qty == 1 else f"{l.desc}  ({l.qty:g} x {fmt(l.rate)})"
        c.drawString(20 * mm, ry, label)
        c.drawRightString(w - 20 * mm, ry, fmt(l.amount))
        ry -= 6.5 * mm
    c.line(110 * mm, ry + 2 * mm, w - 20 * mm, ry + 2 * mm)
    ry -= 5 * mm
    for k, v in [("Subtotal", inv.subtotal), (f"GST {GST_RATE*100:g}%", inv.tax)]:
        c.drawRightString(w - 58 * mm, ry, k)
        c.drawRightString(w - 20 * mm, ry, fmt(v))
        ry -= 5.5 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(w - 58 * mm, ry - 2 * mm, "Total")
    c.drawRightString(w - 20 * mm, ry - 2 * mm, f"INR {fmt(inv.total)}")
    _footer(c, inv, ry - 22 * mm)


def _draw_minimal(c, inv: Invoice):
    w, h = A4
    y = h - 25 * mm
    c.setFont("Courier-Bold", 12)
    c.drawString(20 * mm, y, inv.vendor_name)
    c.setFont("Courier", 8.5)
    for i, ln in enumerate(inv.vendor_addr):
        c.drawString(20 * mm, y - 6 * mm - i * 4 * mm, ln)
    y -= 26 * mm
    c.setFont("Courier", 9)
    if inv.invoice_no:
        c.drawString(20 * mm, y, f"INVOICE NO : {inv.invoice_no}")
        y -= 5 * mm
    c.drawString(20 * mm, y, f"DATE       : {inv.invoice_date}")
    y -= 5 * mm
    if inv.po_ref:
        c.drawString(20 * mm, y, f"ORDER REF  : {inv.po_ref}")
        y -= 5 * mm
    if inv.gstin:
        c.drawString(20 * mm, y, f"GSTIN      : {inv.gstin}")
        y -= 5 * mm
    if inv.po_hint:
        c.drawString(20 * mm, y, inv.po_hint)
        y -= 5 * mm
    y -= 6 * mm
    c.drawString(20 * mm, y, "TO: " + BUYER[0])
    y -= 12 * mm
    c.drawString(20 * mm, y, "-" * 72)
    y -= 5 * mm
    for l in inv.lines:
        c.drawString(20 * mm, y, l.desc[:46].ljust(48) + fmt(l.amount).rjust(14))
        y -= 5 * mm
    c.drawString(20 * mm, y, "-" * 72)
    y -= 5 * mm
    c.drawString(20 * mm, y, "SUBTOTAL".ljust(48) + fmt(inv.subtotal).rjust(14))
    y -= 5 * mm
    c.drawString(20 * mm, y, f"GST {GST_RATE*100:g}%".ljust(48) + fmt(inv.tax).rjust(14))
    y -= 5 * mm
    c.setFont("Courier-Bold", 9)
    c.drawString(20 * mm, y, "TOTAL PAYABLE (INR)".ljust(48) + fmt(inv.total).rjust(14))
    _footer(c, inv, y - 18 * mm)


def _footer(c, inv: Invoice, y):
    w, _ = A4
    c.setFont("Helvetica", 7.5)
    c.setFillColor(colors.HexColor("#444444"))
    if inv.tax_inclusive:
        c.drawString(20 * mm, y + 6 * mm, "All rates shown are INCLUSIVE of GST @ 18%.")
    if inv.note:
        c.drawString(20 * mm, y, inv.note)
    c.drawString(20 * mm, y - 6 * mm, inv.bank_line)
    c.drawString(20 * mm, y - 11 * mm,
                 "This is a computer-generated invoice. Payment due as per agreed terms.")
    c.setFillColor(colors.black)


RENDERERS = {"classic": _draw_classic, "modern": _draw_modern, "minimal": _draw_minimal}


def render_pdf(inv: Invoice) -> bytes:
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    c.setTitle(inv.invoice_no or "invoice")
    RENDERERS[inv.layout](c, inv)
    c.showPage()
    c.save()
    return buf.getvalue()


def degrade_to_scan(pdf_bytes: bytes) -> bytes:
    """Rasterise, tilt, blur and add noise, then wrap back into a PDF.
    The result has no extractable text - it must go through the vision path."""
    import random
    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter, ImageEnhance

    random.seed(7)
    doc = pdfium.PdfDocument(pdf_bytes)
    img = doc[0].render(scale=2.0).to_pil().convert("L")
    img = img.rotate(-0.8, resample=Image.BICUBIC, expand=True, fillcolor=236)
    img = ImageEnhance.Contrast(img).enhance(0.88)
    img = ImageEnhance.Brightness(img).enhance(0.97)
    img = img.filter(ImageFilter.GaussianBlur(radius=0.9))
    px = img.load()
    w, h = img.size
    for _ in range(int(w * h * 0.004)):
        x, y = random.randrange(w), random.randrange(h)
        px[x, y] = max(0, min(255, px[x, y] + random.randint(-70, 40)))
    # soft grey shadow down one edge, like a phone photo of a page
    for x in range(int(w * 0.93), w):
        k = (x - w * 0.93) / (w * 0.07)
        for y in range(0, h, 2):
            px[x, y] = int(px[x, y] * (1 - 0.18 * k))
    img = img.convert("RGB")

    out = io.BytesIO()
    c = rl_canvas.Canvas(out, pagesize=A4)
    tmp = io.BytesIO()
    img.save(tmp, format="JPEG", quality=58)
    tmp.seek(0)
    from reportlab.lib.utils import ImageReader
    c.drawImage(ImageReader(tmp), 0, 0, width=A4[0], height=A4[1])
    c.showPage()
    c.save()
    return out.getvalue()


# ---------------------------------------------------------------------------
# The test set
# ---------------------------------------------------------------------------

def build_invoices() -> list:
    D = Decimal
    return [
        Invoice(
            file_name="01_happy_path_shakti_INV-2026-0117.pdf",
            vendor_name="Shakti Packaging Pvt Ltd",
            vendor_addr=["Plot 17, Sector 37, Pace City II", "Gurugram, Haryana 122001",
                         "accounts@shaktipack.in · +91 124 400 1177"],
            gstin="07AABCS1429B1ZQ",
            invoice_no="INV-2026-0117", invoice_date="2026-11-18", po_ref="PO-1041", po_hint=None,
            layout="classic",
            lines=[Line("Corrugated boxes 5x5x5 (3-ply)", D(500), D("142.00")),
                   Line("Bubble wrap roll 1m x 100m", D(40), D("890.00")),
                   Line("Pallet stretch wrap 23 micron", D(120), D("310.00")),
                   Line("Packing tape 48mm (bulk)", D(300), D("95.00"))],
            scenario="Happy path - clean text PDF, explicit PO, totals tie out, within tolerance",
            expected="APPROVE",
            expected_reason="Matched PO-1041; total INR 203,314.00 is INR 1,686.00 under the PO value - under-billing is not an exception",
        ),
        Invoice(
            file_name="02_bluequill_INV-0042.pdf",
            vendor_name="BlueQuill Stationery Co",
            vendor_addr=["21/4 Nehru Place", "New Delhi 110019", "billing@bluequill.co.in"],
            gstin="06AAFCB7812J1ZR",
            invoice_no="INV-0042", invoice_date="2026-11-20", po_ref="PO-1047", po_hint=None,
            layout="modern",
            lines=[Line("A4 copier paper 75 GSM (ream)", D(60), D("310.00")),
                   Line("Ball pens - box of 50", D(40), D("220.00")),
                   Line("Box files, spine 75mm", D(150), D("72.00"))],
            scenario="Clean approval - also seeds history for the duplicate edge case",
            expected="APPROVE",
            expected_reason="Matched PO-1047; total INR 45,076.00 is INR 424.00 under the PO value",
        ),
        Invoice(
            file_name="03_edge_duplicate_bluequill_42.pdf",
            vendor_name="Blue Quill Stationery",
            vendor_addr=["21/4 Nehru Place", "New Delhi 110019", "billing@bluequill.co.in"],
            gstin="06AAFCB7812J1ZR",
            invoice_no="42", invoice_date="2026-12-02", po_ref="PO-1047", po_hint=None,
            layout="minimal",
            lines=[Line("A4 copier paper 75 GSM (ream)", D(60), D("310.00")),
                   Line("Ball pens - box of 50", D(40), D("220.00")),
                   Line("Box files, spine 75mm", D(150), D("72.00"))],
            note="Duplicate of our earlier bill - kindly process.",
            scenario="EDGE 4 - same invoice re-sent with reformatted number (INV-0042 -> 42) "
                     "and a slightly different vendor spelling",
            expected="REJECT",
            expected_reason="Normalised invoice number 42 + same vendor + same amount as INV-0042 already processed",
        ),
        Invoice(
            file_name="04_orion_split_part1_INV-2026-0088.pdf",
            vendor_name="Orion Logistics LLP",
            vendor_addr=["Warehouse 6, Bhiwandi Logistics Park", "Thane, Maharashtra 421302",
                         "ar@orionlogistics.in"],
            gstin="27AAGFO4521M1ZD",
            invoice_no="INV-2026-0088", invoice_date="2026-11-21", po_ref="PO-1043", po_hint=None,
            layout="classic",
            lines=[Line("Outbound freight - 12 trips, Gurugram-Mumbai", D(12), D("4250.00"))],
            scenario="First part of a split PO - approves and consumes part of PO-1043",
            expected="APPROVE",
            expected_reason="Matched PO-1043; INR 60,180.00 against INR 105,000.00 available",
        ),
        Invoice(
            file_name="05_edge_split_po_overbill_INV-2026-0091.pdf",
            vendor_name="Orion Logistics LLP",
            vendor_addr=["Warehouse 6, Bhiwandi Logistics Park", "Thane, Maharashtra 421302",
                         "ar@orionlogistics.in"],
            gstin="27AAGFO4521M1ZD",
            invoice_no="INV-2026-0091", invoice_date="2026-11-29", po_ref="PO-1043", po_hint=None,
            layout="classic",
            lines=[Line("Outbound freight - 10 trips, Gurugram-Mumbai", D(10), D("4250.00"))],
            scenario="EDGE 1 - second invoice against the same PO; on its own it looks fine, "
                     "but the running total breaches the PO",
            expected="HOLD",
            expected_reason="PO-1043 would be over-billed by INR 5,330.00 (5.08%) once this invoice is added",
        ),
        Invoice(
            file_name="06_edge_scanned_no_invoice_no_nimbus.pdf",
            vendor_name="Nimbus Cloud Services Pvt Ltd",
            vendor_addr=["4th Floor, Prestige Tech Park", "Bengaluru, Karnataka 560103",
                         "finance@nimbuscloud.in"],
            gstin="29AACCN3391K1Z5",
            invoice_no=None, invoice_date="2026-11-25", po_ref=None,
            po_hint="As per our order dated 03 Nov 2026.",
            layout="modern", scanned=True,
            lines=[Line("Managed hosting - November 2026", D(1), D("85000.00")),
                   Line("Priority support retainer", D(1), D("14000.00"))],
            scenario="EDGE 2 - scanned image, no machine-readable text, no invoice number, "
                     "PO only implied in prose",
            expected="HOLD",
            expected_reason="No invoice number; PO-1045 matched on vendor + amount only (INR 1,180.00 under PO) - low confidence, needs a human",
        ),
        Invoice(
            file_name="07_edge_tax_inclusive_within_tolerance_INV-2026-0121.pdf",
            vendor_name="Shakti Packaging Pvt Ltd",
            vendor_addr=["Plot 17, Sector 37, Pace City II", "Gurugram, Haryana 122001",
                         "accounts@shaktipack.in"],
            gstin="07AABCS1429B1ZQ",
            invoice_no="INV-2026-0121", invoice_date="2026-11-27", po_ref="PO-1049", po_hint=None,
            layout="minimal", tax_inclusive=True,
            lines=[Line("Thermal shipping labels 100x150mm", D(2000), D("32.59"))],
            scenario="EDGE 3a - tax is embedded in the rate, so the gross is INR 180 over PO; "
                     "inside the absolute tolerance",
            expected="APPROVE",
            expected_reason="Tax-inclusive pricing unpacked; INR 180.00 over PO, inside the INR 500 absolute tolerance",
        ),
        Invoice(
            file_name="08_edge_tax_inclusive_over_tolerance_INV-2026-0124.pdf",
            vendor_name="BlueQuill Stationery Co",
            vendor_addr=["21/4 Nehru Place", "New Delhi 110019", "billing@bluequill.co.in"],
            gstin="06AAFCB7812J1ZR",
            invoice_no="INV-2026-0124", invoice_date="2026-11-30", po_ref="PO-1051", po_hint=None,
            layout="modern", tax_inclusive=True,
            lines=[Line("Toner cartridge TN-2365 (inclusive of GST)", D(12), D("1875.00")),
                   Line("Drum unit DR-2355 (inclusive of GST)", D(4), D("2100.00"))],
            scenario="EDGE 3b - same tax-inclusive handling, but this one is genuinely over",
            expected="HOLD",
            expected_reason="INR 900.00 (3.00%) over PO-1051 - outside both the 2% and INR 500 tolerances",
        ),
        Invoice(
            file_name="09_blocked_vendor_zenith_INV-ZFM-556.pdf",
            vendor_name="Zenith Facility Management",
            vendor_addr=["C-9, Okhla Industrial Area Phase I", "New Delhi 110020",
                         "accounts@zenithfm.in"],
            gstin="07AAECZ9920L1ZA",
            invoice_no="INV-ZFM-556", invoice_date="2026-11-26", po_ref="PO-1052", po_hint=None,
            layout="classic",
            lines=[Line("Housekeeping services - November 2026", D(1), D("61016.95"))],
            scenario="Vendor is blocked in the master even though a PO exists",
            expected="REJECT",
            expected_reason="Vendor V005 status is 'blocked' (contract expired 31-Oct-2026)",
        ),
    ]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    invoices = build_invoices()
    rows = []
    for inv in invoices:
        pdf = render_pdf(inv)
        if inv.scanned:
            pdf = degrade_to_scan(pdf)
        path = os.path.join(OUT_DIR, inv.file_name)
        with open(path, "wb") as f:
            f.write(pdf)
        rows.append({
            "file_name": inv.file_name,
            "vendor_name": inv.vendor_name,
            "invoice_no": inv.invoice_no or "",
            "invoice_date": inv.invoice_date,
            "po_ref_printed": inv.po_ref or (inv.po_hint or ""),
            "subtotal": fmt(inv.subtotal),
            "tax": fmt(inv.tax),
            "total": fmt(inv.total),
            "tax_inclusive": "yes" if inv.tax_inclusive else "no",
            "input_type": "scanned image" if inv.scanned else "text PDF",
            "scenario": inv.scenario,
            "expected_decision": inv.expected,
            "expected_reason": inv.expected_reason,
        })
        print(f"  {inv.file_name:<52} {('INR ' + fmt(inv.total)):>16}  -> {inv.expected}")

    csv_path = os.path.join(ROOT, "data", "expected_outcomes.csv")
    with open(csv_path, "w", newline="") as f:
        wtr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wtr.writeheader()
        wtr.writerows(rows)
    print(f"\n{len(rows)} invoices written to data/invoices/")
    print(f"Ground truth written to data/expected_outcomes.csv")


if __name__ == "__main__":
    main()
