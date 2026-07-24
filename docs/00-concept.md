# 00 — Konsep: VisualDoc Loop

> "Visual testing framework untuk dokumen — seperti Playwright, tapi untuk DOCX,
> Google Docs, dan Word."

Coding agent hari ini bisa mengubah file dokumen, tetapi belum tahu apakah hasilnya
**secara visual** sudah benar. VisualDoc menutup celah itu dengan siklus terukur:

```
baca struktur → render (PDF+gambar) → periksa → patch minimal
      ↑                                                    ↓
      └──────── diff (before/after) ← render ulang selektif ┘
   berhenti saat acceptance criteria terpenuhi / iterasi maks / butuh approval
```

## Dua representasi dokumen
- **Struktural** — untuk mengedit: paragraf, heading, style, tabel, gambar, section,
  margin, header/footer, id/anchor tiap elemen.
- **Visual** — untuk menilai: PDF → PNG per halaman. Menangkap hal yang tak terlihat
  dari XML: tabel melewati margin, caption terpisah dari gambar, heading yatim, ruang
  kosong berlebih, gambar kekecilan, page-break salah.

## Dua kelas masalah
- **Deterministik** (rule engine, atas angka geometri): margin, font, tabel overflow,
  style wajib, caption bernomor, DPI minimum.
- **Visual/estetik** (model vision, opsional): halaman terlalu padat, proporsi gambar,
  keseimbangan judul-paragraf.

## Patch minimal (urutan)
1. Kurangi spacing tak perlu → 2. Perbaiki page-break → 3. Sesuaikan ukuran tabel/gambar
→ 4. Ubah margin (jika diizinkan) → 5. Ubah font/isi (upaya terakhir).

## Kondisi berhenti = acceptance criteria (bukan "sampai sempurna")
Lihat `rules/*.yaml`: `max_iterations`, `page_count.maximum`, `margins`,
`tables.overflow_allowed: false`, `headings.orphan_allowed: false`, dst.

## Mode operasi
- **Review** — hanya usulkan. · **Safe auto-fix** — hanya font/spacing/style/overflow/
  penomoran. · **Full autonomous** — boleh memindah/menyusun ulang, dengan batas iterasi.

## Posisi teknis
Satu **VisualDoc MCP** server dipakai identik oleh Claude Code & OpenCode. Detail
kompatibilitas → [01-compatibility.md](01-compatibility.md). Model preview per-format
(kenapa DOCX ≠ LaTeX) → [02-preview-model.md](02-preview-model.md).

## Roadmap
- **Fase 0** ✅ Local DOCX visual MCP: buka, render, ukur geometri, cek aturan.
- **Fase 1** ✅ Loop tertutup: `doc_get_structure` (id elemen stabil per-versi) ·
  `doc_apply_patch` (6 op aman + validasi round-trip + stale-guard) · `diff_reports`
  (resolved/new/delta) · `doc_autofix` (loop = satu tool, structure-driven render-verified)
  · `doc_get_page_image` (kanal visual opsional).
  *Ditunda:* anchor/marker stabil lintas-mutasi (kini index-based); auto-fix di luar
  table overflow.
- **Fase 2** Rule pack: skripsi/tesis, jurnal, IEEE, laporan, proposal, CV.
- **Fase 3** Google Docs (Docs API `batchUpdate` + Drive export + sidebar add-on).
- **Fase 4** Microsoft Word (task-pane add-in + companion renderer Word asli).
