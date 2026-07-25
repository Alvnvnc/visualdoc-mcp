"""#1 — DOCX validation: fail loudly on a bad/non DOCX instead of rendering garbage."""

import os
import zipfile

import pytest

from visualdoc.adapters.docx.validate import validate_docx
from visualdoc.core.errors import VisualDocError


def test_valid_docx_passes(sample_docx):
    assert validate_docx(sample_docx) == os.path.abspath(sample_docx)


def test_missing_file(tmp_path):
    with pytest.raises(VisualDocError) as ei:
        validate_docx(str(tmp_path / "nope.docx"))
    assert ei.value.code == "not_found"


def test_directory_rejected(tmp_path):
    with pytest.raises(VisualDocError) as ei:
        validate_docx(str(tmp_path))
    assert ei.value.code == "invalid_docx"


def test_text_renamed_to_docx(tmp_path):
    f = tmp_path / "fake.docx"
    f.write_text("this is not a docx")
    with pytest.raises(VisualDocError) as ei:
        validate_docx(str(f))
    assert ei.value.code == "invalid_docx"


def test_zip_without_document_xml(tmp_path):
    f = tmp_path / "empty.docx"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(VisualDocError) as ei:
        validate_docx(str(f))
    assert ei.value.code == "invalid_docx"
