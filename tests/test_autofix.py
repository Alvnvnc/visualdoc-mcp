"""Autofix modes (review/safe/full) + the regression guard."""

import copy

import visualdoc.adapters.docx.autofix as af_mod
from visualdoc.adapters.docx.autofix import autofix
from visualdoc.adapters.docx.patch import get_structure


def test_review_is_a_dry_run(sample_docx):
    r = autofix(sample_docx, mode="review")
    assert r["document_final"] == r["document_input"]
    assert r["history"][0]["applied"] is False


def test_safe_fixes_only_the_table(sample_docx):
    r = autofix(sample_docx, mode="safe")
    assert r["baseline"]["counts"]["critical"] == 1
    assert r["final"]["counts"]["critical"] == 0
    assert r["accepted"] is True
    ops = [o["op"] for h in r["history"] for o in h["planned_ops"]]
    assert ops == ["set_table_width"]


def test_full_applies_hygiene_and_persists(sample_docx):
    r = autofix(sample_docx, mode="full")
    assert r["accepted"] is True
    fin = get_structure(r["document_final"])
    heads = [e for e in fin["elements"] if e["type"] == "paragraph" and e["is_heading"]]
    assert heads and all(e["keep_with_next"] for e in heads)
    over = [
        e
        for e in fin["elements"]
        if e["type"] == "paragraph" and (e["spacing"].get("before_pt") or 0) > 24
    ]
    assert over == []


def test_unknown_mode_falls_back_to_safe(sample_docx):
    r = autofix(sample_docx, mode="banana")
    assert r["mode"] == "safe"
    assert any("tak dikenal" in n for n in r["notes"])


def test_regression_guard_reverts(sample_docx, monkeypatch):
    real = af_mod.build_report
    calls = {"n": 0}

    def fake(path, rules_path=None):
        r = real(path, rules_path=rules_path)
        calls["n"] += 1
        if calls["n"] >= 2:  # the post-fix re-render: inject a NEW warning
            r = copy.deepcopy(r)
            r["pages"].append(
                {
                    "page": r["page_count"] + 1,
                    "size_mm": {"w": 210, "h": 297},
                    "content_bbox_mm": None,
                    "effective_margins_mm": None,
                    "counts": {"blocks": 0, "tables": 0, "images": 0},
                    "tables": [],
                    "images": [],
                    "warnings": [
                        {
                            "rule": "margin_overflow",
                            "severity": "warning",
                            "target": "x",
                            "detail": "injected",
                            "engine_sensitivity": "invariant",
                        }
                    ],
                }
            )
            r["page_count"] += 1
            r["summary"]["counts"]["warning"] += 1
        return r

    monkeypatch.setattr(af_mod, "build_report", fake)
    r = autofix(sample_docx, mode="safe")
    reverted = [h for h in r["history"] if h.get("reverted")]
    assert len(reverted) == 1
    assert reverted[0]["delta"]["new"]  # a new warning was detected
    assert r["document_final"] == r["document_input"]  # rolled back to original
