"""Element↔page correlation (approach B: text-sequence alignment).

DOCX has stable element identity (`el-N`/`w14:paraId`) but no page numbers; the
rendered PDF has page numbers + bboxes but no element identity. We bridge them on
the CANONICAL render (never a re-render with injected markers — that would shift
layout and corrupt the very pagination we measure) by aligning two ordered text
sequences:

  * rendered text blocks, in reading order across pages (page + text), and
  * OOXML body elements, in document order (`el-N` + text), from get_structure.

A greedy forward match with a small look-ahead tolerates interleaved blocks the
renderer adds (headers/footers/artifacts) and paragraphs the renderer splits.
Elements we cannot match by text (empty paragraphs, heavily repeated text) get a
page carried from the previous match and are flagged `inferred: true` — honest
about confidence rather than silently wrong.

Everything here is a pure function of plain dicts, so it unit-tests without a
render.
"""


def _norm(s: str | None) -> str:
    return " ".join((s or "").split()).lower()


def assign_pages(
    pages: list[dict],
    elements: list[dict],
    tbl_page: dict | None = None,
    lookahead: int = 6,
) -> dict:
    """Map each element id -> {"page": int, "inferred": bool}.

    `pages`   : geometry pages [{page, blocks:[{text,...}], tables:[{element_id?}]}]
                — these MUST carry raw text blocks (analyze_pdf strips them from the
                lean report, so the caller passes geometry.extract() output here).
    `elements`: get_structure elements [{id, type, text, ...}] in document order.
    `tbl_page`: optional {element_id -> page} from reconciled tables; when omitted it
                is derived from `pages[].tables[].element_id`.
    `page` is the element's START page (where it begins).
    """
    gblocks: list[dict] = []
    for pg in pages:
        for b in pg.get("blocks", []):
            gblocks.append({"page": pg["page"], "t": _norm(b.get("text", ""))})

    # tables bridged to their OOXML element_id by reconcile_tables
    if tbl_page is None:
        tbl_page = {}
        for pg in pages:
            for t in pg.get("tables", []):
                eid = t.get("element_id")
                if eid and eid not in tbl_page:
                    tbl_page[eid] = pg["page"]

    out: dict[str, dict] = {}
    i = 0
    last_page = pages[0]["page"] if pages else 1
    for e in elements:
        eid = e["id"]
        if e.get("type") == "table":
            if eid in tbl_page:
                p = tbl_page[eid]
                out[eid] = {"page": p, "inferred": False}
                last_page = p
            else:
                out[eid] = {"page": last_page, "inferred": True}
            continue

        et = _norm(e.get("text", ""))
        if not et:  # empty paragraph -> no ink to locate; carry the last page
            out[eid] = {"page": last_page, "inferred": True}
            continue

        key = et[:12]
        matched = None
        for k in range(i, min(len(gblocks), i + lookahead)):
            bt = gblocks[k]["t"]
            if bt and (bt.startswith(key) or et.startswith(bt[:12]) or key in bt):
                matched = k
                break
        if matched is None:
            out[eid] = {"page": last_page, "inferred": True}
            continue

        p = gblocks[matched]["page"]
        out[eid] = {"page": p, "inferred": False}
        last_page = p
        i = matched + 1
    return out


def find_orphan_headings(elements: list[dict], page_map: dict, cfg: dict) -> list[dict]:
    """Style- AND position-accurate orphan detection (replaces the old font guess).

    A heading is orphaned when it begins on page P but the next real content
    element begins on a later page — i.e. the heading is stranded at the bottom of
    its page while the body it introduces flows to the next. `is_heading` comes
    from the OOXML style (not a font-size heuristic); the page comes from the
    element↔page map. Still renderer-DEPENDENT (pagination is the engine's).
    """
    hcfg = cfg.get("headings", {})
    if hcfg.get("orphan_allowed", True):
        return []

    findings: list[dict] = []
    n = len(elements)
    for idx, e in enumerate(elements):
        if not e.get("is_heading"):
            continue
        hp = (page_map.get(e["id"]) or {}).get("page")
        if hp is None:
            continue
        # next element that is real content (skip empty paragraphs)
        nxt_page = None
        for j in range(idx + 1, n):
            nel = elements[j]
            if nel.get("type") == "paragraph" and not (nel.get("text") or "").strip():
                continue
            nxt_page = (page_map.get(nel["id"]) or {}).get("page")
            if nxt_page is not None:
                break
        if nxt_page is not None and nxt_page > hp:
            findings.append(
                {
                    "rule": "orphan_heading",
                    "severity": "info",
                    "target": e["id"],
                    "page": hp,
                    "detail": (
                        f"Heading “{(e.get('text') or '')[:40]}” di halaman {hp}, "
                        f"isi setelahnya mulai di halaman {nxt_page} "
                        f"(heading yatim di dasar halaman)."
                    ),
                    "engine_sensitivity": "dependent",
                    "source": "ooxml+layout",
                }
            )
    return findings
