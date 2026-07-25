"""DOCX -> PDF via headless LibreOffice.

Two backends, same output PDF (same engine, so geometry is identical):

  * FAST — a persistent LibreOffice started once and driven in-process over UNO.
    A cold `soffice --convert-to` spends ~0.7s *per call* on process startup; the
    listener pays that once, then each conversion is ~0.05s (~90% faster). This is
    what makes the autofix loop (many re-renders) cheap. Needs the `python3-uno`
    bindings; they live in the system dist-packages, so we add that to sys.path if
    the venv can't see them.
  * COLD (fallback) — the original one-shot `soffice --convert-to`, isolated by a
    private UserInstallation profile. Used whenever UNO is unavailable or fails, so
    the server always works (set VISUALDOC_NO_UNO=1 to force it).

Rendered PDFs are cached by content hash, so an unchanged document never re-renders.

IMPORTANT (see docs/02-preview-model.md): LibreOffice is one renderer among many.
Renderer-invariant findings (overflow, DPI) generalise; renderer-dependent ones
(page breaks, orphans) are only valid for this engine.
"""

import atexit
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from visualdoc.core.errors import VisualDocError

ENGINE = "libreoffice"

# python3-uno installs into the system dist-packages, not the venv; make it
# importable from either. Appended (not prepended) so venv packages always win.
_DIST_PACKAGES = "/usr/lib/python3/dist-packages"


def find_soffice() -> str:
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    raise VisualDocError(
        "render_unavailable",
        "LibreOffice tidak ditemukan di PATH.",
        detail="Pasang: sudo apt-get install -y libreoffice-writer",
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


# ----- FAST backend: one persistent LibreOffice driven over UNO ---------------


class _UnoRenderer:
    """Lazily starts a headless LibreOffice listener and converts in-process.

    `convert()` never raises: it returns True on success and False on ANY problem
    (uno missing, listener won't start, conversion failed) so the caller can fall
    back to the cold CLI. Failures tear the connection down so the next call can
    restart cleanly; a missing `uno` module is remembered so we don't retry it.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._uno = None
        self._desktop = None
        self._proc = None
        self._module_missing = os.environ.get("VISUALDOC_NO_UNO") == "1"
        self._pipe = f"vdoc_uno_{os.getpid()}"
        self._profile = os.path.join(
            tempfile.gettempdir(), "vdoc-uno", str(os.getpid()), "profile"
        )

    def _import_uno(self):
        try:
            import uno  # type: ignore
            return uno
        except ModuleNotFoundError:
            if os.path.exists(os.path.join(_DIST_PACKAGES, "uno.py")):
                if _DIST_PACKAGES not in sys.path:
                    sys.path.append(_DIST_PACKAGES)
                try:
                    import uno  # type: ignore
                    return uno
                except Exception:
                    return None
            return None
        except Exception:
            return None

    def _alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._desktop is not None

    def _start(self) -> None:
        uno = self._uno or self._import_uno()
        if uno is None:
            self._module_missing = True
            raise RuntimeError("uno bindings unavailable")
        self._uno = uno
        os.makedirs(self._profile, exist_ok=True)
        accept = f"pipe,name={self._pipe};urp;StarOffice.ComponentContext"
        cmd = [
            find_soffice(),
            f"-env:UserInstallation=file://{self._profile}",
            "--headless", "--invisible", "--nologo",
            "--norestore", "--nodefault", "--nofirststartwizard",
            f"--accept={accept}",
        ]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        lc = uno.getComponentContext()
        resolver = lc.ServiceManager.createInstanceWithContext(
            "com.sun.star.bridge.UnoUrlResolver", lc
        )
        url = f"uno:pipe,name={self._pipe};urp;StarOffice.ComponentContext"
        deadline = time.time() + 30
        ctx = None
        while True:
            try:
                ctx = resolver.resolve(url)
                break
            except Exception:
                if self._proc.poll() is not None:
                    raise RuntimeError("LibreOffice listener exited during startup")
                if time.time() > deadline:
                    raise RuntimeError("timeout menghubungkan ke LibreOffice UNO")
                time.sleep(0.25)
        self._desktop = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.frame.Desktop", ctx
        )

    def convert(self, docx_abspath: str, pdf_path: str) -> bool:
        if self._module_missing:
            return False
        with self._lock:
            try:
                if not self._alive():
                    self._teardown()
                    self._start()
                uno = self._uno
                from com.sun.star.beans import PropertyValue  # type: ignore

                def pv(name, value):
                    p = PropertyValue()
                    p.Name, p.Value = name, value
                    return p

                doc = self._desktop.loadComponentFromURL(
                    uno.systemPathToFileUrl(docx_abspath),
                    "_blank", 0,
                    (pv("Hidden", True), pv("ReadOnly", True)),
                )
                if doc is None:
                    raise RuntimeError("loadComponentFromURL mengembalikan None")
                try:
                    doc.storeToURL(
                        uno.systemPathToFileUrl(pdf_path),
                        (pv("FilterName", "writer_pdf_Export"),),
                    )
                finally:
                    doc.close(False)
                return os.path.exists(pdf_path)
            except Exception:
                # transient: drop the connection so the next call restarts fresh,
                # and let the caller fall back to the cold CLI for this render.
                self._teardown()
                return False

    def _teardown(self) -> None:
        proc, self._proc, self._desktop = self._proc, None, None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:
                proc.kill()

    def shutdown(self) -> None:
        with self._lock:
            self._teardown()
            shutil.rmtree(self._profile, ignore_errors=True)


_UNO = _UnoRenderer()
atexit.register(_UNO.shutdown)


def uno_active() -> bool:
    """Best-effort hint for doc_selftest: is the fast UNO backend usable?"""
    if _UNO._module_missing:
        return False
    return _UNO._import_uno() is not None


# ----- COLD backend: one-shot soffice --convert-to (fallback) -----------------


def _render_pdf_cli(docx_path: str, out_dir: str, pdf: str, timeout: int) -> None:
    soffice = find_soffice()
    with tempfile.TemporaryDirectory(prefix="vdoc-lo-") as profile:
        cmd = [
            soffice,
            f"-env:UserInstallation=file://{profile}",
            "--headless", "--norestore", "--nologo", "--nofirststartwizard",
            "--convert-to", "pdf:writer_pdf_Export",
            "--outdir", out_dir, docx_path,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise VisualDocError(
                "render_failed",
                f"LibreOffice timeout setelah {timeout}s saat merender {os.path.basename(docx_path)}.",
            )
    if not os.path.exists(pdf):
        raise VisualDocError(
            "render_failed",
            f"LibreOffice tidak menghasilkan PDF untuk {os.path.basename(docx_path)}.",
            detail=(proc.stderr or proc.stdout or "").strip()[:500] or None,
        )


def render_pdf(docx_path: str, timeout: int = 120) -> tuple[str, str]:
    """Return (pdf_path, doc_hash). Per-hash cache skips re-renders; the persistent
    UNO backend is tried first, with a transparent fallback to the cold CLI."""
    docx_path = os.path.abspath(docx_path)
    if not os.path.exists(docx_path):
        raise FileNotFoundError(docx_path)

    dhash = doc_hash(docx_path)
    out_dir = _cache_dir(dhash)
    pdf = os.path.join(out_dir, pathlib.Path(docx_path).stem + ".pdf")
    if os.path.exists(pdf) and os.path.getmtime(pdf) >= os.path.getmtime(docx_path):
        return pdf, dhash  # cache hit

    if _UNO.convert(docx_path, pdf):  # fast path
        return pdf, dhash
    _render_pdf_cli(docx_path, out_dir, pdf, timeout)  # fallback / no-uno path
    return pdf, dhash
