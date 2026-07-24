"""Declared structure from the DOCX itself (python-docx).

The *intended* page/margin settings from OOXML section properties. Supplementary:
the rule engine judges against the rendered ink and the required rule values,
because declared margins can differ from what a renderer lays out.

Note: DOCX has no notion of "pages", so nothing here maps an element to a page
number. That join happens only after render (Phase 1, via anchor markers) — and
is precisely the thing LaTeX gets for free via SyncTeX (see docs/02-preview-model.md).
"""

from docx import Document


def _mm(length) -> float | None:
    try:
        return round(length.mm, 2) if length is not None else None
    except Exception:
        return None


def _orientation(section) -> str:
    try:
        return "landscape" if int(section.orientation) == 1 else "portrait"
    except Exception:
        return "portrait"


def declared(docx_path: str) -> dict:
    doc = Document(docx_path)
    sections = []
    for si, s in enumerate(doc.sections):
        sections.append(
            {
                "index": si,
                "orientation": _orientation(s),
                "page_width_mm": _mm(s.page_width),
                "page_height_mm": _mm(s.page_height),
                "margins_mm": {
                    "top": _mm(s.top_margin),
                    "bottom": _mm(s.bottom_margin),
                    "left": _mm(s.left_margin),
                    "right": _mm(s.right_margin),
                },
            }
        )

    styles_used: dict[str, int] = {}
    for p in doc.paragraphs:
        name = p.style.name if p.style is not None else None
        if name:
            styles_used[name] = styles_used.get(name, 0) + 1

    return {
        "sections": sections,
        "n_paragraphs": len(doc.paragraphs),
        "n_tables": len(doc.tables),
        "paragraph_styles": dict(
            sorted(styles_used.items(), key=lambda kv: -kv[1])
        ),
    }
