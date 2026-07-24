# 01 — Kompatibilitas: Claude Code ⇄ OpenCode

> Kesimpulan yang membentuk arsitektur: **MCP jadi tulang punggung bersama, tapi
> jangan jadikan gambar-ke-model sebagai penyangga.**

## Tulang punggung: satu MCP server

Claude Code dan OpenCode sama-sama klien MCP. Tulis server **sekali**, dipakai
keduanya. Syaratnya: **100% logika di server**; klien hanya pemanggil tool.

## Temuan riset (yang mengoreksi desain awal)

Desain awal menaruh "agen melihat gambar halaman" sebagai balok penyangga. Itu titik
paling rapuh:

- **Claude Code** punya bug terdokumentasi: MCP `ImageContent` sering diperlakukan
  sebagai **teks base64**, boros **10–20× token** (~15–25k token/gambar vs ~1.6k bila
  gambar native). [claude-code#31208], [#27869 (akumulasi screenshot)].
- **OpenCode**: dukungan gambar→model **tergantung model**. Seluruh ekosistem
  `opencode-vision` ada justru karena model text-only tak bisa melihat; filosofinya
  eksplisit — *"model tidak pernah melihat pixel; server memproses visual, kembalikan
  teks."* [devadathanmb/opencode-easy-vision].
- Spesifikasi MCP memang mendukung `{type:"image", data, mimeType, annotations}`
  [MCP spec/tools], tapi "MCP punya masalah gambar" adalah keluhan lintas-klien nyata
  [patent.dev].

## Keputusan arsitektur (load-bearing)

1. **Analisis di server, kembalikan teks/JSON terstruktur.** Rule engine berjalan atas
   *angka* geometri (PyMuPDF) — tanpa vision. → jalan identik di kedua klien, bahkan
   dengan model text-only; murah; deterministik. ✅ *sudah (core/rules.py)*
2. **Loop auto-fix = SATU tool MCP** (`doc_autofix`), **bukan** Claude Code hooks.
   Hooks hanya milik Claude Code; OpenCode punya plugin. Loop di dalam tool → portabel.
   *(Fase 1)*
3. **Gambar = kanal opsional** yang dipanggil agen sengaja (`doc_get_page_image`),
   bukan disuntik tiap iterasi. Saat dipakai: `annotations.audience`, DPI 120–150,
   render selektif. *(Fase 1)*

## Registrasi

- **Claude Code**: `.mcp.json` di root (sudah ada) → `/mcp` → approve. Atau
  `claude mcp add visualdoc -- /home/alvin/Project/namanya-nanti/.venv/bin/visualdoc-mcp`.
- **OpenCode**: salin `configs/opencode.json` (kunci `mcp.visualdoc`).

## Referensi
- claude-code#31208 — MCP ImageContent jadi base64 text (boros token):
  https://github.com/anthropics/claude-code/issues/31208
- claude-code#27869 — akumulasi screenshot menguras konteks:
  https://github.com/anthropics/claude-code/issues/27869
- opencode-easy-vision — vision server-side untuk model text-only:
  https://github.com/devadathanmb/opencode-easy-vision
- MCP spec — Tools (ImageContent):
  https://modelcontextprotocol.io/specification/2025-06-18/server/tools
- "MCP Has an Image Problem": https://patent.dev/model-context-protocol-has-an-image-problem/
