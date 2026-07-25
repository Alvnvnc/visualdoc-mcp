"""DOCX structure enumeration + safe, validated patch operations.

Addressing model (see docs/02-preview-model.md, Consequence C): DOCX has stable
*element* identity but no page numbers. Two ways to name an element:

  * positional `el-{i}` — document order; stable only within one version.
  * stable `anchor` — the paragraph's `w14:paraId` (Word's own persistent id,
    which survives edits and reordering). We assign one where missing. Tables,
    which have no paraId, anchor via their first cell's paragraph as `t:{paraId}`.

`doc_apply_patch` accepts either form as `target`, and always writes anchors into
its output so a chain of patches stays addressable. Pass `expected_version_hash`
so a stale plan is rejected instead of hitting the wrong element. Every patch is
followed by round-trip validation (reopen the saved docx).
"""

import hashlib
import os
import tempfile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.shared import Pt, Twips
from docx.table import Table
from docx.text.paragraph import Paragraph

from .render import doc_hash
from .validate import validate_docx

TWIPS_PER_MM = 1440.0 / 25.4

W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W14_PARAID = f"{{{W14}}}paraId"


def _twips(mm: float) -> int:
    return int(round(mm * TWIPS_PER_MM))


def _pt(length) -> float | None:
    try:
        return round(length.pt, 1) if length is not None else None
    except Exception:
        return None


# ----- element enumeration & stable anchors -----------------------------------


def iter_block_items(doc):
    """Yield (id, kind, proxy) for each body-level paragraph/table, in order."""
    i = 0
    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield f"el-{i}", "paragraph", Paragraph(child, doc)
            i += 1
        elif isinstance(child, CT_Tbl):
            yield f"el-{i}", "table", Table(child, doc)
            i += 1
        # skip w:sectPr and anything else


def _para_id(p_ct) -> str | None:
    return p_ct.get(W14_PARAID)


def _table_first_para(table):
    try:
        cell = table.rows[0].cells[0]
        return cell.paragraphs[0] if cell.paragraphs else None
    except Exception:
        return None


def _table_anchor(table) -> str | None:
    fp = _table_first_para(table)
    pid = _para_id(fp._p) if fp is not None else None
    return f"t:{pid}" if pid else None


def _gen_paraid(seed: str, used: set) -> str:
    pid = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8].upper()
    n = 0
    while pid in used or pid == "00000000":
        n += 1
        pid = hashlib.sha1(f"{seed}#{n}".encode("utf-8")).hexdigest()[:8].upper()
    used.add(pid)
    return pid


def _ensure_para_ids(doc) -> int:
    """Assign w14:paraId to body paragraphs / table-first-paragraphs that lack
    one. Deterministic + unique within the document. Returns count assigned."""
    used = set()
    targets = []  # (proxy_para, seed)
    for eid, kind, proxy in iter_block_items(doc):
        if kind == "paragraph":
            para = proxy
        else:
            para = _table_first_para(proxy)
            if para is None:
                continue
        pid = _para_id(para._p)
        if pid:
            used.add(pid)
        else:
            targets.append((para, f"{eid}:{(para.text or '')[:40]}"))
    for para, seed in targets:
        para._p.set(W14_PARAID, _gen_paraid(seed, used))
    return len(targets)


def _text_column_mm(doc) -> float | None:
    # NB: Length - Length returns a plain int (EMU) with no .mm, so take .mm first.
    try:
        s = doc.sections[0]
        if (
            s.page_width is not None
            and s.left_margin is not None
            and s.right_margin is not None
        ):
            return round(s.page_width.mm - s.left_margin.mm - s.right_margin.mm, 1)
    except Exception:
        pass
    return None


def _table_width_mm(table) -> float | None:
    cols = table._tbl.tblGrid.findall(qn("w:gridCol"))
    widths = [int(gc.get(qn("w:w")) or 0) for gc in cols]
    total = sum(widths)
    return round(total / TWIPS_PER_MM, 1) if total > 0 else None


def _is_heading(style_name: str | None) -> bool:
    if not style_name:
        return False
    return style_name == "Title" or style_name.startswith("Heading")


def _normalized_path(input_path: str, dhash: str) -> str:
    d = os.path.join(tempfile.gettempdir(), "vdoc-normalized", dhash)
    os.makedirs(d, exist_ok=True)
    stem = os.path.splitext(os.path.basename(input_path))[0]
    return os.path.join(d, f"{stem}.anchored.docx")


def _element_dict(eid, kind, proxy, text_col) -> dict:
    if kind == "paragraph":
        pf = proxy.paragraph_format
        style = proxy.style.name if proxy.style is not None else None
        line = pf.line_spacing
        return {
            "id": eid,
            "anchor": _para_id(proxy._p),
            "type": "paragraph",
            "style": style,
            "is_heading": _is_heading(style),
            "text": (proxy.text or "")[:100],
            "spacing": {
                "before_pt": _pt(pf.space_before),
                "after_pt": _pt(pf.space_after),
                "line": line if isinstance(line, (int, float)) else _pt(line),
            },
            "keep_with_next": pf.keep_with_next,
            "page_break_before": pf.page_break_before,
        }
    width = _table_width_mm(proxy)
    return {
        "id": eid,
        "anchor": _table_anchor(proxy),
        "type": "table",
        "rows": len(proxy.rows),
        "cols": len(proxy.columns),
        "width_mm": width,
        "overflows_text_column": (
            width is not None and text_col is not None and width > text_col + 1.5
        ),
    }


def get_structure(
    docx_path: str,
    assign_anchors: bool = False,
    output: str | None = None,
) -> dict:
    """Enumerate addressable elements with properties + stable anchors.

    assign_anchors=True writes a normalized copy with w14:paraId filled in and
    reports it as `normalized_output` (patch THAT to address by anchor). Default
    is read-only: existing paraIds are reported as `anchor`, missing ones as null.
    """
    docx_path = validate_docx(docx_path)
    doc = Document(docx_path)

    described = docx_path
    normalized_output = None
    if assign_anchors:
        _ensure_para_ids(doc)
        output = output or _normalized_path(docx_path, doc_hash(docx_path))
        os.makedirs(os.path.dirname(output), exist_ok=True)
        doc.save(output)
        doc = Document(output)
        described = normalized_output = output

    text_col = _text_column_mm(doc)
    elements = [
        _element_dict(eid, kind, proxy, text_col)
        for eid, kind, proxy in iter_block_items(doc)
    ]
    n_anchored = sum(1 for e in elements if e.get("anchor"))
    result = {
        "document": described,
        "source": docx_path,
        "version_hash": doc_hash(described),
        "text_column_mm": text_col,
        "n_elements": len(elements),
        "n_anchored": n_anchored,
        "elements": elements,
    }
    if normalized_output:
        result["normalized_output"] = normalized_output
    return result


# ----- operations -------------------------------------------------------------


def _op_set_spacing(kind, proxy, p):
    if kind != "paragraph":
        raise ValueError("set_spacing hanya untuk paragraph")
    pf = proxy.paragraph_format
    if p.get("before_pt") is not None:
        pf.space_before = Pt(p["before_pt"])
    if p.get("after_pt") is not None:
        pf.space_after = Pt(p["after_pt"])
    if p.get("line") is not None:
        pf.line_spacing = p["line"]
    return "spacing diset"


def _op_keep_with_next(kind, proxy, p):
    if kind != "paragraph":
        raise ValueError("set_keep_with_next hanya untuk paragraph")
    proxy.paragraph_format.keep_with_next = bool(p.get("enabled", True))
    return f"keep_with_next={bool(p.get('enabled', True))}"


def _op_page_break_before(kind, proxy, p):
    if kind != "paragraph":
        raise ValueError("set_page_break_before hanya untuk paragraph")
    proxy.paragraph_format.page_break_before = bool(p.get("enabled", True))
    return f"page_break_before={bool(p.get('enabled', True))}"


def _op_set_style(kind, proxy, p):
    if kind != "paragraph":
        raise ValueError("set_paragraph_style hanya untuk paragraph")
    style = p["style"]
    proxy.style = style  # raises KeyError if the style does not exist
    return f"style={style}"


def _op_set_font(kind, proxy, p):
    if kind != "paragraph":
        raise ValueError("set_font hanya untuk paragraph")
    runs = proxy.runs
    if not runs:
        raise ValueError(
            "paragraf tanpa run — set_font tidak berpengaruh (paragraf kosong)"
        )
    for run in runs:
        if p.get("size_pt") is not None:
            run.font.size = Pt(p["size_pt"])
        if p.get("name") is not None:
            name = p["name"]
            run.font.name = name  # sets w:rFonts ascii + hAnsi
            rpr = run._element.rPr
            if rpr is not None and rpr.rFonts is not None:
                rpr.rFonts.set(qn("w:eastAsia"), name)  # CJK
                rpr.rFonts.set(qn("w:cs"), name)  # complex script
    return f"font diterapkan ke {len(runs)} run"


def _op_set_table_width(kind, proxy, p):
    if kind != "table":
        raise ValueError("set_table_width hanya untuk table")
    width_mm = float(p["width_mm"])
    tbl = proxy._tbl
    tblPr = tbl.tblPr  # required child, always present
    for el in tblPr.findall(qn("w:tblLayout")):
        tblPr.remove(el)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)
    for el in tblPr.findall(qn("w:tblW")):
        tblPr.remove(el)
    target_tw = _twips(width_mm)
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(target_tw))
    tblPr.append(tblW)
    cols = tbl.tblGrid.findall(qn("w:gridCol"))
    cur = [int(gc.get(qn("w:w")) or 0) for gc in cols]
    cur_total = sum(cur)
    if cur_total <= 0:
        n = len(cols) or 1
        new = [target_tw // n] * n
    else:
        scale = target_tw / cur_total
        new = [max(1, int(round(w * scale))) for w in cur]
    for gc, w in zip(cols, new):
        gc.set(qn("w:w"), str(w))
    proxy.autofit = False
    proxy.allow_autofit = False
    for row in proxy.rows:
        for idx, cell in enumerate(row.cells):
            if idx < len(new):
                cell.width = Twips(new[idx])
    return f"lebar tabel diset {width_mm}mm (fixed layout)"


_OPS = {
    "set_spacing": _op_set_spacing,
    "set_keep_with_next": _op_keep_with_next,
    "set_page_break_before": _op_page_break_before,
    "set_paragraph_style": _op_set_style,
    "set_font": _op_set_font,
    "set_table_width": _op_set_table_width,
}

SUPPORTED_OPS = sorted(_OPS.keys())


def _default_output(input_path: str, dhash: str) -> str:
    d = os.path.join(tempfile.gettempdir(), "vdoc-revisions", dhash)
    os.makedirs(d, exist_ok=True)
    stem = os.path.splitext(os.path.basename(input_path))[0]
    return os.path.join(d, f"{stem}.patched.docx")


def _resolution_index(doc) -> dict:
    """Map both el-N ids and stable anchors -> (kind, proxy)."""
    index = {}
    for eid, kind, proxy in iter_block_items(doc):
        index[eid] = (kind, proxy)
        if kind == "paragraph":
            a = _para_id(proxy._p)
            if a:
                index[a] = (kind, proxy)
        else:
            a = _table_anchor(proxy)
            if a:
                index[a] = (kind, proxy)
    return index


def apply_ops(
    docx_path: str,
    ops: list[dict],
    expected_version_hash: str | None = None,
    output: str | None = None,
) -> dict:
    """Apply a list of ops to a copy of `docx_path`, validate, and save.

    Each op: {"op": <name>, "target": "el-N" | anchor, ...params}.
    Returns {ok, output, version_hash, results[], validation}.
    """
    docx_path = validate_docx(docx_path)
    in_hash = doc_hash(docx_path)
    if expected_version_hash and expected_version_hash != in_hash:
        return {
            "ok": False,
            "error": {
                "code": "stale_version",
                "message": f"expected_version_hash {expected_version_hash} != current {in_hash}",
                "detail": "panggil doc_get_structure lagi untuk id/anchor terbaru.",
            },
            "version_hash": in_hash,
        }

    if not isinstance(ops, list):
        return {
            "ok": False,
            "error": {
                "code": "bad_argument",
                "message": "ops harus berupa list of {op, target, ...}",
            },
        }
    if not ops:
        return {
            "ok": False,
            "error": {"code": "no_ops", "message": "tidak ada ops untuk diterapkan"},
        }
    if output is not None and os.path.abspath(output) == docx_path:
        return {
            "ok": False,
            "error": {
                "code": "bad_argument",
                "message": "output tak boleh menimpa dokumen asli (input)",
            },
        }

    doc = Document(docx_path)
    _ensure_para_ids(doc)  # so the output carries anchors and anchors resolve
    index = _resolution_index(doc)

    results = []
    applied = 0
    for i, op in enumerate(ops):
        entry = {"i": i}
        try:
            if not isinstance(op, dict):
                raise ValueError("op harus berupa objek {op, target, ...}")
            name = op.get("op")
            target = op.get("target")
            entry["op"] = name
            entry["target"] = target
            if name not in _OPS:
                raise ValueError(f"op tak dikenal (dukung: {', '.join(SUPPORTED_OPS)})")
            if target not in index:
                raise ValueError(f"target {target!r} tidak ada di dokumen ini")
            kind, proxy = index[target]
            entry["detail"] = _OPS[name](kind, proxy, op)
            entry["status"] = "applied"
            applied += 1
        except Exception as e:
            entry["status"] = "error"
            entry["detail"] = f"{type(e).__name__}: {e}"
        results.append(entry)

    if applied == 0:
        # nothing changed -> don't write a misleading revision; say why
        return {
            "ok": False,
            "error": {
                "code": "no_ops_applied",
                "message": f"tidak ada ops yang berhasil dari {len(ops)} yang diberikan",
                "detail": [
                    f"{r.get('op')}/{r.get('target')}: {r['detail']}"
                    for r in results
                    if r["status"] == "error"
                ][:8],
            },
            "input": docx_path,
            "output": None,
            "applied": 0,
            "results": results,
        }

    if output is None:
        output = _default_output(docx_path, in_hash)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    doc.save(output)

    validation = {"ok": True}
    try:
        chk = Document(output)
        validation.update(
            {"n_paragraphs": len(chk.paragraphs), "n_tables": len(chk.tables)}
        )
    except Exception as e:
        validation = {"ok": False, "error": f"{type(e).__name__}: {e}"}

    return {
        "ok": validation["ok"] and applied > 0,
        "input": docx_path,
        "output": output,
        "version_hash": doc_hash(output) if os.path.exists(output) else None,
        "applied": applied,
        "results": results,
        "validation": validation,
    }
