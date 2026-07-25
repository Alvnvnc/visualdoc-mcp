"""#4 — corroborate render table detection with authoritative OOXML widths."""

from visualdoc.adapters.docx.pipeline import build_report, reconcile_tables
from visualdoc.core.report import summarize


def test_render_table_cols_reconciled_to_ooxml(sample_docx):
    r = build_report(sample_docx)
    overflow = [
        w for p in r["pages"] for w in p["warnings"] if w["rule"] == "table_overflow"
    ]
    assert overflow, "expected a table_overflow warning"
    # PyMuPDF saw ~7 cols; OOXML is authoritative at 8 -> message + fields corrected
    assert "x8)" in overflow[0]["detail"]
    assert overflow[0]["ooxml_cols"] == 8
    assert overflow[0]["target_element"].startswith("el-")
    # the render table dict is bridged to its OOXML element and count fixed
    rt = [t for p in r["pages"] for t in p["tables"]][0]
    assert rt["cols"] == 8
    assert rt["element_id"].startswith("el-")
    assert rt["width_mm_ooxml"] is not None


def test_reconcile_surfaces_overflow_the_renderer_missed():
    # renderer found NO tables (e.g. borderless), OOXML says one overflows
    analysis = {"pages": [{"page": 1, "warnings": [], "tables": []}]}
    structure = {
        "elements": [
            {
                "type": "table",
                "id": "el-2",
                "rows": 3,
                "cols": 6,
                "width_mm": 240.0,
                "overflows_text_column": True,
            }
        ]
    }
    doc_warnings = reconcile_tables(analysis, structure)
    assert len(doc_warnings) == 1
    w = doc_warnings[0]
    assert w["rule"] == "table_overflow"
    assert w["severity"] == "critical"
    assert w["source"] == "ooxml"
    assert w["target"] == "el-2"
    assert w["engine_sensitivity"] == "invariant"


def test_summarize_counts_document_warnings():
    pages = [{"page": 1, "warnings": []}]
    dw = [{"rule": "table_overflow", "severity": "critical"}]
    s = summarize(1, pages, False, [], dw)
    assert s["counts"]["critical"] == 1
    assert "struktural" in s["headline"]
