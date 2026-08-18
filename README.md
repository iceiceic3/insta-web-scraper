# 🕷️ Web Scraper Tool

Tool scraping website berbasis web yang mudah digunakan. Support website statis dan dinamis, dengan fitur export CSV/JSON dan riwayat scraping.

## 🚀 Fitur

- **Scrape Website Statis** — Menggunakan `requests` + `BeautifulSoup`
- **Scrape Website Dinamis** — Menggunakan `Playwright` (headless browser)
- **CSS Selector** — Input custom selector untuk ambil elemen tertentu
- **Export CSV/JSON** — Download hasil scraping
- **Riwayat Scraping** — Menyimpan semua history scraping
- **Preview** — Lihat elemen sebelum scrape
- **Auto-Detection** — Otomatis deteksi statis vs dinamis

## 📋 Persyaratan

- Python 3.8+
- pip

## ⚡ Setup

```bash
# 1. Masuk ke folder project
cd web-scraper

# 2. Buat virtual environment
python -m venv venv

# 3. Aktifkan virtual environment
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

# 4. Install dependencies
pip install -r requirements.txt

# 5. Install Playwright browser (untuk website dinamis)
playwright install chromium
```

## 🏃 Jalankan

```bash
python app.py
```

Buka browser ke: **http://localhost:5000**

## 📁 Struktur

```
web-scraper/
├── app.py              # Flask backend + API
├── scraper.py          # Scraping engine
├── requirements.txt    # Python dependencies
├── README.md           # Dokumentasi
├── templates/
│   └── index.html      # Frontend UI
├── static/             # Static files (opsional)
└── data/
    └── scraper.db      # SQLite database (auto-created)
```

## 📡 API Endpoints

| Method | Endpoint | Deskripsi |
|--------|----------|-----------|
| GET | `/` | Halaman utama |
| POST | `/api/scrape` | Jalankan scraping |
| POST | `/api/preview` | Preview elemen halaman |
| GET | `/api/history` | Ambil riwayat |
| GET | `/api/history/:id` | Detail riwayat |
| DELETE | `/api/history/:id` | Hapus riwayat |
| POST | `/api/export` | Export ke CSV/JSON |

## 💡 Contoh Penggunaan

### Scrape dengan CSS Selector

```json
{
  "url": "https://example.com",
  "css_selectors": ["h1", "p", "a[href]"],
  "method": "auto"
}
```

### Scrape Semua Teks

```json
{
  "url": "https://example.com",
  "extract_all_text": true,
  "method": "static"
}
```

## ⚠️ Catatan

- Gunakan tool ini secara bertanggung jawab
- Hormati `robots.txt` website yang di-scrape
- Jangan melakukan scraping terlalu sering agar tidak membebani server
- Beberapa website mungkin memblokir scraping
