#!/usr/bin/env python3
"""End-to-end MCP smoke test.

Spawns the server over stdio *exactly* the way Claude Code / OpenCode will
(`python -m visualdoc.server`), then calls the tools through a real MCP client
session. If this prints tool output, the spine is proven at the protocol layer —
not just the Python functions.

Run: python scripts/mcp_smoke.py   (inside the project venv)
"""

import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "workspace", "original", "sample.docx")


def _text(result) -> str:
    for block in result.content:
        if getattr(block, "type", None) == "text":
            return block.text
    return ""


async def main() -> int:
    # Launch the server as a module using the same interpreter that runs this
    # script (the project venv, where `visualdoc` is installed).
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "visualdoc.server"]
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("TOOLS:", [t.name for t in tools.tools])

            print("\n--- doc_selftest ---")
            st = await session.call_tool("doc_selftest", {})
            print(_text(st))

            if not os.path.exists(SAMPLE):
                print(f"\n(sample not found at {SAMPLE}; run make_sample.py first)")
                return 0

            print("\n--- doc_render_report(sample.docx) ---")
            rep = await session.call_tool(
                "doc_render_report", {"document": SAMPLE}
            )
            data = json.loads(_text(rep))
            print("format  :", data.get("format"), "| engine:", data.get("engine"))
            print("headline:", data["summary"]["headline"])
            for pg in data["pages"]:
                for w in pg["warnings"]:
                    print(
                        f"  p{pg['page']} [{w['severity']:8}] "
                        f"{w['rule']:16} ({w['engine_sensitivity']:9}) "
                        f"{w['target']:10} {w['detail']}"
                    )

            print("\n--- doc_get_structure (assign_anchors) ---")
            stt = await session.call_tool(
                "doc_get_structure", {"document": SAMPLE, "assign_anchors": True}
            )
            structure = json.loads(_text(stt))
            print(
                "version:", structure["version_hash"],
                "| text_column_mm:", structure["text_column_mm"],
                f"| anchored {structure['n_anchored']}/{structure['n_elements']}",
            )
            print("normalized_output:", structure.get("normalized_output"))
            for e in structure["elements"]:
                if e["type"] == "table":
                    print(
                        f"  {e['id']} (anchor {e['anchor']}) table {e['rows']}x{e['cols']} "
                        f"width={e['width_mm']}mm overflows={e['overflows_text_column']}"
                    )

            print("\n--- doc_autofix (mode=full) ---")
            af = await session.call_tool(
                "doc_autofix", {"document": SAMPLE, "mode": "full"}
            )
            fix = json.loads(_text(af))
            print(
                "baseline", fix["baseline"]["counts"],
                "-> final", fix["final"]["counts"],
                f"| iterations={fix['iterations_run']} accepted={fix['accepted']}",
            )
            print("document_final:", fix["document_final"])
            for h in fix["history"]:
                planned = [f"{o['op']}({o['target']})" for o in h["planned_ops"]]
                print(f"  iter{h['iteration']}: {planned} -> resolved {h['delta']['resolved']}")
            print("unresolved:", fix["unresolved"])

            print("\n--- doc_get_page_image (page 1, dpi 96) ---")
            img = await session.call_tool(
                "doc_get_page_image", {"document": SAMPLE, "page": 1, "dpi": 96}
            )
            for block in img.content:
                if getattr(block, "type", None) == "image":
                    print(f"  image: {block.mimeType}, {len(block.data)} base64 chars")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
