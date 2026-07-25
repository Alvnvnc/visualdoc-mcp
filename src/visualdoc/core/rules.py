"""Deterministic layout rule engine.

Runs on the geometry numbers only — no vision. Each rule turns a measurable
condition into a warning with a severity, a target element id, and a
human-readable reason.

Engine sensitivity: some conditions are renderer-INVARIANT (a table wider than
the text column overflows in Word, LibreOffice, or a PDF from LaTeX alike),
while others are renderer-DEPENDENT (orphan headings, exact page breaks depend
on the engine that laid the page out). Each rule below is tagged so a caller can
judge how far a finding generalises beyond the engine that produced the PDF.

Severities: critical > warning > info.
"""

import os
from collections import Counter

import yaml

from .errors import VisualDocError

DEFAULT_CFG = {
    "tolerance_mm": 1.5,
    "margins": {"top": 20, "bottom": 20, "left": 25, "right": 20},
    "tables": {"overflow_allowed": False, "indent_tolerance_mm": 2.5},
    "images": {"min_dpi": 150},
    "headings": {
        "orphan_allowed": False,
        "bottom_zone_pct": 12,
        "enforce_keep_with_next": True,  # doc_autofix mode=full
    },
    "paragraph_spacing": {  # doc_autofix mode=full clamps to these
        "max_before_pt": 24,
        "max_after_pt": 24,
    },
}

# How much each rule generalises across rendering engines.
#   "invariant"  -> a geometry/structure fact true in any renderer
#   "dependent"  -> only valid for the engine that produced this PDF
ENGINE_SENSITIVITY = {
    "table_overflow": "invariant",
    "margin_overflow": "invariant",
    "image_low_dpi": "invariant",
    "orphan_heading": "dependent",
}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _validate_cfg(cfg: dict, path: str) -> None:
    if cfg.get("tolerance_mm") is not None and not _num(cfg["tolerance_mm"]):
        raise VisualDocError("invalid_rules", f"tolerance_mm harus angka: {path}")
    for side in ("top", "bottom", "left", "right"):
        v = cfg["margins"].get(side)
        if v is not None and not _num(v):
            raise VisualDocError("invalid_rules", f"margins.{side} harus angka (mm): {path}")
    md = cfg["images"].get("min_dpi")
    if md is not None and not _num(md):
        raise VisualDocError("invalid_rules", f"images.min_dpi harus angka: {path}")


def load_cfg(path: str | None) -> dict:
    if not path:
        return DEFAULT_CFG
    if not os.path.exists(path):
        raise VisualDocError("invalid_rules", f"File rules tidak ditemukan: {path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            loaded = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise VisualDocError("invalid_rules", f"YAML rules tidak valid: {path}", detail=str(e))
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        raise VisualDocError(
            "invalid_rules",
            f"Rules harus berupa mapping YAML, dapat {type(loaded).__name__}: {path}",
        )
    # shallow-merge onto defaults so a partial rule file still works
    cfg = {**DEFAULT_CFG, **loaded}
    for k in ("margins", "tables", "images", "headings", "paragraph_spacing"):
        section = loaded.get(k)
        if section is not None and not isinstance(section, dict):
            raise VisualDocError("invalid_rules", f"Bagian '{k}' harus mapping: {path}")
        cfg[k] = {**DEFAULT_CFG[k], **(section or {})}
    _validate_cfg(cfg, path)
    return cfg


def _warn(rule, severity, target, detail, bbox=None) -> dict:
    w = {
        "rule": rule,
        "severity": severity,
        "target": target,
        "detail": detail,
        "engine_sensitivity": ENGINE_SENSITIVITY.get(rule, "dependent"),
    }
    if bbox is not None:
        w["bbox_mm"] = bbox
    return w


def _inside_any(bb, tables, pad=1.0) -> bool:
    for t in tables:
        tb = t["bbox_mm"]
        if (
            bb["x0"] >= tb["x0"] - pad
            and bb["y0"] >= tb["y0"] - pad
            and bb["x1"] <= tb["x1"] + pad
            and bb["y1"] <= tb["y1"] + pad
        ):
            return True
    return False


def _infer_body_size(blocks) -> float | None:
    c: Counter = Counter()
    for b in blocks:
        sz = b.get("size_pt")
        if sz:
            c[sz] += max(1, len(b.get("text", "")))  # weight by text length
    return c.most_common(1)[0][0] if c else None


def evaluate(page: dict, cfg: dict) -> list[dict]:
    tol = cfg.get("tolerance_mm", 1.5)
    m = cfg.get("margins", {})
    page_w = page["size_mm"]["w"]
    page_h = page["size_mm"]["h"]

    x_left = m.get("left")
    x_right = page_w - m["right"] if m.get("right") is not None else None
    warns: list[dict] = []

    def h_overflow(bb, left_tol=None) -> list[str]:
        lt = tol if left_tol is None else left_tol
        out = []
        if x_left is not None and bb["x0"] < x_left - lt:
            out.append(f"{round(x_left - bb['x0'], 1)}mm ke luar margin kiri")
        if x_right is not None and bb["x1"] > x_right + tol:
            out.append(f"{round(bb['x1'] - x_right, 1)}mm melewati margin kanan")
        return out

    tables = page.get("tables", [])
    tcfg = cfg.get("tables", {})
    tables_forbidden = not tcfg.get("overflow_allowed", True)
    # Word/LibreOffice render a table's border ~1.9mm (108-twip default cell
    # margin) left of the text margin — absorb that on the LEFT so a correctly
    # fitted table is not flagged. The RIGHT edge keeps normal tolerance.
    table_indent_tol = tcfg.get("indent_tolerance_mm", 2.5)

    # Tables (highest-value signal: "tabel melewati kolom")
    for t in tables:
        ov = h_overflow(t["bbox_mm"], left_tol=table_indent_tol)
        if ov and tables_forbidden:
            warns.append(
                _warn(
                    "table_overflow",
                    "critical",
                    t["id"],
                    f"Tabel ({t.get('rows')}x{t.get('cols')}) overflow: "
                    + "; ".join(ov),
                    t["bbox_mm"],
                )
            )

    # Text blocks (skip those inside a detected table — the table rule covers them)
    for b in page.get("blocks", []):
        if _inside_any(b["bbox_mm"], tables):
            continue
        ov = h_overflow(b["bbox_mm"])
        if ov:
            snippet = b.get("text", "")[:40]
            warns.append(
                _warn(
                    "margin_overflow",
                    "warning",
                    b["id"],
                    f"Teks {' & '.join(ov)} — “{snippet}”",
                    b["bbox_mm"],
                )
            )

    # Images: margin overflow + minimum DPI
    min_dpi = cfg.get("images", {}).get("min_dpi")
    for im in page.get("images", []):
        ov = h_overflow(im["bbox_mm"])
        if ov:
            warns.append(
                _warn(
                    "margin_overflow",
                    "warning",
                    im["id"],
                    f"Gambar {' & '.join(ov)}",
                    im["bbox_mm"],
                )
            )
        if min_dpi and im.get("dpi") is not None and im["dpi"] < min_dpi:
            warns.append(
                _warn(
                    "image_low_dpi",
                    "warning",
                    im["id"],
                    f"Resolusi {im['dpi']} dpi < minimum {min_dpi} dpi "
                    f"(px {im['px'][0]}x{im['px'][1]})",
                    im["bbox_mm"],
                )
            )

    # Orphan headings — heuristic, deliberately low-confidence (info) AND
    # renderer-dependent. Real heading detection needs OOXML style mapping.
    hcfg = cfg.get("headings", {})
    if not hcfg.get("orphan_allowed", True):
        body = _infer_body_size(page.get("blocks", []))
        zone = hcfg.get("bottom_zone_pct", 12)
        y_threshold = page_h * (1 - zone / 100.0)
        if body:
            for b in page.get("blocks", []):
                sz = b.get("size_pt")
                txt = b.get("text", "")
                if (
                    sz
                    and sz >= body + 1.5
                    and len(txt) < 120
                    and b["bbox_mm"]["y0"] >= y_threshold
                ):
                    warns.append(
                        _warn(
                            "orphan_heading",
                            "info",
                            b["id"],
                            f"Mungkin heading yatim di dasar halaman "
                            f"(font {sz}pt vs body {body}pt): “{txt[:40]}” "
                            f"— heuristik, verifikasi visual disarankan",
                            b["bbox_mm"],
                        )
                    )

    return warns
