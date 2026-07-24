"""Version diff over two analysis reports.

Format-agnostic: it compares two `report` dicts (whatever adapter produced them).
Warnings are matched by (page, rule) rather than element id, because element ids
are render-local and change between renders — (page, rule) is the stable, human-
meaningful key for "did this class of problem on this page get resolved?".
"""


def _key_set(report: dict) -> set:
    keys = set()
    for p in report.get("pages", []):
        for w in p.get("warnings", []):
            keys.add((p["page"], w["rule"]))
    return keys


def diff_reports(before: dict, after: dict) -> dict:
    b = _key_set(before)
    a = _key_set(after)

    def fmt(pairs):
        return sorted(f"p{page}:{rule}" for (page, rule) in pairs)

    bc = before["summary"]["counts"]
    ac = after["summary"]["counts"]
    return {
        "page_count": {
            "before": before["page_count"],
            "after": after["page_count"],
            "delta": after["page_count"] - before["page_count"],
        },
        "counts": {
            "before": bc,
            "after": ac,
            "delta": {k: ac.get(k, 0) - bc.get(k, 0) for k in ("critical", "warning", "info")},
        },
        "resolved": fmt(b - a),        # were present, now gone
        "new": fmt(a - b),             # appeared (regressions!)
        "still_present": fmt(a & b),   # unchanged
    }
