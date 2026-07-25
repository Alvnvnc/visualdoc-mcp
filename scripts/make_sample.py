#!/usr/bin/env python3
"""Build a DOCX with deliberate layout defects so the rule engine + autofix have
something real to work on:

  * an over-wide, fixed-layout 8-column table -> table_overflow (critical)
  * a badly upscaled 48px image               -> image_low_dpi (warning)
  * a paragraph with 40pt spacing             -> clamped by autofix mode=full

`build_sample(path)` is importable (pytest uses it); running the script writes the
default workspace copy.

Run: python scripts/make_sample.py   (inside the project venv)
"""

import os

import fitz  # for making a tiny low-res PNG without needing Pillow
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt


def _force_fixed_width(table, total_mm: float) -> None:
    """Pin the table to a fixed layout so LibreOffice can't auto-shrink it to fit
    the page. Set tblW *and* the tblGrid columns consistently (OOXML has several
    width sources that can disagree)."""
    tbl = table._tbl
    tblPr = tbl.tblPr  # required child, always present
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)
    tw = int(round(total_mm / 25.4 * 1440))  # mm -> twips
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(tw))
    tblPr.append(tblW)
    cols = tbl.tblGrid.findall(qn("w:gridCol"))
    if cols:
        per = str(int(round(tw / len(cols))))
        for gc in cols:
            gc.set(qn("w:w"), per)


def make_lowres_png(path: str, side: int = 48) -> None:
    pm = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, side, side), False)
    pm.clear_with(190)  # uniform light-grey fill; valid PNG, no alpha
    pm.save(path)


def build_sample(docx_path: str) -> str:
    """Write the defective sample to `docx_path`; return the absolute path."""
    docx_path = os.path.abspath(docx_path)
    out_dir = os.path.dirname(docx_path)
    os.makedirs(out_dir, exist_ok=True)
    png = os.path.join(out_dir, "_lowres.png")
    make_lowres_png(png)

    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.PORTRAIT
    sec.page_width = Mm(210)  # A4
    sec.page_height = Mm(297)
    sec.top_margin = Mm(20)
    sec.bottom_margin = Mm(20)
    sec.left_margin = Mm(25)
    sec.right_margin = Mm(20)
    # -> text column is 210 - 25 - 20 = 165 mm wide

    doc.add_heading("VisualDoc — Dokumen Contoh (Fase 0)", level=0)
    doc.add_paragraph(
        "Dokumen ini sengaja mengandung dua cacat tata letak agar rule engine "
        "punya sesuatu yang nyata untuk dideteksi. Lebar kolom teks pada halaman "
        "A4 ini adalah 165 mm."
    )

    over = doc.add_paragraph(
        "Paragraf ini sengaja diberi spacing berlebihan (before/after 40pt) agar "
        "doc_autofix mode=full punya sesuatu untuk di-clamp ke 24pt."
    )
    over.paragraph_format.space_before = Pt(40)
    over.paragraph_format.space_after = Pt(40)

    doc.add_heading("1. Tabel yang terlalu lebar", level=1)
    doc.add_paragraph(
        "Tabel di bawah memiliki 8 kolom @ 28 mm = 224 mm — jauh melewati kolom "
        "teks 165 mm, sehingga harus memicu `table_overflow` (critical)."
    )
    cols = 8
    table = doc.add_table(rows=3, cols=cols)
    table.style = "Table Grid"  # borders so PyMuPDF find_tables() detects it
    table.autofit = False
    table.allow_autofit = False
    for r in range(3):
        for c in range(cols):
            cell = table.cell(r, c)
            cell.width = Mm(28)
            cell.text = f"R{r}C{c}" if r else f"Kolom {c + 1}"
    _force_fixed_width(table, cols * 28)  # 224 mm, well past the 165 mm column

    doc.add_heading("2. Gambar resolusi rendah", level=1)
    doc.add_paragraph(
        "Gambar berikut aslinya 48x48 px tetapi ditampilkan selebar 60 mm, "
        "sehingga efektif ~20 dpi dan harus memicu `image_low_dpi` (warning)."
    )
    doc.add_picture(png, width=Mm(60))

    doc.add_paragraph(
        "Paragraf penutup. Jika loop bekerja, laporan akan menandai halaman ini "
        "dengan minimal satu critical dan satu warning."
    )

    doc.save(docx_path)
    if os.path.exists(png):
        os.remove(png)  # embedded in the docx now; keep the workspace tidy
    return docx_path


def main() -> None:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = os.path.join(root, "workspace", "original", "sample.docx")
    print(f"wrote {build_sample(out)}")


if __name__ == "__main__":
    main()
