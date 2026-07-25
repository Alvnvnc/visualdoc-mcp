"""Structure enumeration, stable anchors, safe ops, round-trip + stale guard."""

from visualdoc.adapters.docx.patch import apply_ops, get_structure
from visualdoc.adapters.docx.pipeline import build_report


def test_structure_reads_text_column_and_table(sample_docx):
    st = get_structure(sample_docx)
    assert st["text_column_mm"] == 165.0
    tables = [e for e in st["elements"] if e["type"] == "table"]
    assert len(tables) == 1
    assert tables[0]["overflows_text_column"] is True


def test_assign_anchors_fills_every_element(sample_docx):
    st = get_structure(sample_docx, assign_anchors=True)
    assert st["normalized_output"]
    assert st["n_anchored"] == st["n_elements"]
    assert all(e["anchor"] for e in st["elements"])


def test_patch_resolves_by_anchor(sample_docx):
    st = get_structure(sample_docx, assign_anchors=True)
    head = next(e for e in st["elements"] if e["type"] == "paragraph" and e["is_heading"])
    res = apply_ops(
        st["normalized_output"],
        [{"op": "set_keep_with_next", "target": head["anchor"], "enabled": True}],
        expected_version_hash=st["version_hash"],
    )
    assert res["ok"]
    st2 = get_structure(res["output"])
    same = next(e for e in st2["elements"] if e["anchor"] == head["anchor"])
    assert same["keep_with_next"] is True


def test_table_fit_clears_the_critical(sample_docx):
    st = get_structure(sample_docx)
    tbl = next(e for e in st["elements"] if e["type"] == "table")
    before = build_report(sample_docx)
    res = apply_ops(
        sample_docx,
        [{"op": "set_table_width", "target": tbl["id"], "width_mm": st["text_column_mm"]}],
        expected_version_hash=st["version_hash"],
    )
    after = build_report(res["output"])
    assert before["summary"]["counts"]["critical"] == 1
    assert after["summary"]["counts"]["critical"] == 0


def test_stale_version_is_rejected(sample_docx):
    st = get_structure(sample_docx)
    tbl = next(e for e in st["elements"] if e["type"] == "table")
    res = apply_ops(
        sample_docx,
        [{"op": "set_table_width", "target": tbl["id"], "width_mm": 100}],
        expected_version_hash="deadbeef0000",
    )
    assert res["ok"] is False
    assert res["error"]["code"] == "stale_version"


def test_op_errors_are_isolated(sample_docx):
    st = get_structure(sample_docx)
    para = next(e for e in st["elements"] if e["type"] == "paragraph")
    res = apply_ops(
        sample_docx,
        [
            {"op": "set_keep_with_next", "target": para["id"], "enabled": True},  # ok
            {"op": "bogus_op", "target": para["id"]},  # unknown op
            {"op": "set_table_width", "target": para["id"], "width_mm": 100},  # wrong kind
            {"op": "set_keep_with_next", "target": "el-999", "enabled": True},  # bad target
        ],
        expected_version_hash=st["version_hash"],
    )
    assert [r["status"] for r in res["results"]] == ["applied", "error", "error", "error"]
    assert res["applied"] == 1
    assert res["ok"] is True  # >=1 applied + round-trip validation passed


def test_empty_ops_is_no_ops_and_writes_nothing(sample_docx):
    res = apply_ops(sample_docx, [])
    assert res["ok"] is False
    assert res["error"]["code"] == "no_ops"
    assert res.get("output") is None


def test_all_failed_ops_writes_no_file_and_says_why(sample_docx):
    st = get_structure(sample_docx)
    res = apply_ops(
        sample_docx,
        [{"op": "bogus_op", "target": "el-0"}],
        expected_version_hash=st["version_hash"],
    )
    assert res["ok"] is False
    assert res["error"]["code"] == "no_ops_applied"
    assert res["output"] is None
    assert res["applied"] == 0
    assert res["error"]["detail"]  # includes the per-op reason(s)


def test_output_cannot_overwrite_input(sample_docx):
    st = get_structure(sample_docx)
    para = next(e for e in st["elements"] if e["type"] == "paragraph")
    res = apply_ops(
        sample_docx,
        [{"op": "set_keep_with_next", "target": para["id"], "enabled": True}],
        expected_version_hash=st["version_hash"],
        output=sample_docx,
    )
    assert res["ok"] is False
    assert res["error"]["code"] == "bad_argument"


def test_set_font_on_runless_paragraph_errors(tmp_path):
    from docx import Document

    d = Document()
    d.add_paragraph("")  # empty -> no runs
    p = tmp_path / "empty.docx"
    d.save(str(p))
    st = get_structure(str(p))
    para = next(e for e in st["elements"] if e["type"] == "paragraph")
    res = apply_ops(
        str(p),
        [{"op": "set_font", "target": para["id"], "name": "Arial"}],
        expected_version_hash=st["version_hash"],
    )
    assert res["results"][0]["status"] == "error"
    assert "tanpa run" in res["results"][0]["detail"]


def test_paragraph_ops_persist(sample_docx):
    st = get_structure(sample_docx)
    body = next(
        e for e in st["elements"] if e["type"] == "paragraph" and not e["is_heading"]
    )
    res = apply_ops(
        sample_docx,
        [
            {"op": "set_spacing", "target": body["id"], "before_pt": 6, "after_pt": 6},
            {"op": "set_page_break_before", "target": body["id"], "enabled": True},
            {"op": "set_paragraph_style", "target": body["id"], "style": "Normal"},
        ],
        expected_version_hash=st["version_hash"],
    )
    assert res["ok"]
    st2 = get_structure(res["output"])
    b2 = next(e for e in st2["elements"] if e["id"] == body["id"])
    assert b2["page_break_before"] is True
    assert b2["spacing"]["before_pt"] == 6.0
