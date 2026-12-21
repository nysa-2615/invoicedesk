"""
Stage 2 - Extraction.

Two backends, same output shape:

  llm        Claude reads the document (vision for scans). Production path.
  heuristic  Regex parser over the extracted text. No API key needed.
             Works on text PDFs only - it CANNOT read the scan, and that
             failure is the point: it shows exactly where the model earns
             its place. Used for offline development and as a demo fallback.

Extraction results are cached to data/extraction_cache.json keyed by a hash of
the PDF bytes, so a rehearsed demo never depends on the network.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from decimal import Decimal, InvalidOperation

from .models import InvoiceData, LineItem, money

CACHE_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "data", "extraction_cache.json")
MODEL = "claude-sonnet-4-5"

SCHEMA_PROMPT = """You are reading a single vendor invoice for an accounts-payable team.

Return ONLY a JSON object with exactly these keys:
  vendor_name      string  - the SELLER's name (the company issuing the invoice),
                             never the buyer. The buyer is Meridian Consumer Goods.
  invoice_no       string or null - the vendor's own invoice/bill number
  invoice_date     string or null - ISO yyyy-mm-dd
  po_ref           string or null - an explicit purchase-order number printed on the page
  po_hint          string or null - any vague/prose reference to an order, verbatim,
                                    when no PO number is printed
  line_items       array of {description, quantity, unit_price, amount}
  subtotal         number or null - net of tax
  tax              number or null
  total            number or null - the amount payable
  currency         string  - ISO code, e.g. INR
  tax_inclusive    boolean - true if the line rates already contain tax
  gstin            string or null

Rules:
- If a field is not on the document, return null. NEVER guess or infer a value.
- Numbers must be plain numerals: 203314.00, not "INR 2,03,314.00".
- Return the JSON object and nothing else - no prose, no code fences."""


# ---------------------------------------------------------------- cache ----

def _hash(pdf_bytes: bytes) -> str:
    return hashlib.sha256(pdf_bytes).hexdigest()[:16]


def _load_cache() -> dict:
    if os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH) as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _save_cache(cache: dict) -> None:
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    with open(CACHE_PATH, "w") as f:
        json.dump(cache, f, indent=2)


def _from_dict(d: dict, source_type: str, extractor: str) -> InvoiceData:
    def dec(v):
        if v is None or v == "":
            return None
        try:
            return money(v)
        except (InvalidOperation, ValueError):
            return None

    items = []
    for li in d.get("line_items") or []:
        items.append(LineItem(
            description=str(li.get("description", "")).strip(),
            quantity=dec(li.get("quantity")),
            unit_price=dec(li.get("unit_price")),
            amount=dec(li.get("amount")),
        ))
    return InvoiceData(
        vendor_name=(d.get("vendor_name") or None),
        invoice_no=(str(d["invoice_no"]).strip() if d.get("invoice_no") else None),
        invoice_date=(d.get("invoice_date") or None),
        po_ref=(d.get("po_ref") or None),
        po_hint=(d.get("po_hint") or None),
        line_items=items,
        subtotal=dec(d.get("subtotal")),
        tax=dec(d.get("tax")),
        total=dec(d.get("total")),
        currency=(d.get("currency") or "INR").upper(),
        tax_inclusive=bool(d.get("tax_inclusive")),
        gstin=(d.get("gstin") or None),
        source_type=source_type,
        extractor=extractor,
    )


# ------------------------------------------------------------------ llm ----

def _extract_llm(intake: dict) -> InvoiceData:
    from anthropic import Anthropic

    client = Anthropic()
    if intake["source_type"] == "text":
        content = [{"type": "text",
                    "text": SCHEMA_PROMPT + "\n\nINVOICE TEXT:\n" + intake["text"]}]
    else:
        from .intake import page_image_png
        png = page_image_png(intake["pdf_bytes"])
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.b64encode(png).decode()}},
            {"type": "text", "text": SCHEMA_PROMPT +
             "\n\nThis is a scanned image of an invoice. Read it carefully."},
        ]

    resp = client.messages.create(
        model=MODEL, max_tokens=2000, temperature=0,
        messages=[{"role": "user", "content": content}],
    )
    txt = resp.content[0].text.strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.MULTILINE).strip()
    return _from_dict(json.loads(txt), intake["source_type"], f"llm:{MODEL}")


# ------------------------------------------------------------ heuristic ----

NUM = r"([\d,]+\.\d{2})"


def _num(s):
    return money(s.replace(",", "")) if s else None


def _extract_heuristic(intake: dict) -> InvoiceData:
    if intake["source_type"] == "scan":
        raise ExtractionUnavailable(
            "This invoice is an image with no machine-readable text. The regex "
            "backend cannot read it - it needs the vision model. Run with "
            "--backend llm (requires ANTHROPIC_API_KEY)."
        )

    t = intake["text"]
    lines = [l.strip() for l in t.splitlines() if l.strip()]

    def find(pattern, flags=re.IGNORECASE):
        m = re.search(pattern, t, flags)
        return m.group(1).strip() if m else None

    vendor = None
    for l in lines[:4]:
        cleaned = re.sub(r"\s*(TAX )?INVOICE\s*$", "", l, flags=re.IGNORECASE).strip()
        if cleaned and not re.match(r"^(TAX )?INVOICE$", l, re.IGNORECASE):
            vendor = cleaned
            break
    # vendor name is left exactly as printed; normalisation happens in match.py

    # two-line header layout:  "INVOICE # DATE" / "INV-0042 2026-11-20"
    m = re.search(r"^INVOICE\s*#\s+DATE\s*$\n^(\S+)\s+\d{4}-\d{2}-\d{2}",
                  t, re.MULTILINE | re.IGNORECASE)
    invoice_no = m.group(1) if m else None
    if not invoice_no:
        invoice_no = find(r"Invoice\s*(?:No|#)\s*[:\s]\s*([A-Za-z0-9\-/]+)")
    if invoice_no and invoice_no.upper() in {"DATE", "GSTIN", "NO"}:
        invoice_no = None

    date = find(r"(\d{4}-\d{2}-\d{2})")
    po_ref = find(r"(?:Purchase Order|PO\s*REF|ORDER REF)\s*[:\s]\s*(PO-\d+)") \
        or find(r"\b(PO-\d{3,})\b")
    po_hint = find(r"(As per our order[^\n]*)")

    subtotal = _num(find(r"(?:^|\n)\s*Subtotal\s+" + NUM))
    # must be a line that STARTS with a GST label, and we take the LAST number
    # on it - otherwise "GST @ 18.00% 31,014.00" yields the rate, not the amount
    _m = re.search(r"^\s*(?:C|S|I)?GST\b[^\n]*?" + NUM + r"\s*$",
                   t, re.MULTILINE | re.IGNORECASE)
    tax = _num(_m.group(1)) if _m else None
    total = _num(find(r"(?:^|\n)\s*(?:TOTAL DUE|TOTAL PAYABLE \(INR\)|Total)\s+(?:INR\s+)?" + NUM))
    tax_inclusive = bool(re.search(r"INCLUSIVE of GST", t, re.IGNORECASE))
    gstin = find(r"GSTIN\s*[:\s]\s*([0-9A-Z]{15})")

    items = []
    for l in lines:
        m = re.match(r"^(.*?)\s+(?:(\d+)\s+" + NUM + r"\s+)?" + NUM + r"$", l)
        if not m:
            continue
        desc = m.group(1).strip()
        if re.match(r"^(subtotal|gst|total|sgst|cgst|igst|amount|description)",
                    desc, re.IGNORECASE) or not desc:
            continue
        qty = Decimal(m.group(2)) if m.group(2) else None
        rate = _num(m.group(3))
        amt = _num(m.group(4))
        if qty is None:
            mm = re.search(r"\((\d+)\s*x\s*" + NUM + r"\)", desc)
            if mm:
                qty, rate = Decimal(mm.group(1)), _num(mm.group(2))
                desc = desc[:mm.start()].strip()
        items.append(LineItem(desc, qty, rate, amt))

    return InvoiceData(
        vendor_name=vendor, invoice_no=invoice_no, invoice_date=date,
        po_ref=po_ref, po_hint=po_hint, line_items=items,
        subtotal=subtotal, tax=tax, total=total, currency="INR",
        tax_inclusive=tax_inclusive, gstin=gstin,
        source_type=intake["source_type"], extractor="heuristic",
    )


class ExtractionUnavailable(RuntimeError):
    """Raised when the chosen backend physically cannot read this document."""


# ----------------------------------------------------------------- api -----

def extract(intake: dict, backend: str = "auto", use_cache: bool = True) -> InvoiceData:
    """backend: auto | llm | heuristic | cache"""
    key = _hash(intake["pdf_bytes"])
    cache = _load_cache() if use_cache else {}

    if backend == "cache":
        if key not in cache:
            raise ExtractionUnavailable(
                "Nothing cached for this file. Run it once with --backend llm first.")
        return _from_dict(cache[key]["data"], intake["source_type"],
                          cache[key].get("extractor", "cache") + " (cached)")

    if backend == "auto":
        if key in cache:
            return _from_dict(cache[key]["data"], intake["source_type"],
                              cache[key].get("extractor", "cache") + " (cached)")
        backend = "llm" if os.environ.get("ANTHROPIC_API_KEY") else "heuristic"

    if backend == "llm":
        data = _extract_llm(intake)
        cache[key] = {"extractor": data.extractor,
                      "data": json.loads(json.dumps(_as_jsonable(data)))}
        _save_cache(cache)
        return data

    if backend == "heuristic":
        return _extract_heuristic(intake)

    raise ValueError(f"unknown backend: {backend}")


def _as_jsonable(d: InvoiceData) -> dict:
    return {
        "vendor_name": d.vendor_name, "invoice_no": d.invoice_no,
        "invoice_date": d.invoice_date, "po_ref": d.po_ref, "po_hint": d.po_hint,
        "line_items": [{"description": li.description,
                        "quantity": str(li.quantity) if li.quantity is not None else None,
                        "unit_price": str(li.unit_price) if li.unit_price is not None else None,
                        "amount": str(li.amount) if li.amount is not None else None}
                       for li in d.line_items],
        "subtotal": str(d.subtotal) if d.subtotal is not None else None,
        "tax": str(d.tax) if d.tax is not None else None,
        "total": str(d.total) if d.total is not None else None,
        "currency": d.currency, "tax_inclusive": d.tax_inclusive, "gstin": d.gstin,
    }
