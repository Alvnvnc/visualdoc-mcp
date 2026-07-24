"""Format-agnostic analysis core.

Everything here operates on a rendered PDF + a rule config. It knows nothing
about DOCX, LaTeX, or which engine produced the PDF — that is the adapters' job.
This is the shared half that every format plugs into.
"""
