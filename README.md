# Meta Autopilot: posting & balas komentar otomatis (Facebook, Instagram, Threads)

Fitur:
- **Jadwalkan postingan** ke Facebook Page, Instagram Business dan Threads sekaligus dari satu dashboard.
- **Caption otomatis dengan AI (Claude)**: cukup tulis brief, misalnya "promo bolu pandan minggu ini".
- **Auto-reply komentar**:
  1. Komentar spam (kata di `ignore_keywords`) diabaikan.
  2. Komentar yang mengandung kata kunci (harga, alamat, COD, ...) dibalas dengan **template** Anda.
  3. Sisanya dinilai oleh **AI** berdasarkan `config/business_profile.md`. AI bisa membalas, melewati (spam/emoji saja), atau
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

## 4. API key Claude
Buat API key di **platform.claude.com** (Console) lalu isi `ANTHROPIC_API_KEY` di `.env`.
Model default: `claude-opus-5-5` (ubah lewat `CLAUDE_MODEL`). Biaya dihitung per pemakaian. Balasan dari
template kata kunci tidak memakai AI sama sekali.

## 5. Jalankan

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Buka `http://localhost:8000` dan login dengan `ADMIN_USER`/`ADMIN_PASSWORD`.

**Mulailah dengan `DRY_RUN=true`.** Pada mode ini semua balasan dan postingan hanya dicatat di dashboard.
Jika hasil balasan AI sudah sesuai, ubah ke `DRY_RUN=false` lalu restart.

Dengan Docker:
```bash
docker build -t meta-autopilot . && docker run -d --env-file .env -v $(pwd)/data:/app/data -p 8000:8000 meta-autopilot
```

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
app/ai.py         Claude: keputusan balasan + pembuat caption
app/replier.py    alur auto-reply (spam → aturan → AI → batas → kirim)
app/scheduler.py  publish terjadwal, polling komentar, refresh token Threads
app/main.py       dashboard + webhook
tests/            tes otomatis (API Meta & AI di-mock): python -m pytest
```
