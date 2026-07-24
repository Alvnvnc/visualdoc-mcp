"""Unit helpers.

PyMuPDF works in PDF points (1/72 inch). Humans and rule files think in mm.
Everything that leaves the core is in millimetres so the agent and the YAML rule
packs speak one language.
"""

MM_PER_PT = 25.4 / 72.0


def pt_to_mm(v: float) -> float:
    return round(v * MM_PER_PT, 2)


def mm_to_pt(v: float) -> float:
    return v / MM_PER_PT


def rect_pt_to_mm(r) -> dict:
    """`r` is a fitz.Rect (or any obj with x0,y0,x1,y1). Returns an mm dict."""
    return {
        "x0": pt_to_mm(r.x0),
        "y0": pt_to_mm(r.y0),
        "x1": pt_to_mm(r.x1),
        "y1": pt_to_mm(r.y1),
        "w": pt_to_mm(r.x1 - r.x0),
        "h": pt_to_mm(r.y1 - r.y0),
    }
