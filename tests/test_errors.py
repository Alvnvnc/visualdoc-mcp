"""#3 — structured errors at the server (tool) layer: {ok:false, error} not a crash."""

from mcp.server.fastmcp import Image

from visualdoc import server


def test_happy_path_is_ok_true(sample_docx):
    r = server.doc_render_report(sample_docx)
    assert r["ok"] is True
    assert r["summary"]["counts"]["critical"] == 1


def test_not_found_is_structured(sample_docx):
    r = server.doc_render_report("/no/such/file.docx")
    assert r["ok"] is False
    assert r["error"]["code"] == "not_found"


def test_invalid_docx_is_structured(tmp_path):
    f = tmp_path / "x.docx"
    f.write_text("nope")
    r = server.doc_render_report(str(f))
    assert r["ok"] is False
    assert r["error"]["code"] == "invalid_docx"


def test_pages_out_of_range_is_structured(sample_docx):
    r = server.doc_render_report(sample_docx, pages=[99])
    assert r["ok"] is False
    assert r["error"]["code"] == "pages_out_of_range"


def test_get_structure_bad_input_is_structured(sample_docx):
    r = server.doc_get_structure("/no/such/file.docx")
    assert r["ok"] is False
    assert r["error"]["code"] == "not_found"


def test_image_out_of_range_is_structured(sample_docx):
    r = server.doc_get_page_image(sample_docx, page=99)
    assert isinstance(r, dict)
    assert r["error"]["code"] == "pages_out_of_range"


def test_image_happy_path_returns_image(sample_docx):
    r = server.doc_get_page_image(sample_docx, page=1, dpi=96)
    assert isinstance(r, Image)


def test_selftest_reports_ok(sample_docx):
    r = server.doc_selftest()
    assert r["ok"] is True
    assert "set_table_width" in r["patch_ops"]
