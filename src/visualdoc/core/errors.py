"""Structured, agent-legible errors.

A tool that fails should hand the agent a machine-readable reason — not an opaque
crash and not a misleading "green" report. Adapter/core code raises
`VisualDocError`; the server layer catches it and returns `{ok: false, error}`.
"""


class VisualDocError(Exception):
    """A failure with a stable `code` the agent can branch on.

    Codes:
      not_found          - path does not exist
      invalid_docx       - not a valid/openable DOCX (.doc, .txt, corrupt, ...)
      invalid_rules      - rules file missing / bad YAML / bad structure
      pages_out_of_range - requested page(s) beyond the document
      stale_version      - expected_version_hash no longer matches
      bad_argument       - malformed tool argument (e.g. ops not a list)
      render_unavailable - LibreOffice not installed / not on PATH
      render_failed      - LibreOffice ran but produced no PDF / timed out
      internal           - anything else (unexpected)
    """

    def __init__(self, code: str, message: str, detail=None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        self.extra = extra

    def as_error(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.detail is not None:
            err["detail"] = self.detail
        err.update(self.extra)
        return err

    def as_response(self) -> dict:
        return {"ok": False, "error": self.as_error()}
