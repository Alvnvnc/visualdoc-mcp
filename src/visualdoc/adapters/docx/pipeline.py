"""DOCX orchestration: the format-specific glue the MCP tool calls.

build_report(docx) = render (LibreOffice) -> analyze (shared core) -> attach
declared OOXML metadata -> envelope. A future latex/pipeline.py would compile
with a TeX engine instead and call the very same `analyze_pdf`.
"""

from visualdoc.core import rules as core_rules
from visualdoc.core.report import analyze_pdf

from .meta import declared
from .render import ENGINE, render_pdf
from .validate import validate_docx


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

    return {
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
