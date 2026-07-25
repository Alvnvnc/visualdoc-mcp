#!/usr/bin/env python3
"""VisualDoc MCP server — Phase 0.

Exposes the layout-inspection spine over MCP (stdio), so the *same* server is
consumed identically by Claude Code and OpenCode. Returns structured JSON only —
no images pushed into model context, which keeps the loop cheap and works even
with text-only models (see docs/01-compatibility.md).

Run:      visualdoc-mcp                    (installed console script)
     or:  python -m visualdoc.server
Inspect:  mcp dev src/visualdoc/server.py
"""

import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP, Image

from visualdoc import __version__
from visualdoc.adapters.docx.autofix import autofix as _autofix
from visualdoc.adapters.docx.patch import SUPPORTED_OPS, apply_ops, get_structure
from visualdoc.adapters.docx.pipeline import build_report
from visualdoc.adapters.docx.render import find_soffice, render_pdf, uno_active
from visualdoc.adapters.docx.validate import validate_docx
from visualdoc.core import raster
from visualdoc.core.diff import diff_reports
from visualdoc.core.errors import VisualDocError


def _default_rules() -> str | None:
    env = os.environ.get("VISUALDOC_RULES")
    if env and os.path.exists(env):
        return env
    # src/visualdoc/server.py -> repo root is parents[2]
    cand = Path(__file__).resolve().parents[2] / "rules" / "general.yaml"
    return str(cand) if cand.exists() else None


DEFAULT_RULES = _default_rules()

mcp = FastMCP("visualdoc")


def _guard(thunk):
    """#3: turn any failure into a structured {ok:false, error} the agent can read,
    instead of an opaque crash. On success, stamp ok:true on dict results."""
    try:
        result = thunk()
    except VisualDocError as e:
        return e.as_response()
    except Exception as e:  # never leak a bare traceback to the client
        return {
            "ok": False,
            "error": {"code": "internal", "type": type(e).__name__, "message": str(e)},
        }
    if isinstance(result, dict) and "ok" not in result:
        return {"ok": True, **result}
    return result


@mcp.tool()
def doc_render_report(
    document: str,
    pages: list[int] | None = None,
    rules: str | None = None,
) -> dict:
    """Render a DOCX to PDF (LibreOffice), extract per-page geometry, and check
    layout rules. Returns structured JSON — no images.

    Use this to *see* whether a document is visually correct: margin/table
    overflow, low-resolution images, likely orphan headings, plus the measured
    size and effective margins of every page.

    Args:
        document: Absolute or relative path to a .docx file.
        pages: Optional 1-based page numbers to report (e.g. [4,5,6]). Omit for all.
        rules: Optional path to a YAML rule pack. Omit to use rules/general.yaml.

    Returns:
        A dict with `summary.headline` (read this first), `summary.counts`, and a
        `pages[]` list. Each page has size_mm, effective_margins_mm, its tables/
        images, and a `warnings[]` list of {rule, severity, target, detail,
        engine_sensitivity}. `engine_sensitivity=dependent` means the finding is
        only valid for the LibreOffice layout and may differ in Word.
    """
    rules_path = rules if rules is not None else DEFAULT_RULES
    return _guard(lambda: build_report(document, pages=pages, rules_path=rules_path))


@mcp.tool()
def doc_selftest() -> dict:
    """Health check: confirm the render + geometry stack is wired up.

    Call this first from a new client to prove the server is alive and that
    LibreOffice / PyMuPDF are reachable, before pointing it at a real document.
    """
    out = {"visualdoc_version": __version__, "ok": True, "checks": {}}
    try:
        out["checks"]["soffice"] = find_soffice()
    except Exception as e:
        out["ok"] = False
        out["checks"]["soffice"] = f"MISSING: {e}"
    try:
        import fitz

        out["checks"]["pymupdf"] = getattr(fitz, "__version__", "unknown")
    except Exception as e:  # pragma: no cover
        out["ok"] = False
        out["checks"]["pymupdf"] = f"MISSING: {e}"
    try:
        import docx  # noqa: F401

        out["checks"]["python_docx"] = "ok"
    except Exception as e:  # pragma: no cover
        out["ok"] = False
        out["checks"]["python_docx"] = f"MISSING: {e}"
    out["checks"]["default_rules"] = DEFAULT_RULES or "(none)"
    out["checks"]["render_backend"] = (
        "uno (persistent, fast)" if uno_active() else "cli (cold soffice, fallback)"
    )
    out["patch_ops"] = SUPPORTED_OPS
    return out


@mcp.tool()
def doc_get_structure(
    document: str,
    assign_anchors: bool = False,
    output: str | None = None,
) -> dict:
    """List the addressable elements of a DOCX with ids AND stable anchors.

    Two ways to address an element as a doc_apply_patch `target`:
      - `id` = `el-N` (document order; stable only within one version), or
      - `anchor` = the paragraph's `w14:paraId` (Word's persistent id; survives
        edits/reordering). Tables anchor via their first cell as `t:{paraId}`.

    assign_anchors=True writes a normalized copy with anchors filled in and returns
    it as `normalized_output` — patch THAT to address by anchor. Default is
    read-only (existing anchors reported, missing ones as null).

    Pass the returned `version_hash` back as `expected_version_hash` so a stale
    plan is rejected. Paragraphs include style/spacing/keep_with_next/
    page_break_before; tables include width_mm and overflows_text_column.
    """
    return _guard(
        lambda: get_structure(document, assign_anchors=assign_anchors, output=output)
    )


@mcp.tool()
def doc_apply_patch(
    document: str,
    ops: list[dict],
    expected_version_hash: str | None = None,
    output: str | None = None,
) -> dict:
    """Apply safe layout ops to a COPY of the DOCX (original untouched), validate
    by reopening the result, and save a revision.

    Each op = {"op": <name>, "target": "el-N" | anchor, ...params}. `target` may be
    a positional `el-N` id or a stable `anchor` (w14:paraId, or `t:{paraId}` for a
    table). Supported ops:
      set_spacing(before_pt?, after_pt?, line?) · set_keep_with_next(enabled) ·
      set_page_break_before(enabled) · set_paragraph_style(style) ·
      set_font(size_pt?, name?) · set_table_width(width_mm)

    Call doc_get_structure first for ids/anchors + version_hash; pass that as
    expected_version_hash. The output always carries anchors so a chain of patches
    stays addressable. Returns {ok, output, version_hash, applied, results[],
    validation}. Each op reports applied/error independently.
    """
    return _guard(
        lambda: apply_ops(
            document, ops, expected_version_hash=expected_version_hash, output=output
        )
    )


@mcp.tool()
def doc_autofix(
    document: str,
    rules: str | None = None,
    max_iter: int = 8,
    mode: str = "safe",
) -> dict:
    """Closed loop as one tool: report → fix → re-render → diff, until nothing is
    left to fix or max_iter. The original file is never modified.

    mode (default 'safe'):
      - 'review' plans the ops without applying (dry run),
      - 'safe' applies renderer-invariant fixes (table wider than the text column
        → fit it),
      - 'full' also pins headings with keep_with_next (prevents orphans) and
        clamps over-large paragraph spacing to the rule-pack caps.

    Regression guard: if an iteration introduces a NEW warning, that revision is
    discarded and the loop stops with the previous good version kept.

    Returns document_final (path to the fixed revision), baseline vs final counts,
    per-iteration `history` with before/after diffs (and `reverted` if rolled
    back), `accepted` (critical==0), and `unresolved` issues that need judgement.
    """
    rules_path = rules if rules is not None else DEFAULT_RULES
    return _guard(
        lambda: _autofix(document, rules_path=rules_path, max_iter=max_iter, mode=mode)
    )


@mcp.tool()
def doc_diff_versions(before: str, after: str, rules: str | None = None) -> dict:
    """Render two DOCX versions and diff their layout reports: what got resolved,
    what regressed (`new`), page-count delta, and per-severity count deltas."""
    rules_path = rules if rules is not None else DEFAULT_RULES

    def _run():
        b = build_report(before, rules_path=rules_path)
        a = build_report(after, rules_path=rules_path)
        return {"before": before, "after": after, "diff": diff_reports(b, a)}

    return _guard(_run)


@mcp.tool()
def doc_get_page_image(document: str, page: int = 1, dpi: int = 150):
    """OPTIONAL visual channel: render ONE page of the DOCX to a PNG for the agent
    to eyeball a specific concern.

    Use sparingly — images are costly in model context (see docs/01-compatibility.md);
    the deterministic doc_render_report (no images) is the primary signal. dpi is
    clamped to 36..300. On failure returns a structured {ok:false, error} instead.
    """

    def _run():
        validate_docx(document)
        pdf, _ = render_pdf(document)
        pc = raster.page_count(pdf)
        if page < 1 or page > pc:
            raise VisualDocError(
                "pages_out_of_range",
                f"Halaman {page} di luar rentang; dokumen punya {pc} halaman.",
                detail={"requested": page, "page_count": pc},
            )
        return Image(data=raster.render_page_png(pdf, page, dpi=dpi), format="png")

    return _guard(_run)


def main() -> None:
    mcp.run()  # stdio transport by default


if __name__ == "__main__":
    main()
