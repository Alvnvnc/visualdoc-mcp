"""DOCX orchestration: the format-specific glue the MCP tool calls.

build_report(docx) = render (LibreOffice) -> analyze (shared core) -> corroborate
tables against OOXML widths -> attach declared metadata -> envelope. A future
latex/pipeline.py would compile with a TeX engine instead and call the very same
`analyze_pdf`.
"""

import re

from visualdoc.core import geometry
from visualdoc.core import rules as core_rules
from visualdoc.core.report import analyze_pdf, summarize

from .mapping import assign_pages, find_orphan_headings
from .meta import declared
from .patch import get_structure
from .render import ENGINE, render_pdf
from .validate import validate_docx


def _ooxml_overflow_warning(target: str, ox: dict) -> dict:
    return {
        "rule": "table_overflow",
        "severity": "critical",
        "target": target,
        "detail": (
            f"Tabel ({ox.get('rows')}x{ox.get('cols')}) lebar OOXML {ox.get('width_mm')}mm "
            f"melewati kolom teks (sumber: OOXML)"
        ),
        "engine_sensitivity": "invariant",
        "source": "ooxml",
    }


def _fix_table_detail(detail: str, ox: dict) -> str:
    # rewrite a leading "Tabel (RxC)" to OOXML's authoritative counts
    return re.sub(r"Tabel \(\d+x\d+\)", f"Tabel ({ox.get('rows')}x{ox.get('cols')})", detail)


def reconcile_tables(analysis: dict, structure: dict) -> list[dict]:
    """#4 — corroborate flaky render table detection with authoritative OOXML widths.

    PyMuPDF `find_tables` is approximate (wrong column counts; misses borderless
    tables entirely). This:
      * reconciles column/row counts in render warnings to OOXML (fixes e.g. 3x7→3x8),
      * bridges each render table to its OOXML `element_id`,
      * catches overflows the renderer missed so the report never silently drops one.

    Returns document-level (page-independent) structural warnings. Mutates `analysis`.
    """
    ooxml = [e for e in structure.get("elements", []) if e["type"] == "table"]
    render = [(page, t) for page in analysis["pages"] for t in page.get("tables", [])]
    doc_warnings: list[dict] = []

    if ooxml and len(ooxml) == len(render):
        for (page, rt), ox in zip(render, ooxml):
            rt["cols"] = ox.get("cols")
            rt["rows"] = ox.get("rows")
            rt["width_mm_ooxml"] = ox.get("width_mm")
            rt["element_id"] = ox["id"]  # bridge render table -> OOXML element
            flagged = False
            for w in page["warnings"]:
                if w["rule"] == "table_overflow" and w["target"] == rt["id"]:
                    w["detail"] = _fix_table_detail(w["detail"], ox)
                    w["target_element"] = ox["id"]
                    w["ooxml_cols"] = ox.get("cols")
                    flagged = True
            if ox.get("overflows_text_column") and not flagged:
                w = _ooxml_overflow_warning(rt["id"], ox)
                w["target_element"] = ox["id"]
                page["warnings"].append(w)
    else:
        # can't map render<->OOXML 1:1 (renderer missed/merged tables) -> surface
        # OOXML overflows at document level so a real overflow is never lost.
        for ox in ooxml:
            if ox.get("overflows_text_column"):
                doc_warnings.append(_ooxml_overflow_warning(ox["id"], ox))
    return doc_warnings


def build_report(
    docx_path: str,
    pages: list[int] | None = None,
    rules_path: str | None = None,
) -> dict:
    docx_path = validate_docx(docx_path)  # #1: fail loudly on a bad/non DOCX
    cfg = core_rules.load_cfg(rules_path)

    pdf_path, dhash = render_pdf(docx_path)
    analysis = analyze_pdf(pdf_path, cfg, pages=pages)

    try:
        meta = declared(docx_path)
    except Exception as e:  # never let metadata reading sink the whole report
        meta = {"error": f"declared() failed: {e}"}

    # #4 + element↔page mapping — full-doc only, because page filtering breaks the
    # positional render<->OOXML alignment. One get_structure feeds all three:
    # table corroboration, the element↔page map, and style-accurate orphan detection.
    element_pages = None
    if pages is None:
        try:
            structure = get_structure(docx_path)
        except Exception:
            structure = None
        document_warnings: list[dict] = []
        if structure is not None:
            try:
                document_warnings = reconcile_tables(analysis, structure)
            except Exception:
                document_warnings = []
            # approach B: align rendered blocks <-> OOXML elements by text (no
            # marker injection, so the canonical pagination is left untouched). The
            # lean report drops raw blocks, so re-read them from the cached PDF; the
            # table<->page bridge comes from the already-reconciled analysis tables.
            try:
                geo_pages = geometry.extract(pdf_path)["pages"]
                tbl_page: dict[str, int] = {}
                for pg in analysis["pages"]:
                    for t in pg.get("tables", []):
                        eid = t.get("element_id")
                        if eid and eid not in tbl_page:
                            tbl_page[eid] = pg["page"]
                page_map = assign_pages(
                    geo_pages, structure["elements"], tbl_page=tbl_page
                )
                element_pages = {eid: pm["page"] for eid, pm in page_map.items()}
                orphans = find_orphan_headings(structure["elements"], page_map, cfg)
            except Exception:
                orphans = []
            # orphans now carry a real page -> attach to that page's warnings so
            # they surface under the right page (fall back to doc-level if unmapped)
            page_index = {p["page"]: p for p in analysis["pages"]}
            for o in orphans:
                target_pg = page_index.get(o.get("page"))
                if target_pg is not None:
                    target_pg["warnings"].append(o)
                else:
                    document_warnings.append(o)
        if document_warnings:
            analysis["document_warnings"] = document_warnings
        analysis["summary"] = summarize(
            analysis["page_count"], analysis["pages"], False, [], document_warnings
        )

    result = {
        "tool": "doc_render_report",
        "format": "docx",
        "document": docx_path,
        "version_hash": dhash,
        "engine": ENGINE,
        "pdf_cache": pdf_path,
        "rules_file": rules_path or "(default)",
        "declared": meta,
        **analysis,
    }
    if element_pages is not None:
        result["element_pages"] = element_pages
    return result
