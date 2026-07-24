"""Format adapters.

Each adapter owns the format-specific front-half: turning a source document
(DOCX today; LaTeX, Google Docs, Word later) into (a) a rendered PDF for the
core geometry pass and (b) declared structural metadata. All of them feed the
same `visualdoc.core`.
"""
