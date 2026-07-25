"""PDF page -> PNG bytes (PyMuPDF).

Format-agnostic rasteriser for the *optional* visual channel (`doc_get_page_image`).
This is the ONE place images enter the picture, and only when an agent explicitly
asks — never injected automatically (see docs/01-compatibility.md). Keep DPI
modest; images are expensive in model context.
"""

import fitz


def page_count(pdf_path: str) -> int:
    doc = fitz.open(pdf_path)
    try:
        return doc.page_count
    finally:
        doc.close()


def render_page_png(pdf_path: str, page: int, dpi: int = 150) -> bytes:
    doc = fitz.open(pdf_path)
    try:
        if page < 1 or page > doc.page_count:
            raise ValueError(
                f"page {page} out of range (document has {doc.page_count} pages)"
            )
        zoom = max(36, min(dpi, 300)) / 72.0  # clamp 36..300 dpi
        pix = doc[page - 1].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
        return pix.tobytes("png")
    finally:
        doc.close()
