# HoaxScan

HoaxScan adalah aplikasi web untuk memeriksa apakah sebuah berita berbahasa Indonesia berpotensi hoaks.
Pengguna cukup menempel link artikel berita atau video YouTube, lalu sistem memberi label
(**Hoax**, **Fakta**, atau **Tidak Pasti**), skor keyakinan, penjelasan singkat, dan rujukan cek fakta bila ada.

Proyek kelompok 4 mata kuliah Pemrograman Internet 2, Teknologi Rekayasa Internet, Politeknik Negeri Lampung.

## Daftar Isi

- [Fitur](#fitur)
- [Cara Kerja](#cara-kerja)
- [Teknologi](#teknologi)
- [Struktur Folder](#struktur-folder)
- [Kebutuhan Sistem](#kebutuhan-sistem)
- [Menjalankan Secara Lokal](#menjalankan-secara-lokal)
- [Konfigurasi](#konfigurasi)
- [Endpoint API](#endpoint-api)
- [Pengujian](#pengujian)
- [Dataset dan Model](#dataset-dan-model)
- [Batasan](#batasan)

## Fitur

- **Periksa link berita atau YouTube.** Judul, isi, gambar utama, dan video di halaman diambil otomatis.
- **Analisis multimodal.** Teks, gambar, dan video ikut dinilai, dan penjelasan menyebut isi gambar atau video secara spesifik.
- **Hasil yang bisa dijelaskan.** Setiap hasil berisi label, skor keyakinan, penjelasan, dan daftar rujukan cek fakta.
- **Status langsung.** Halaman hasil berubah sendiri dari "Menunggu" ke "Sedang dianalisis" sampai hasil keluar.
- **Riwayat dan tren.** Semua pemeriksaan tersimpan dan bisa dibuka lagi, beserta daftar link yang paling sering diperiksa.
- **Bagikan hasil.** Tombol "Salin ringkasan" untuk dikirim ke grup percakapan.

## Cara Kerja

```
Link dari pengguna
  -> Scraper (newspaper4k): judul, isi, gambar utama, video
  -> IndoBERT: skor hoaks dari teks
  -> Gerbang keputusan
       - halaman punya gambar atau video  -> lanjut ke Gemini
       - teks saja, IndoBERT yakin         -> selesai, pakai hasil IndoBERT
       - teks saja, IndoBERT ragu          -> lanjut ke Gemini
  -> RAG: cari artikel cek fakta yang mirip (Turnbackhoax, 10.379 artikel)
  -> Gemini: menilai teks + gambar + video + rujukan, menjawab dalam JSON
  -> Hasil disimpan ke PostgreSQL dan ditampilkan di frontend
```

Analisis berjalan di latar belakang. `POST /api/submissions` langsung mengembalikan status `pending`,
lalu frontend memantau hasilnya lewat `GET /api/submissions/{id}`.

Bila Gemini tidak tersedia atau gagal, hasil IndoBERT tetap dipakai dan penjelasannya diberi catatan.

## Teknologi

| Bagian | Teknologi |
|---|---|
| Backend | Python 3.13, FastAPI, SQLAlchemy, Alembic, PostgreSQL (JSONB) |
| Scraping | requests, newspaper4k, lxml, yt-dlp |
| Classifier | IndoBERT hasil fine-tune ([AgataGenX/indobert-hoax-v1](https://huggingface.co/AgataGenX/indobert-hoax-v1)), transformers, PyTorch CPU |
| RAG | sentence-transformers (`paraphrase-multilingual-MiniLM-L12-v2`), NumPy |
| LLM | Google Gemini lewat `google-genai` (teks, gambar, video) |
| Frontend | HTML, CSS, JavaScript ES Modules tanpa library |
| Pengujian | pytest, GitHub Actions |

## Struktur Folder

```
ProjectKelompok4PI/
├── Dataset/                  # dataset mentah dan hasil preprocessing
├── Notebook/                 # notebook preprocessing dan training IndoBERT
├── Quiz/                     # kuis anggota kelompok
├── Laporan_Perancangan_PI.pdf
└── Web/
    ├── hoaxscan-backend/
    │   ├── app/
    │   │   ├── main.py             # aplikasi FastAPI
    │   │   ├── config.py           # pengaturan dari .env
    │   │   ├── models.py           # tabel submissions dan analysis_results
    │   │   ├── routers/            # endpoint /api/health dan /api/submissions
    │   │   ├── services/
    │   │   │   ├── scraper.py          # ambil artikel, cegah akses alamat internal
    │   │   │   ├── media.py            # cari gambar utama dan video di halaman
    │   │   │   ├── hoax_classifier.py  # pembungkus model IndoBERT
    │   │   │   ├── analyzer.py         # gerbang keputusan dan alur analisis
    │   │   │   ├── rag.py              # pencarian rujukan cek fakta
    │   │   │   ├── gemini_verifier.py  # panggilan Gemini dan validasi jawaban
    │   │   │   ├── gemini_video.py     # persiapan video untuk Gemini
    │   │   │   └── jobs.py             # analisis di latar belakang
    │   │   └── data/rag/           # korpus dan embedding RAG
    │   ├── alembic/            # migrasi database
    │   ├── scripts/            # skrip uji manual dan build indeks RAG
    │   └── tests/              # pengujian pytest
    └── hoaxscan-frontend/
        ├── index.html
        ├── css/
        └── js/                 # config.js, api.js, dan halaman-halaman
```

## Kebutuhan Sistem

- Python 3.13
- PostgreSQL
- FFmpeg (untuk video selain YouTube yang perlu di-download)
- Gemini API key dari [Google AI Studio](https://aistudio.google.com/)
- RAM minimal 4 GB dan ruang disk kosong sekitar 6 GB (PyTorch, model IndoBERT 498 MB, model MiniLM sekitar 470 MB)

## Menjalankan Secara Lokal

Perintah di bawah memakai PowerShell (Windows). Di Linux, ganti `.venv\Scripts\Activate.ps1`
dengan `source .venv/bin/activate`.

### 1. Clone repo

```powershell
git clone https://github.com/sheva0410/ProjectKelompok4PI.git
cd ProjectKelompok4PI\Web\hoaxscan-backend
```

### 2. Pasang dependency

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Buat database

```powershell
createdb -U postgres hoaxscan
```

### 4. Buat file `.env`

Buat `Web/hoaxscan-backend/.env` (file ini tidak ikut di-commit):

```
DATABASE_URL=postgresql+psycopg://postgres:PASSWORD@localhost:5432/hoaxscan
GEMINI_API_KEY=isi_key_gemini
GEMINI_MODEL=gemini-3.6-flash
CORS_ORIGINS=http://localhost:5500
```

### 5. Buat tabel dan jalankan backend

```powershell
alembic upgrade head
uvicorn app.main:app --reload
```

Backend berjalan di `http://127.0.0.1:8000`. Cek dengan membuka `http://127.0.0.1:8000/api/health`.

Saat analisis pertama, backend men-download model IndoBERT dan MiniLM secara otomatis,
jadi pemeriksaan pertama lebih lama.

### 6. Jalankan frontend

Di terminal lain:

```powershell
cd ProjectKelompok4PI\Web\hoaxscan-frontend
python -m http.server 5500
```

Buka `http://localhost:5500`. Frontend memakai ES Modules, jadi tidak bisa dibuka langsung lewat `file://`.
Alamat backend diatur di [`js/config.js`](Web/hoaxscan-frontend/js/config.js). Untuk mencoba tampilan
tanpa backend, ubah `MOCK_MODE` menjadi `true`.

## Konfigurasi

Semua pengaturan backend dibaca dari `Web/hoaxscan-backend/.env`.

| Variabel | Wajib | Keterangan |
|---|---|---|
| `DATABASE_URL` | Ya | Alamat PostgreSQL, format `postgresql+psycopg://user:password@host:port/nama_db` |
| `GEMINI_API_KEY` | Tidak | Tanpa key, hanya IndoBERT yang dipakai |
| `GEMINI_MODEL` | Tidak | Nama model Gemini. Biarkan kosong lalu jalankan `python -m app.services.llm_check` untuk melihat model yang tersedia |
| `CORS_ORIGINS` | Ya | Alamat frontend, pisahkan dengan koma bila lebih dari satu. Bawaannya `http://localhost:5173` |
| `MODEL_DIR` | Tidak | Folder model IndoBERT. Bawaannya `models/indobert-hoax-v1` |
| `MODEL_REPO` | Tidak | Repo Hugging Face asal model. Bawaannya `AgataGenX/indobert-hoax-v1` |

Jangan pernah meng-commit `.env` atau API key.

## Endpoint API

| Method | Endpoint | Fungsi |
|---|---|---|
| GET | `/api/health` | Cek backend menyala |
| POST | `/api/submissions` | Kirim link, body `{"url": "https://..."}`. Mengembalikan submission berstatus `pending` |
| GET | `/api/submissions/{id}` | Status dan hasil satu pemeriksaan |
| GET | `/api/submissions` | Riwayat pemeriksaan |

Contoh hasil yang sudah selesai:

```json
{
  "id": 9,
  "status": "done",
  "title": "INDONESIA AMBIL ALIH SABAH & SARAWAK",
  "result": {
    "label": "hoax",
    "confidence": 0.95,
    "explanation": "Klaim bahwa Indonesia mengambil alih Sabah dan Sarawak tidak benar ...",
    "sources": [],
    "modalitas_dinilai": ["teks", "gambar", "video"]
  }
}
```

Dokumentasi interaktif tersedia di `http://127.0.0.1:8000/docs` saat backend berjalan.

## Pengujian

Pengujian backend butuh database khusus tes yang namanya berakhiran `_test`, supaya database development
tidak ikut terhapus.

```powershell
cd Web\hoaxscan-backend
pip install -r requirements-dev.txt
createdb -U postgres hoaxscan_test
copy .env.test.example .env.test   # lalu isi password
python -m pytest
```

Pengujian modul AI bisa dijalankan tanpa database:

```powershell
python -m pytest tests/test_gerbang.py tests/test_rag.py tests/test_gemini_verifier.py tests/test_gemini_video.py tests/test_llm_check.py --noconftest
```

Skrip uji manual (memakai internet dan kuota Gemini):

```powershell
python -m scripts.test_analyze URL1 URL2          # alur lengkap: scraping, IndoBERT, gerbang, RAG, Gemini
python -m scripts.test_analyze --tanpa-media URL  # abaikan gambar dan video
python -m scripts.test_gemini_text URL            # hanya panggilan Gemini
```

Daftar link untuk pengujian ujung ke ujung ada di
[`Web/hoaxscan-frontend/pengujian/tautan-uji.md`](Web/hoaxscan-frontend/pengujian/tautan-uji.md).

## Dataset dan Model

- **Dataset:** "Indonesian Fact and Hoax Political News" dari Kaggle, berisi artikel Turnbackhoax, CNN Indonesia,
  Kompas, dan Tempo. Dipakai untuk melatih IndoBERT dan membangun korpus RAG.
- **Model IndoBERT:** hasil fine-tune dari `indobenchmark/indobert-base-p1`, tersimpan di
  [Hugging Face](https://huggingface.co/AgataGenX/indobert-hoax-v1). Notebook training ada di folder [`Notebook/`](Notebook).
- **Korpus RAG:** 10.379 artikel cek fakta Turnbackhoax tahun 2015 sampai 2023, sudah di-encode di
  `app/data/rag/`. Untuk membangun ulang:

  ```powershell
  pip install -r requirements-dev.txt
  python -m scripts.build_rag_index Dataset/raw/dataset_turnbackhoax_10_cleaned.xlsx
  ```

## Batasan

- Input hanya berupa link. Upload file gambar atau video belum didukung.
- Postingan Facebook, Instagram, dan situs lain yang butuh login tidak bisa dibaca. Beberapa situs juga menolak scraper (HTTP 403).
- Untuk video YouTube yang panjang, hanya 3 menit pertama yang dinilai.
- Korpus rujukan hanya berisi hoaks tahun 2015 sampai 2023. Berita baru, termasuk berita asli, sering tidak punya
  rujukan sehingga hasilnya cenderung **Tidak Pasti**.
- Gemini dipakai lewat free tier, jadi jumlah pemeriksaan per hari terbatas.
- Hasil adalah petunjuk awal, bukan putusan akhir. Tetap bandingkan dengan sumber tepercaya.
