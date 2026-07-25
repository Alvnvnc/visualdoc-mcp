"""Element↔page mapping (approach B, text alignment) + style-accurate orphans."""

from docx import Document

from visualdoc.adapters.docx.mapping import assign_pages, find_orphan_headings
from visualdoc.adapters.docx.pipeline import build_report


def _pages(specs):
    """specs = list-per-page of block texts -> analysis-shaped pages."""
    bb = {"x0": 0, "y0": 0, "x1": 1, "y1": 1}
    return [
        {
            "page": i + 1,
            "blocks": [{"text": t, "bbox_mm": bb} for t in texts],
            "tables": [],
        }
        for i, texts in enumerate(specs)
    ]


# ---- assign_pages (pure) -----------------------------------------------------


def test_assign_pages_basic_sequence():
    pages = _pages([["Judul", "Satu paragraf"], ["Dua paragraf", "Tiga"]])
    els = [
        {"id": "el-0", "type": "paragraph", "text": "Judul"},
        {"id": "el-1", "type": "paragraph", "text": "Satu paragraf"},
        {"id": "el-2", "type": "paragraph", "text": "Dua paragraf"},
        {"id": "el-3", "type": "paragraph", "text": "Tiga"},
    ]
    m = assign_pages(pages, els)
    assert (m["el-0"]["page"], m["el-1"]["page"]) == (1, 1)
    assert (m["el-2"]["page"], m["el-3"]["page"]) == (2, 2)
    assert all(not v["inferred"] for v in m.values())


def test_assign_pages_empty_paragraph_is_inferred():
    pages = _pages([["Awal"], ["Akhir"]])
    els = [
        {"id": "el-0", "type": "paragraph", "text": "Awal"},
        {"id": "el-1", "type": "paragraph", "text": ""},  # empty -> carried + inferred
        {"id": "el-2", "type": "paragraph", "text": "Akhir"},
    ]
    m = assign_pages(pages, els)
    assert m["el-1"]["inferred"] is True
    assert (m["el-0"]["page"], m["el-2"]["page"]) == (1, 2)


def test_assign_pages_tolerates_unmatched_render_block():
    # a header/artifact block the renderer adds and no element owns
    pages = _pages([["HEADER ARTIFACT", "Isi nyata"], ["Halaman dua"]])
    els = [
        {"id": "el-0", "type": "paragraph", "text": "Isi nyata"},
        {"id": "el-1", "type": "paragraph", "text": "Halaman dua"},
    ]
    m = assign_pages(pages, els)
    assert m["el-0"]["page"] == 1 and not m["el-0"]["inferred"]
    assert m["el-1"]["page"] == 2


def test_assign_pages_uses_bridged_table_page():
    pages = [
        {"page": 1, "blocks": [{"text": "sebelum", "bbox_mm": {}}], "tables": []},
        {"page": 2, "blocks": [], "tables": [{"element_id": "el-1", "bbox_mm": {}}]},
    ]
    els = [
        {"id": "el-0", "type": "paragraph", "text": "sebelum"},
        {"id": "el-1", "type": "table", "text": ""},
    ]
    m = assign_pages(pages, els)
    assert m["el-1"] == {"page": 2, "inferred": False}


# ---- find_orphan_headings (pure) ---------------------------------------------

_CFG = {"headings": {"orphan_allowed": False}}


def test_orphan_when_body_on_next_page():
    els = [
        {"id": "el-0", "type": "paragraph", "is_heading": False, "text": "isi"},
        {"id": "el-1", "type": "paragraph", "is_heading": True, "text": "Bab 2"},
        {"id": "el-2", "type": "paragraph", "is_heading": False, "text": "isi bab 2"},
    ]
    page_map = {"el-0": {"page": 1}, "el-1": {"page": 1}, "el-2": {"page": 2}}
    f = find_orphan_headings(els, page_map, _CFG)
    assert len(f) == 1
    assert f[0]["target"] == "el-1" and f[0]["rule"] == "orphan_heading"
    assert f[0]["engine_sensitivity"] == "dependent"


def test_no_orphan_when_heading_and_body_same_page():
    els = [
        {"id": "el-0", "type": "paragraph", "is_heading": True, "text": "Bab 1"},
        {"id": "el-1", "type": "paragraph", "is_heading": False, "text": "isi"},
    ]
    page_map = {"el-0": {"page": 1}, "el-1": {"page": 1}}
    assert find_orphan_headings(els, page_map, _CFG) == []


def test_trailing_heading_is_not_orphan():
    els = [{"id": "el-0", "type": "paragraph", "is_heading": True, "text": "Akhir"}]
    assert find_orphan_headings(els, {"el-0": {"page": 3}}, _CFG) == []


def test_orphan_detection_respects_config_off():
    els = [
        {"id": "el-0", "type": "paragraph", "is_heading": True, "text": "H"},
        {"id": "el-1", "type": "paragraph", "is_heading": False, "text": "b"},
    ]
    page_map = {"el-0": {"page": 1}, "el-1": {"page": 2}}
    assert find_orphan_headings(els, page_map, {"headings": {"orphan_allowed": True}}) == []


# ---- end-to-end through a real render ----------------------------------------


def test_end_to_end_orphan_and_element_pages(tmp_path):
    d = Document()
    for i in range(3):
        d.add_paragraph(("Paragraf pengisi nomor %d. " % i) * 3)
    h = d.add_heading("Bagian Yatim", level=1)
    h.paragraph_format.keep_with_next = False  # don't let it ride to the body's page
    body = d.add_paragraph("Isi bagian yang dipaksa ke halaman berikutnya.")
    body.paragraph_format.page_break_before = True  # force body onto page 2
    p = tmp_path / "orphan.docx"
    d.save(str(p))

    r = build_report(str(p))
    orphans = [
        w for pg in r["pages"] for w in pg["warnings"] if w["rule"] == "orphan_heading"
    ]
    assert orphans, "harus mendeteksi heading yatim (style OOXML + peta halaman)"
    hid = orphans[0]["target"]
    ep = r["element_pages"]
    assert hid in ep
    # the heading begins before the body it introduces
    body_ids = [
        e for e in ep if ep[e] > ep[hid]
    ]
    assert body_ids, "isi setelah heading harus berada di halaman lebih akhir"
