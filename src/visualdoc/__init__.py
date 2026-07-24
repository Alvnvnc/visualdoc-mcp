"""VisualDoc — visual-layout QA for documents, exposed over MCP.

Layout:
  core/     format-agnostic analysis (PDF geometry -> rules -> report)
  adapters/ format-specific front-half (source -> structure -> PDF); docx today,
            latex/gdocs/word later. Every adapter feeds the SAME core.
  server.py thin MCP wrapper around an adapter's pipeline.
"""

__version__ = "0.0.1-phase0"
