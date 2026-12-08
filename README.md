# Firefly AI Assistant v1.0 (MVP)

Aplikasi desktop Windows dan web lokal dengan avatar anime 2D animasi, Ollama, memori SQLite, pencarian internet, pembaca PDF/DOCX/TXT, kontrol aplikasi Windows terbatas, dan suara browser.

## Instalasi Windows

1. Instal Python 3.11 dari https://www.python.org/downloads/ (centang Add to PATH).
2. Instal Ollama dari https://ollama.com/download.
3. Buka CMD dan jalankan `ollama pull qwen3:4b`. Tunggu selesai.
4. Ekstrak proyek ini. Klik dua kali `run_web.bat` (web) atau `run_desktop.bat` (jendela desktop). Instalasi dependensi pertama kali membutuhkan internet.
5. Untuk web, buka `http://127.0.0.1:8000`. Pastikan Ollama berjalan.
6. Untuk menjalankan manual: `py -3.11 -m venv .venv`, `.venv\Scripts\activate`, `pip install -r requirements.txt`, `python run.py`.

## Fitur dan batasan

- Chat memakai model `qwen3:4b` lokal melalui Ollama. Untuk mengubah model, set environment `OLLAMA_MODEL` dan unduh model tersebut.
- Memori jangka panjang adalah catatan eksplisit yang disimpan di SQLite, bukan pembelajaran ulang model. Riwayat 16 pesan terakhir digunakan sebagai konteks.
- Avatar dibuat dengan CSS dan animasi ekspresi, belum Live2D skeletal rigging.
- Mikrofon memakai Web Speech API browser dan suara respons memakai speechSynthesis. Keduanya bergantung dukungan browser/sistem; pengenalan suara dapat menggunakan layanan internet. Ini **belum voice offline dua arah penuh**. Untuk offline penuh, integrasikan faster-whisper (STT) dan Piper (TTS) pada tahap selanjutnya.
- PDF hasil scan belum bisa dibaca tanpa OCR. Teks dokumen maksimal 12.000 karakter, upload maksimal 8 MB.
- Pencarian web membutuhkan internet. Hasil pencarian ditampilkan terpisah dan tidak otomatis dikirim ke model.
- Kontrol PC hanya Notepad, Calculator, dan Explorer dengan konfirmasi eksplisit. Tidak ada perintah shell bebas.
- Backend hanya mendengarkan pada `127.0.0.1`. Jangan membuka ke jaringan tanpa autentikasi dan keamanan tambahan.
- Data chat, memori, dan kepribadian disimpan di `data/firefly.sqlite3`. Jangan unggah file database pribadi.
- Desktop memerlukan WebView2 Runtime pada sebagian Windows.

## Struktur

```
Firefly_AI_Assistant/
├── app/
│   ├── __init__.py
│   ├── main.py
│   └── static/
│       ├── index.html
│       ├── style.css
│       └── app.js
├── data/
├── requirements.txt
├── run.py
├── desktop.py
├── run_web.bat
├── run_desktop.bat
└── README.md
```

## Upgrade berikutnya

Integrasi Whisper/Piper offline, Live2D rigging dan lip sync, RAG dokumen panjang, pemanggilan tool terstruktur, autentikasi dan installer .exe.
