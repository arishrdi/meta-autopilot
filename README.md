# Meta Autopilot: posting & balas komentar otomatis (Facebook, Instagram, Threads)

Fitur:
- **Jadwalkan postingan** ke Facebook Page, Instagram Business dan Threads sekaligus dari satu dashboard.
- **Caption otomatis dengan AI (Claude atau Gemini)**: cukup tulis brief, misalnya "promo bolu pandan minggu ini".
- **Auto-reply komentar**:
  1. Komentar spam (kata di `ignore_keywords`) diabaikan.
  2. Komentar yang mengandung kata kunci (harga, alamat, COD, ...) dibalas dengan **template** Anda.
  3. Sisanya dinilai oleh **AI (Claude atau Gemini)** berdasarkan `config/business_profile.md`. AI bisa membalas, melewati (spam/emoji saja), atau
     **mengeskalasi** ke Anda (komplain, refund, atau pertanyaan yang jawabannya tidak ada di profil).
     Komentar yang dieskalasi muncul di dashboard untuk dibalas manual.
- Pengaman: mode **DRY_RUN**, batas balasan per jam, tidak membalas komentar sendiri, setiap komentar hanya diproses sekali,
  komentar lama diabaikan, dashboard dilindungi password.
- Komentar diambil lewat **polling** (default tiap 5 menit, tanpa perlu domain publik) dan/atau **webhook** real-time (FB & IG).
- Token Threads (berlaku 60 hari) diperpanjang otomatis setiap minggu.

## 1. Instalasi

```bash
cd meta-autopilot
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # lalu isi .env
```

## 2. Isi data bisnis
> Di server, simpan kedua file ini di `data/config/` (tidak ikut git, tidak tertimpa saat update).
> Jika `data/config/` tidak ada, aplikasi memakai contoh di `config/`.

- `config/business_profile.md`: produk, harga, jam buka, kontak, kebijakan, dan gaya bahasa. **AI hanya menjawab dari sini.**
- `config/reply_rules.json`: template balasan per kata kunci. `{name}` diganti dengan nama komentator.

## 3. Siapkan akses Meta

1. Buat aplikasi di **developers.facebook.com → My Apps → Create App** (tipe *Business*).
2. **Facebook & Instagram**
   - Instagram harus berupa akun **Business/Creator** yang terhubung ke Facebook Page Anda.
   - Tambahkan produk *Facebook Login for Business* dan *Instagram Graph API*.
   - Izin yang dibutuhkan: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`,
     `pages_read_user_content`, `pages_manage_engagement`, `instagram_basic`,
     `instagram_content_publish`, `instagram_manage_comments`.
   - Lewat **Graph API Explorer**, buat User Token dengan izin di atas, tukar ke *long-lived token*, lalu panggil
     `GET /me/accounts` untuk mendapatkan **Page access token** (tidak kedaluwarsa) dan `FB_PAGE_ID`.
   - `GET /{page-id}?fields=instagram_business_account` → isi sebagai `IG_USER_ID`.
3. **Threads**
   - Tambahkan use case *Access the Threads API* di aplikasi yang sama.
   - Izin: `threads_basic`, `threads_content_publish`, `threads_read_replies`, `threads_manage_replies`.
   - Buat token, tukar ke long-lived token (`th_exchange_token`), lalu isi `THREADS_USER_ID` dan `THREADS_ACCESS_TOKEN`.
4. Selama aplikasi masih dalam **Development mode**, sistem ini sudah bisa dipakai untuk Page/akun milik Anda sendiri
   (Anda sebagai admin aplikasi). App Review hanya diperlukan jika dipakai untuk akun orang lain.

## 4. Pilih AI: Claude, Gemini, atau keduanya

| Pengaturan `.env` | Arti |
|---|---|
| `AI_PROVIDER=claude` | AI utama Claude. Isi `ANTHROPIC_API_KEY` (buat di **platform.claude.com**). Model: `CLAUDE_MODEL`, default `claude-opus-5-5`. |
| `AI_PROVIDER=gemini` | AI utama Gemini. Isi `GEMINI_API_KEY` (buat di **aistudio.google.com** → *Get API key*). Model: `GEMINI_MODEL`, default `gemini-3.8-flash`. |
| `AI_FALLBACK_PROVIDER=gemini` / `claude` | **Cadangan otomatis**: jika AI utama error (API key salah, kuota habis, server down), AI cadangan langsung dipakai. Kosongkan jika tidak perlu. |

- Cukup isi API key untuk provider yang Anda pakai. Untuk memakai cadangan, isi API key keduanya.
- Jika AI memblokir komentar karena alasan keamanan konten, komentar itu **tidak** dilempar ke AI lain, tetapi masuk daftar "Perlu ditangani manual".
- Log komentar di dashboard mencatat AI mana yang menjawab (`ai:claude` atau `ai:gemini`).
- Biaya dihitung per pemakaian oleh masing-masing provider. Gemini punya kuota gratis dengan batas harian.
  Balasan dari template kata kunci tidak memakai AI sama sekali.
- Nama model bisa berubah seiring rilis baru; cukup ganti `CLAUDE_MODEL` / `GEMINI_MODEL` di `.env`.

## 5. Jalankan

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Buka `http://localhost:8000` dan login dengan `ADMIN_USER`/`ADMIN_PASSWORD`.

**Mulailah dengan `DRY_RUN=true`.** Pada mode ini semua balasan dan postingan hanya dicatat di dashboard.
Jika hasil balasan AI sudah sesuai, ubah ke `DRY_RUN=false` lalu restart.

**Deploy ke VPS + update otomatis setiap `git push`:** lihat **[DEPLOY.md](DEPLOY.md)**.

## 6. (Opsional) Webhook real-time
Butuh domain HTTPS publik (VPS + Nginx/Caddy, atau Cloudflare Tunnel).
- Di dashboard Meta App → *Webhooks*: callback URL `https://domain-anda/webhook`, verify token = `META_WEBHOOK_VERIFY_TOKEN`.
- Subscribe objek **Page** field `feed` dan objek **Instagram** field `comments`. Isi juga `META_APP_SECRET` agar signature terverifikasi.
- Polling tetap berjalan sebagai cadangan. Komentar yang sama tidak akan dibalas dua kali.

## Catatan penting
- Instagram **wajib** memakai gambar, berupa URL publik `.jpg` (misalnya dari hosting atau CDN Anda). Threads maksimal 500 karakter.
- Patuhi kebijakan platform Meta: jangan membalas secara massal dengan teks identik ke banyak orang dalam waktu singkat.
  Karena itu ada batas `MAX_REPLIES_PER_HOUR`, dan sebaiknya template kata kunci dibuat beberapa variasi.
- Versi Graph API bisa diatur lewat `GRAPH_API_VERSION` jika Meta merilis versi baru.

## Struktur
```
app/meta.py       klien Graph API (Facebook, Instagram, Threads)
app/ai.py         AI (Claude/Gemini + cadangan): keputusan balasan + pembuat caption
app/replier.py    alur auto-reply (spam → aturan → AI → batas → kirim)
app/scheduler.py  publish terjadwal, polling komentar, refresh token Threads
app/main.py       dashboard + webhook
tests/            tes otomatis (API Meta, Claude & Gemini di-mock): python -m pytest
```
