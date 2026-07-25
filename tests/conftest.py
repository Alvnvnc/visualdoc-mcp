"""Shared fixtures. The sample is built once per session into a temp dir, so
tests never depend on (or mutate) the workspace copy."""

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import make_sample  # noqa: E402  (from scripts/, added to path above)


@pytest.fixture(scope="session")
def sample_docx(tmp_path_factory):
    path = tmp_path_factory.mktemp("vdoc") / "sample.docx"
    return make_sample.build_sample(str(path))
