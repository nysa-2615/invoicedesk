"""Stage 1 - Intake. Decide whether this PDF has machine-readable text."""
from __future__ import annotations

import io

TEXT_THRESHOLD = 40  # characters


def read_pdf(path_or_bytes) -> dict:
    import pdfplumber

    if isinstance(path_or_bytes, (bytes, bytearray)):
        src = io.BytesIO(path_or_bytes)
        raw = bytes(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as f:
            raw = f.read()
        src = io.BytesIO(raw)

    with pdfplumber.open(src) as pdf:
        pages = len(pdf.pages)
        text = pdf.pages[0].extract_text() or ""

    source_type = "text" if len(text.strip()) >= TEXT_THRESHOLD else "scan"
    return {
        "text": text,
        "source_type": source_type,
        "char_count": len(text.strip()),
        "pages": pages,
        "pdf_bytes": raw,
    }


def page_image_png(pdf_bytes: bytes, scale: float = 2.0) -> bytes:
    """Render page 1 to PNG for the vision model and for the UI preview."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_bytes)
    img = doc[0].render(scale=scale).to_pil()
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
