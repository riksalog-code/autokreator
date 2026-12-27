# AutoKreator

Pipeline otomatisasi konten media sosial berbasis **Rust (RSS Fetcher)** + **Python (Multi-Agent LLM)** dengan **Dashboard Web Lokal** untuk meninjau draf, mencatat analitik performa, dan mengedit video secara lokal menggunakan FFmpeg.

## Fitur Utama

- **Pengambil Berita RSS Berkecepatan Tinggi (Rust + PyO3):** Mengambil berita terbaru dari berbagai sumber RSS secara paralel.
- **Filter Cerdas & Anti-Duplikat:** Filter kata kunci `include`/`exclude` (`filters.json`), riwayat link terproses (`processed_links.json`), dan deteksi kemiripan judul lintas sumber.
- **Multi-Agent Konten 4 Platform:** Menghasilkan **Research Brief**, **YouTube** (Judul SEO, Outline, Deskripsi, Tags, Prompt Thumbnail 16:9), **TikTok** (Hook, Skrip, CTA, Hashtags), **Instagram** (Carousel, Caption, Prompt Cover 4:5), dan **Facebook** (Postingan + Pertanyaan Diskusi).
- **Failover Multi-Provider Otomatis:** Mendukung Gemini dan penyedia OpenAI-compatible (Qwen, OpenRouter, dll.) lengkap dengan *cooldown*, *Retry-After*, dan rotasi otomatis saat error `429`/`503`.
- **Dashboard Web Lokal (`localhost:2027`):**
  - **Draf Konten:** Tab per platform, tombol salin 1-klik, filter/pencarian, status editorial (`Draft` -> `Published`), dan penautan video langsung ke kartu draf.
  - **Analitik:** Grafik tren output harian, distribusi sumber RSS, pencatatan Views/Likes/Komentar/Shares, dan perhitungan *Engagement Rate* lokal.
  - **Editor Video Lokal (FFmpeg + yt-dlp):** Unggah file lokal atau impor dari link publik, potong durasi (*trim*), ubah rasio (`9:16`, `16:9`, `1:1`), atur kecepatan, *mute*, dan tambahkan teks *overlay* langsung dari *hook* draf AI.
- **Pengaman Kuota Harian:** Membatasi generasi AI, proses video, dan publikasi harian pada paket `free` (default `5/hari`) agar pemakaian token LLM tetap hemat, dengan opsi aktivasi paket `pro` (Unlimited).
- **Notifikasi Otomatis:** Laporan eksekusi harian ke Discord Webhook dan/atau Telegram Bot.

## Prasyarat

- **Python 3.10+** (direkomendasikan 3.11+)
- **Rust & Cargo** + `maturin` (untuk mengompilasi modul `rust_fetcher`)
- **FFmpeg & FFprobe** di `PATH` sistem (opsional, khusus fitur Editor Video)
- **yt-dlp** (opsional, khusus fitur impor video dari link)

## Instalasi Cepat

1. **Clone repositori & buat virtual environment:**
   ```bash
   git clone [https://github.com/](https://github.com/)<username>/autokreator.git
   cd autokreator
   python -m venv .venv# autokreator
   .\.venv\Scripts\Activate.ps1
   pip install fastapi uvicorn pydantic python-dotenv python-multipart google-genai openai yt-dlp
   python dashboard.py --open
2. **Instal seluruh dependensi Python:**
   ```bash
   pip install -r requirements.txt
