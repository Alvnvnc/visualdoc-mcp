"""Report correctness + #2 pages-out-of-range (no false-green for missing pages)."""

import pytest

from visualdoc.adapters.docx.pipeline import build_report
from visualdoc.core.errors import VisualDocError


def test_report_finds_the_two_defects(sample_docx):
    r = build_report(sample_docx)
    assert r["format"] == "docx"
    assert r["page_count"] == 1
    counts = r["summary"]["counts"]
    assert counts["critical"] == 1  # table_overflow
    assert counts["warning"] == 1  # image_low_dpi
    rules = {w["rule"] for p in r["pages"] for w in p["warnings"]}
    assert {"table_overflow", "image_low_dpi"} <= rules


def test_every_warning_tagged_engine_sensitivity(sample_docx):
    r = build_report(sample_docx)
    for p in r["pages"]:
        for w in p["warnings"]:
            assert w["engine_sensitivity"] in ("invariant", "dependent")


def test_all_pages_out_of_range_is_an_error(sample_docx):
    with pytest.raises(VisualDocError) as ei:
        build_report(sample_docx, pages=[99])
    assert ei.value.code == "pages_out_of_range"


def test_some_pages_out_of_range_is_flagged_not_silent(sample_docx):
    r = build_report(sample_docx, pages=[1, 99])
    assert r["pages_out_of_range"] == [99]
    assert [p["page"] for p in r["pages"]] == [1]
    assert "di luar rentang" in r["summary"]["headline"]
