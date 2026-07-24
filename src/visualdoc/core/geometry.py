"""PDF -> per-page geometry via PyMuPDF.

The backbone of the whole system: it turns a rendered page into *numbers*
(bounding boxes in mm, font sizes, image DPI, table extents). The rule engine
runs entirely on these numbers, so layout QA needs no vision model at all —
that is what makes the loop cheap and identical across clients and models.

It operates on *any* PDF, whatever produced it (LibreOffice today, a LaTeX
engine or Word tomorrow), which is why it lives in core/, not in an adapter.
"""

import fitz  # PyMuPDF

from .units import rect_pt_to_mm


def _text_blocks(page, pageno: int) -> list[dict]:
    blocks = []
    d = page.get_text("dict")
    for bi, b in enumerate(d.get("blocks", [])):
        if b.get("type", 0) != 0:  # 0 = text, 1 = image (handled separately)
            continue
        font, size = None, None
        parts = []
        for line in b.get("lines", []):
            for span in line.get("spans", []):
                if font is None:
                    font = span.get("font")
                    size = round(span.get("size", 0.0), 1)
                parts.append(span.get("text", ""))
        text = "".join(parts).strip()
        if not text:
            continue
        r = fitz.Rect(b["bbox"])
        blocks.append(
            {
                "id": f"p{pageno}-b{bi}",
                "type": "text",
                "bbox_mm": rect_pt_to_mm(r),
                "font": font,
                "size_pt": size,
                "text": text[:160],
            }
        )
    return blocks


def _images(page, pageno: int) -> list[dict]:
    out = []
    try:
        infos = page.get_image_info(xrefs=True)
    except Exception:
        infos = page.get_image_info()
    for ii, info in enumerate(infos):
        r = fitz.Rect(info["bbox"])
        pxw = int(info.get("width", 0) or 0)
        pxh = int(info.get("height", 0) or 0)
        disp_w_in = r.width / 72.0
        dpi = round(pxw / disp_w_in) if disp_w_in > 0 and pxw else None
        out.append(
            {
                "id": f"p{pageno}-i{ii}",
                "bbox_mm": rect_pt_to_mm(r),
                "px": [pxw, pxh],
                "dpi": dpi,
            }
        )
    return out


def _tables(page, pageno: int) -> list[dict]:
    out = []
    try:
        finder = page.find_tables()
    except Exception:
        return out
    for ti, t in enumerate(getattr(finder, "tables", []) or []):
        try:
            r = fitz.Rect(t.bbox)
        except Exception:
            continue
        rows = getattr(t, "row_count", None)
        if rows is None:
            rows = len(getattr(t, "rows", []) or []) or None
        cols = getattr(t, "col_count", None)
        out.append(
            {
                "id": f"p{pageno}-t{ti}",
                "bbox_mm": rect_pt_to_mm(r),
                "rows": rows,
                "cols": cols,
            }
        )
    return out


def extract(pdf_path: str, pages: list[int] | None = None) -> dict:
    """Return {'page_count', 'pages':[{page,size_mm,blocks,images,tables}]}."""
    doc = fitz.open(pdf_path)
    try:
        result = {"page_count": doc.page_count, "pages": []}
        want = set(pages) if pages else None
        for i in range(doc.page_count):
            pageno = i + 1
            if want is not None and pageno not in want:
                continue
            page = doc[i]
            pr = page.rect
            result["pages"].append(
                {
                    "page": pageno,
                    "size_mm": {
                        "w": rect_pt_to_mm(pr)["w"],
                        "h": rect_pt_to_mm(pr)["h"],
                    },
                    "blocks": _text_blocks(page, pageno),
                    "images": _images(page, pageno),
                    "tables": _tables(page, pageno),
                }
            )
        return result
    finally:
        doc.close()
