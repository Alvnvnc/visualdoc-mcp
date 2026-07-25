"""Deterministic auto-fix loop for DOCX — the closed loop as ONE tool.

Strategy: **structure-driven, render-verified.** Each pass reads the document
structure, plans renderer-INVARIANT fixes, applies them, re-renders, and diffs.
It repeats until nothing is left to fix or max_iter.

Modes (respecting the invariant vs dependent split, docs/02-preview-model.md):
  * review — plan only, apply nothing (dry run).
  * safe   — invariant, high-confidence fixes: a table wider than the text
             column -> fit it.
  * full   — safe + preventive hygiene: pin every heading to the next block
             (keep_with_next, prevents orphans) and clamp over-large paragraph
             spacing to the rule-pack caps.

Regression guard: if an iteration introduces any NEW warning (delta.new), that
revision is discarded, the loop stops, and the previous good version is kept —
a fix must never silently make the document worse.

Why one tool (not a Claude Code hook): so it ports identically to OpenCode
(docs/01-compatibility.md). The agent can still drive a finer loop by hand via
doc_get_structure + doc_apply_patch.
"""

import os
import tempfile

from visualdoc.core import rules as core_rules
from visualdoc.core.diff import diff_reports

from .patch import apply_ops, get_structure
from .pipeline import build_report
from .render import ENGINE, doc_hash

MODES = ("review", "safe", "full")


def _revision_path(orig: str, it: int) -> str:
    d = os.path.join(tempfile.gettempdir(), "vdoc-revisions", doc_hash(orig))
    os.makedirs(d, exist_ok=True)
    stem = os.path.splitext(os.path.basename(orig))[0]
    return os.path.join(d, f"{stem}.iter{it}.docx")


def _critical(report: dict) -> int:
    return report["summary"]["counts"].get("critical", 0)


def _plan(docx_path: str, cfg: dict, mode: str):
    """Return (ops, version_hash). Ops carry a private '_why' for the history."""
    st = get_structure(docx_path)
    tc = st["text_column_mm"]
    hcfg = cfg.get("headings", {})
    scfg = cfg.get("paragraph_spacing", {})
    enforce_kwn = mode == "full" and hcfg.get("enforce_keep_with_next", False)
    clamp = mode == "full"
    max_before = scfg.get("max_before_pt")
    max_after = scfg.get("max_after_pt")

    ops = []
    for e in st["elements"]:
        if e["type"] == "table":
            if e.get("overflows_text_column") and tc is not None:
                ops.append(
                    {
                        "op": "set_table_width",
                        "target": e["id"],
                        "width_mm": tc,
                        "_why": f"tabel {e['width_mm']}mm > kolom teks {tc}mm",
                    }
                )
            continue
        # paragraph
        if enforce_kwn and e.get("is_heading") and e.get("keep_with_next") is not True:
            ops.append(
                {
                    "op": "set_keep_with_next",
                    "target": e["id"],
                    "enabled": True,
                    "_why": f"heading tanpa keep_with_next: “{e['text'][:30]}”",
                }
            )
        if clamp:
            sp = e.get("spacing") or {}
            changes = {}
            if (
                max_before is not None
                and sp.get("before_pt") is not None
                and sp["before_pt"] > max_before
            ):
                changes["before_pt"] = max_before
            if (
                max_after is not None
                and sp.get("after_pt") is not None
                and sp["after_pt"] > max_after
            ):
                changes["after_pt"] = max_after
            if changes:
                ops.append(
                    {
                        "op": "set_spacing",
                        "target": e["id"],
                        **changes,
                        "_why": (
                            f"spacing {sp.get('before_pt')}/{sp.get('after_pt')}pt "
                            f"> maks {max_before}/{max_after}pt"
                        ),
                    }
                )
    return ops, st["version_hash"]


def autofix(
    docx_path: str,
    rules_path: str | None = None,
    max_iter: int = 8,
    mode: str = "safe",
) -> dict:
    docx_path = os.path.abspath(docx_path)
    cfg = core_rules.load_cfg(rules_path)
    notes = []
    if mode not in MODES:
        notes.append(f"mode {mode!r} tak dikenal; pakai 'safe'. Pilihan: {MODES}")
        mode = "safe"

    baseline = build_report(docx_path, rules_path=rules_path)
    current = docx_path
    report = baseline
    history: list[dict] = []

    for it in range(1, max_iter + 1):
        ops, vhash = _plan(current, cfg, mode)
        if not ops:
            break

        if mode == "review":  # dry-run: plan only, do not mutate
            history.append(
                {"iteration": it, "mode": "review", "planned_ops": ops, "applied": False}
            )
            break

        rev = _revision_path(docx_path, it)
        clean_ops = [{k: v for k, v in o.items() if not k.startswith("_")} for o in ops]
        patch_res = apply_ops(current, clean_ops, expected_version_hash=vhash, output=rev)
        if not patch_res.get("ok") or not patch_res.get("output"):
            notes.append(
                f"Iterasi {it}: patch tak menghasilkan revisi valid "
                f"({patch_res.get('error')}); loop dihentikan, versi sebelumnya dipertahankan."
            )
            history.append(
                {
                    "iteration": it,
                    "planned_ops": ops,
                    "applied": patch_res.get("applied", 0),
                    "patch_failed": patch_res.get("error"),
                }
            )
            break
        report_after = build_report(rev, rules_path=rules_path)
        delta = diff_reports(report, report_after)

        entry = {
            "iteration": it,
            "planned_ops": ops,
            "applied": patch_res["applied"],
            "patch_ok": patch_res["ok"],
            "patch_output": rev,
            "validation": patch_res["validation"],
            "delta": delta,
            "headline": report_after["summary"]["headline"],
        }

        if delta["new"]:  # regression guard: a fix made something worse -> revert
            entry["reverted"] = True
            history.append(entry)
            notes.append(
                f"Iterasi {it} memunculkan isu baru {delta['new']} → revisi dibuang, "
                "loop dihentikan, versi sebelumnya dipertahankan."
            )
            break

        history.append(entry)
        current = rev
        report = report_after

    unresolved = sorted(
        {f"p{p['page']}:{w['rule']}" for p in report["pages"] for w in p["warnings"]}
    )
    if unresolved:
        notes.append(
            "Sisa isu tidak di-auto-fix (mis. image_low_dpi butuh aset resolusi "
            "lebih tinggi). Perbaiki manual via doc_apply_patch bila perlu."
        )

    return {
        "tool": "doc_autofix",
        "format": "docx",
        "engine": ENGINE,
        "mode": mode,
        "document_input": docx_path,
        "document_final": current,
        "rules_file": rules_path or "(default)",
        "max_iterations": max_iter,
        "iterations_run": len(history),
        "accepted": _critical(report) == 0,
        "baseline": {
            "counts": baseline["summary"]["counts"],
            "headline": baseline["summary"]["headline"],
        },
        "final": {
            "counts": report["summary"]["counts"],
            "headline": report["summary"]["headline"],
        },
        "unresolved": unresolved,
        "history": history,
        "notes": notes,
    }
