"""DOCX -> PDF via headless LibreOffice.

Phase 0 uses a cold `soffice --convert-to` per document, isolated by a private
UserInstallation profile so it never collides with a desktop LibreOffice or a
second concurrent render. Rendered PDFs are cached by content hash, so calling
the tool twice on an unchanged document is instant.

IMPORTANT (see docs/02-preview-model.md): LibreOffice is one renderer among many.
Its pagination is a *proxy* for Word/Google Docs, not ground truth. Renderer-
invariant findings (overflow, DPI) generalise; renderer-dependent ones (page
breaks, orphans) are only valid for this engine. Phase 1 will make the engine a
first-class, swappable choice.
"""

import hashlib
import os
import pathlib
import shutil
import subprocess
import tempfile

ENGINE = "libreoffice"


def find_soffice() -> str:
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    raise RuntimeError(
        "LibreOffice not found. Install with: sudo apt-get install -y libreoffice-writer"
    )


def doc_hash(docx_path: str) -> str:
    h = hashlib.sha256()
    with open(docx_path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def _cache_dir(dhash: str) -> str:
    d = os.path.join(tempfile.gettempdir(), "vdoc-renders", dhash)
    os.makedirs(d, exist_ok=True)
    return d


def render_pdf(docx_path: str, timeout: int = 120) -> tuple[str, str]:
    """Return (pdf_path, doc_hash). Uses a per-hash cache to skip re-renders."""
    docx_path = os.path.abspath(docx_path)
    if not os.path.exists(docx_path):
        raise FileNotFoundError(docx_path)

    dhash = doc_hash(docx_path)
    out_dir = _cache_dir(dhash)
    pdf = os.path.join(out_dir, pathlib.Path(docx_path).stem + ".pdf")
    if os.path.exists(pdf) and os.path.getmtime(pdf) >= os.path.getmtime(docx_path):
        return pdf, dhash  # cache hit

    soffice = find_soffice()
    with tempfile.TemporaryDirectory(prefix="vdoc-lo-") as profile:
        cmd = [
            soffice,
            f"-env:UserInstallation=file://{profile}",
            "--headless",
            "--norestore",
            "--nologo",
            "--nofirststartwizard",
            "--convert-to",
            "pdf:writer_pdf_Export",
            "--outdir",
            out_dir,
            docx_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    if not os.path.exists(pdf):
        raise RuntimeError(
            "LibreOffice did not produce a PDF.\n"
            f"cmd: {' '.join(cmd)}\n"
            f"stdout: {proc.stdout.strip()}\n"
            f"stderr: {proc.stderr.strip()}"
        )
    return pdf, dhash
