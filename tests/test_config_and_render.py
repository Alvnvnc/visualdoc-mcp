"""Legible failures for config + render: invalid_rules, render_unavailable,
render_failed, bad_argument."""

import subprocess
import types
import uuid

import pytest
from docx import Document

from visualdoc import server
from visualdoc.adapters.docx import render as render_mod
from visualdoc.adapters.docx.patch import apply_ops, get_structure
from visualdoc.core.errors import VisualDocError
from visualdoc.core.rules import load_cfg


# ---- invalid_rules -----------------------------------------------------------


def test_rules_missing_path(tmp_path):
    with pytest.raises(VisualDocError) as ei:
        load_cfg(str(tmp_path / "nope.yaml"))
    assert ei.value.code == "invalid_rules"


def test_rules_malformed_yaml(tmp_path):
    f = tmp_path / "bad.yaml"
    f.write_text("margins: [broken: :\n")
    with pytest.raises(VisualDocError) as ei:
        load_cfg(str(f))
    assert ei.value.code == "invalid_rules"


def test_rules_not_a_mapping(tmp_path):
    f = tmp_path / "list.yaml"
    f.write_text("- a\n- b\n")
    with pytest.raises(VisualDocError) as ei:
        load_cfg(str(f))
    assert ei.value.code == "invalid_rules"


def test_rules_bad_margin_type(tmp_path):
    f = tmp_path / "m.yaml"
    f.write_text("margins:\n  top: wide\n")
    with pytest.raises(VisualDocError) as ei:
        load_cfg(str(f))
    assert ei.value.code == "invalid_rules"


def test_rules_partial_is_merged_with_defaults(tmp_path):
    f = tmp_path / "ok.yaml"
    f.write_text("images:\n  min_dpi: 200\n")
    cfg = load_cfg(str(f))
    assert cfg["images"]["min_dpi"] == 200
    assert cfg["margins"]["top"] == 20  # default preserved


def test_server_bad_rules_is_structured(sample_docx):
    r = server.doc_render_report(sample_docx, rules="/no/such/rules.yaml")
    assert r["ok"] is False
    assert r["error"]["code"] == "invalid_rules"


# ---- render_unavailable / render_failed --------------------------------------


def test_render_unavailable(monkeypatch):
    monkeypatch.setattr(render_mod.shutil, "which", lambda name: None)
    with pytest.raises(VisualDocError) as ei:
        render_mod.find_soffice()
    assert ei.value.code == "render_unavailable"


def _unique_doc(tmp_path):
    d = Document()
    d.add_paragraph(uuid.uuid4().hex)  # unique -> never a render-cache hit
    p = tmp_path / "u.docx"
    d.save(str(p))
    return str(p)


def test_render_failed_when_no_pdf(monkeypatch, tmp_path):
    p = _unique_doc(tmp_path)
    monkeypatch.setattr(
        render_mod.subprocess,
        "run",
        lambda *a, **k: types.SimpleNamespace(stdout="", stderr="boom"),
    )
    with pytest.raises(VisualDocError) as ei:
        render_mod.render_pdf(p)
    assert ei.value.code == "render_failed"


def test_render_timeout_is_render_failed(monkeypatch, tmp_path):
    p = _unique_doc(tmp_path)

    def boom(*a, **k):
        raise subprocess.TimeoutExpired(cmd="soffice", timeout=1)

    monkeypatch.setattr(render_mod.subprocess, "run", boom)
    with pytest.raises(VisualDocError) as ei:
        render_mod.render_pdf(p)
    assert ei.value.code == "render_failed"


# ---- bad_argument ------------------------------------------------------------


def test_ops_not_a_list(sample_docx):
    res = apply_ops(sample_docx, {"op": "x"})  # a dict, not a list
    assert res["ok"] is False
    assert res["error"]["code"] == "bad_argument"


def test_op_not_a_dict_is_isolated(sample_docx):
    st = get_structure(sample_docx)
    res = apply_ops(sample_docx, ["not-a-dict"], expected_version_hash=st["version_hash"])
    assert res["results"][0]["status"] == "error"
    assert res["applied"] == 0
