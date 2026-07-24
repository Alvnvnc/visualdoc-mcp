# 02 — Model Preview: DOCX vs LaTeX

> Kenapa "preview" bekerja berbeda untuk DOCX dan LaTeX, dan bagaimana perbedaan
> itu menentukan arsitektur VisualDoc (`core/` vs `adapters/`).

## 1. Perbedaan inti: *compile* vs *lay-out-saat-dibuka*

| | **LaTeX** | **DOCX** |
|---|---|---|
| Sifat sumber | **Program**. `.tex` di-*compile* | **Data deklaratif**. OOXML = aliran paragraf/tabel + properti |
| Cara menghasilkan tampilan | `pdflatex`/`xelatex` menjalankan algoritma line/page-breaking TeX | Aplikasi yang **membuka** file menghitung tata letak saat itu juga |
| Renderer kanonik | **Ada** — engine TeX *adalah* kebenaran | **Tidak ada** — Word, LibreOffice, Google Docs, WPS masing-masing berbeda |
| Determinisme | Reproducible: sumber sama → PDF (nyaris) identik | Paginasi bergantung renderer, font, driver, kamus hyphenation |
| "Preview" berarti | PDF hasil compile = dokumen final | *Interpretasi* satu renderer atas dokumen |

Intinya: **LaTeX punya satu PDF kebenaran; DOCX tidak.** DOCX yang sama bisa pindah
page-break antara Word dan LibreOffice. Maka kalimat "preview dokumen" tidak lengkap
untuk DOCX tanpa menyebut **engine mana**.

## 2. Konsekuensi A — preview DOCX itu *renderer-scoped*

Preview kita sekarang memakai **LibreOffice**, jadi yang kita lihat adalah
"bagaimana LibreOffice memaginasi dokumen ini" — sebuah **proxy** untuk Word, bukan
Word itu sendiri. Implikasi desain:

- **Engine adalah parameter kelas-satu**, bukan konstanta. Roadmap: `libreoffice`
  (default), `microsoft-word` (fidelity Word asli, Fase 4), `google-docs`,
  `multi-engine` (diff antar-engine: "apakah tampak sama di Word dan LO?").
- Untuk dokumen yang finalnya dibuka di Word, temuan dari LibreOffice harus
  diberi label kepercayaan — itu Konsekuensi B.

## 3. Konsekuensi B — temuan *invariant* vs *dependent*

Tidak semua temuan sama levelnya terhadap pergantian engine. Ini sudah kita
kodekan: setiap warning membawa field **`engine_sensitivity`**.

- **`invariant`** — fakta geometri/struktur yang benar di renderer manapun:
  - tabel/gambar lebih lebar dari kolom teks (overflow)
  - DPI gambar di bawah minimum
  - margin deklaratif vs ukuran halaman
  - → aman diklaim & di-auto-fix lintas-engine.
- **`dependent`** — hanya valid untuk engine yang merender PDF ini:
  - jumlah halaman, page-break jatuh di mana
  - orphan/widow heading
  - float gambar pindah halaman
  - → hanya boleh dipercayai penuh bila dirender dengan **engine target**.

**Aturan auto-fix (Fase 1):** perbaikan berkeyakinan tinggi hanya untuk temuan
`invariant`, ATAU untuk temuan `dependent` saat kita merender dengan engine yang
benar-benar dipakai pembaca akhir. Kalau tidak, temuan `dependent` cuma "petunjuk,
perlu verifikasi di engine target".

## 4. Konsekuensi C — pemetaan elemen ↔ halaman

Ini pembeda terbesar secara teknis.

- **LaTeX: gratis.** **SyncTeX** memberi pemetaan presisi sumber ↔ posisi-PDF, dua
  arah (forward: baris `.tex` → halaman+koordinat; inverse: klik PDF → baris sumber).
- **DOCX: harus direkonstruksi.** OOXML tidak punya konsep halaman dan tidak ada
  padanan SyncTeX. Kita harus **inject marker unik** sebelum render lalu menemukannya
  di text-layer PDF, atau korelasi geometri. **Inilah masalah tersulit khusus DOCX**
  — dan justru yang LaTeX tidak punya.

Artinya jika kelak menambah adapter LaTeX, masalah pemetaan Fase 1 (yang berat untuk
DOCX) hampir hilang; yang berubah hanya *permukaan edit* (lihat Konsekuensi D).

## 5. Konsekuensi D — keamanan edit

- **LaTeX**: edit = edit teks. Git-diffable, mudah di-review, mudah di-rollback.
- **DOCX**: edit = mutasi pohon XML. Butuh **validasi round-trip** (buka ulang dokumen
  setelah tiap patch) karena risiko korupsi. Patch berbasis `element_id`/anchor, bukan
  indeks karakter.

## 6. Bentuk pipeline yang sama (kenapa `core/` + `adapters/`)

Meski *front-half* berbeda (compile vs render; text-edit vs XML-mutation), **keduanya
bertemu di PDF** sebagai substrat pemeriksaan visual. Maka arsitektur difaktorkan:

```mermaid
flowchart LR
    subgraph adapters [adapters/ — format-specific]
        A1[DOCX<br/>LibreOffice render + OOXML meta]
        A2[LaTeX<br/>pdflatex + SyncTeX]:::future
        A3[Google Docs<br/>Docs API + Drive export]:::future
    end
    A1 --> PDF[(PDF + geometri)]
    A2 --> PDF
    A3 --> PDF
    PDF --> CORE
    subgraph core [core/ — format-agnostic]
        CORE[geometry → rules → diff → report]
    end
    CORE --> OUT[Laporan terstruktur / preview]
    classDef future stroke-dasharray: 5 5,opacity:0.6;
```

Persis inilah `src/visualdoc/`:
- `core/` — `geometry.py`, `rules.py`, `report.py` (`analyze_pdf`) tidak tahu apa-apa
  soal DOCX/LaTeX/engine. Ia bekerja atas **PDF apa pun**.
- `adapters/docx/` — `render.py` (LibreOffice), `meta.py` (OOXML), `pipeline.py`
  (perekat). Adapter LaTeX nanti = `adapters/latex/pipeline.py` yang compile lalu
  memanggil `analyze_pdf` **yang sama**.

## 7. Preview punya dua konsumen (jangan dicampur)

1. **Agen** → butuh **data geometri terstruktur** (angka) + opsional PNG halaman
   *on-demand*. Murah, portabel — inilah alasan kompatibilitas di
   [01-compatibility.md](01-compatibility.md): jangan paksakan gambar ke konteks model.
2. **Manusia** → butuh **UI web lokal** (before/after, slider, overlay area berubah,
   klik-masalah-ke-halaman). Baca PNG yang sama.

Satu pipeline render (DOCX→PDF→PNG), **dua representasi**: agen dapat JSON, manusia
dapat viewer. `preview-ui/` (Fase berikut) adalah konsumen kedua.

## 8. Freshness / caching

Keduanya cache berdasarkan **hash sumber**, render ulang saat berubah. Bedanya render
DOCX lebih berat & kurang deterministik, jadi *warm engine* (unoserver, Fase 1) lebih
penting untuk DOCX daripada untuk LaTeX yang compile-nya sudah cepat & incremental
(`latexmk`).

---

## Ringkasan arahan desain (yang sudah / akan dieksekusi)

1. **Engine = parameter**, bukan konstanta; default `libreoffice`, siapkan `word`/`gdocs`. *(Fase 1/4)*
2. **Tag `engine_sensitivity`** di tiap temuan. ✅ *sudah*
3. **Auto-fix keyakinan-tinggi** hanya untuk `invariant`, atau `dependent` + engine target. *(Fase 1)*
4. **Pemetaan elemen↔halaman**: DOCX via inject-marker; LaTeX via SyncTeX. *(Fase 1)*
5. **PDF = substrat bersama**; `core/` tetap format-agnostic. ✅ *sudah (core/ vs adapters/)*
6. **Agen dapat data, manusia dapat UI**, dari render yang sama. *(preview-ui, Fase berikut)*
