"""Fail loudly on a bad DOCX instead of rendering garbage.

The dangerous case this closes: hand the tool a .doc (old OLE format), a .txt
renamed to .docx, or a corrupt file — LibreOffice may still emit *some* PDF, and
the report comes back "0 issues" (a false green). A DOCX is an OOXML ZIP; we
verify that shape before anything else and raise a structured error otherwise.
"""

import os
import zipfile

from docx import Document

from visualdoc.core.errors import VisualDocError


def validate_docx(path: str) -> str:
    """Return the absolute path if `path` is a valid, openable DOCX, else raise
    VisualDocError with a specific code."""
    apath = os.path.abspath(path)
    if not os.path.exists(apath):
        raise VisualDocError("not_found", f"File tidak ditemukan: {apath}")
    if os.path.isdir(apath):
        raise VisualDocError("invalid_docx", f"Path adalah direktori, bukan file: {apath}")
    if not zipfile.is_zipfile(apath):
        raise VisualDocError(
            "invalid_docx",
            f"Bukan DOCX yang valid (bukan arsip OOXML/ZIP): {apath}",
            detail="File .doc (format lama), .txt, atau berkas rusak tidak didukung.",
        )
    try:
        with zipfile.ZipFile(apath) as z:
            names = set(z.namelist())
    except zipfile.BadZipFile:
        raise VisualDocError("invalid_docx", f"Arsip ZIP rusak: {apath}")
    if "word/document.xml" not in names:
        raise VisualDocError(
            "invalid_docx",
            f"ZIP tidak berisi 'word/document.xml' — bukan Word document: {apath}",
        )
    try:
        Document(apath)  # final structural parse
    except VisualDocError:
        raise
    except Exception as e:  # pragma: no cover - defensive
        raise VisualDocError(
            "invalid_docx",
            f"python-docx gagal membuka dokumen: {apath}",
            detail=f"{type(e).__name__}: {e}",
        )
    return apath
