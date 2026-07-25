"""Format-agnostic analysis: PDF + rule config -> structured report body.

`analyze_pdf` is deliberately ignorant of DOCX/LaTeX/engine. An adapter renders
its format to a PDF, then calls this, then wraps the result with format-specific
envelope fields (source path, engine, version hash). Keeping the split here is
what lets one core serve every format.
"""

from . import geometry, rules
from .errors import VisualDocError


def _content_union(page: dict) -> dict | None:
    rects = [b["bbox_mm"] for b in page.get("blocks", [])]
    rects += [im["bbox_mm"] for im in page.get("images", [])]
    if not rects:
        return None
    x0 = min(r["x0"] for r in rects)
    y0 = min(r["y0"] for r in rects)
    x1 = max(r["x1"] for r in rects)
    y1 = max(r["y1"] for r in rects)
    return {
        "x0": x0,
        "y0": y0,
        "x1": x1,
        "y1": y1,
        "w": round(x1 - x0, 2),
        "h": round(y1 - y0, 2),
    }


def _effective_margins(page: dict, content: dict | None) -> dict | None:
    if content is None:
        return None
    w, h = page["size_mm"]["w"], page["size_mm"]["h"]
    return {
        "top": content["y0"],
        "left": content["x0"],
        "right": round(w - content["x1"], 2),
        "bottom": round(h - content["y1"], 2),
    }


def summarize(
    page_count: int,
    pages_out: list[dict],
    is_filtered: bool,
    out_of_range: list[int] | None = None,
    document_warnings: list[dict] | None = None,
) -> dict:
    """Build the summary block from current per-page + document-level warnings.

    Reusable so an adapter can call it AGAIN after post-hoc reconciliation (e.g.
    OOXML table corroboration) and keep counts/headline accurate.
    """
    out_of_range = out_of_range or []
    totals = {"critical": 0, "warning": 0, "info": 0}
    problem_pages = []
    for page in pages_out:
        warns = page.get("warnings", [])
        for w in warns:
            totals[w["severity"]] = totals.get(w["severity"], 0) + 1
        if warns:
            problem_pages.append(
                {"page": page["page"], "rules": sorted({w["rule"] for w in warns})}
            )
    for w in document_warnings or []:
        totals[w["severity"]] = totals.get(w["severity"], 0) + 1

    scope = f"{len(pages_out)}/{page_count}" if is_filtered else str(page_count)
    headline = (
        f"{scope} halaman dianalisis; "
        f"{totals['critical']} critical, {totals['warning']} warning, "
        f"{totals['info']} info."
    )
    if problem_pages:
        headline += " Halaman bermasalah: " + ", ".join(
            f"{p['page']}({'/'.join(p['rules'])})" for p in problem_pages
        )
    elif not document_warnings:
        headline += " Tidak ada pelanggaran aturan terdeteksi."
    if document_warnings:
        headline += f" +{len(document_warnings)} isu struktural (OOXML)."
    if out_of_range:
        headline += f" ⚠ diminta di luar rentang (diabaikan): {out_of_range}."
    return {
        "counts": totals,
        "total_issues": sum(totals.values()),
        "problem_pages": problem_pages,
        "headline": headline,
    }


def analyze_pdf(pdf_path: str, cfg: dict, pages: list[int] | None = None) -> dict:
    """Render-independent analysis. Returns {page_count, summary, pages}."""
    geo = geometry.extract(pdf_path, pages=pages)
    page_count = geo["page_count"]

    # #2: don't silently return a green report for pages that don't exist.
    out_of_range: list[int] = []
    if pages:
        requested = sorted(set(pages))
        out_of_range = [p for p in requested if p < 1 or p > page_count]
        if out_of_range and len(out_of_range) == len(requested):
            raise VisualDocError(
                "pages_out_of_range",
                f"Semua halaman yang diminta di luar rentang; dokumen punya {page_count} halaman.",
                detail={"requested": requested, "page_count": page_count},
            )

    pages_out = []
    for page in geo["pages"]:
        content = _content_union(page)
        pages_out.append(
            {
                "page": page["page"],
                "size_mm": page["size_mm"],
                "content_bbox_mm": content,
                "effective_margins_mm": _effective_margins(page, content),
                "counts": {
                    "blocks": len(page.get("blocks", [])),
                    "tables": len(page.get("tables", [])),
                    "images": len(page.get("images", [])),
                },
                "tables": page.get("tables", []),
                "images": page.get("images", []),
                "warnings": rules.evaluate(page, cfg),
            }
        )

    result = {
        "page_count": page_count,
        "summary": summarize(page_count, pages_out, bool(pages), out_of_range),
        "pages": pages_out,
    }
    if out_of_range:
        result["pages_out_of_range"] = out_of_range
    return result
