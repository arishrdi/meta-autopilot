# Deploy ke VPS + update otomatis setiap push

Alurnya:

```
git push ke main ──► GitHub Actions: jalankan tes ──(lulus)──► SSH ke VPS ──► scripts/deploy.sh
                                         │                                   ├─ git pull versi terbaru
                                         └─(gagal)──► tidak deploy           ├─ build & restart Docker
                                                                             ├─ cek /health
                                                                             └─ gagal? kembali ke versi lama otomatis
```

Data Anda (database, `.env`, profil bisnis di `data/config/`) disimpan di VPS dan **tidak pernah** tertimpa oleh update.

## Kebutuhan
- VPS Ubuntu 22.04/24.04 atau Debian 12, minimal **1 GB RAM** (contoh: DigitalOcean, Vultr, IDCloudHost, Biznet Gio, Niagahoster VPS).
- (Disarankan) **Domain/subdomain**, misalnya `autopilot.tokoanda.com`. Domain diperlukan untuk HTTPS dan untuk webhook Meta.
  Di pengaturan DNS, buat **A record** yang mengarah ke IP VPS.

---

## Langkah 1: Setup VPS (sekali saja)

Login ke VPS:

```bash
ssh root@IP_VPS
```

> **Jika repo GitHub Anda Private** (disarankan), VPS perlu izin untuk mengambil kode. Lakukan langkah 1a dulu.
> Jika repo Public, langsung ke 1b.

### 1a. Deploy key (khusus repo Private)
Di VPS:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/github_deploy -N "" -C "vps-meta-autopilot"
```

```bash
cat ~/.ssh/github_deploy.pub
```

Salin hasilnya ke GitHub: repo → **Settings → Deploy keys → Add deploy key**. Tempel kuncinya dan **jangan** centang *Allow write access*.

Lalu daftarkan kunci itu di VPS:

```bash
printf 'Host github.com\n  IdentityFile ~/.ssh/github_deploy\n  IdentitiesOnly yes\n' >> ~/.ssh/config
```

### 1b. Jalankan script setup
Repo **Public**:

```bash
curl -fsSL https://raw.githubusercontent.com/arishrdi/meta-autopilot/main/scripts/setup-vps.sh | bash
```

Repo **Private** (memakai deploy key dari 1a):

```bash
git clone git@github.com:arishrdi/meta-autopilot.git /opt/meta-autopilot
```

```bash
cd /opt/meta-autopilot && bash scripts/setup-vps.sh
```

Script ini memasang Docker, menyiapkan folder `/opt/meta-autopilot`, membuat `.env`, dan menyalin contoh profil bisnis ke `data/config/`.

## Langkah 2: Isi konfigurasi

```bash
nano /opt/meta-autopilot/.env
```

Isi token Meta, API key AI, dan `ADMIN_PASSWORD` yang kuat. Isi juga `DOMAIN=autopilot.tokoanda.com` jika punya domain.

```bash
nano /opt/meta-autopilot/data/config/business_profile.md
```

```bash
nano /opt/meta-autopilot/data/config/reply_rules.json
```

> Mulai dengan `DRY_RUN=true`. Setelah balasan AI di dashboard terlihat benar, ubah ke `false`, lalu jalankan
> `docker compose restart app`.

## Langkah 3: Jalankan

```bash
cd /opt/meta-autopilot && bash scripts/deploy.sh
```

- **Dengan domain:** buka `https://autopilot.tokoanda.com`. Sertifikat HTTPS dibuat otomatis oleh Caddy dalam beberapa detik.
  URL webhook untuk Meta: `https://autopilot.tokoanda.com/webhook`.
- **Tanpa domain:** demi keamanan, dashboard tidak dibuka ke internet. Akses dari komputer Anda lewat SSH tunnel:

  ```bash
  ssh -L 8000:127.0.0.1:8000 root@IP_VPS
  ```

  Selama jendela SSH itu terbuka, buka `http://localhost:8000` di browser. Auto-post dan auto-reply (mode polling) tetap
  berjalan 24 jam walaupun tunnel ditutup.

---

## Langkah 4: Aktifkan update otomatis dari GitHub

### 4a. Buat SSH key khusus untuk GitHub Actions
Jalankan **di komputer Anda** (bukan di VPS):

```bash
ssh-keygen -t ed25519 -f gha_deploy -N "" -C "github-actions-deploy"
```

Daftarkan kunci publiknya ke VPS:

```bash
ssh-copy-id -i gha_deploy.pub root@IP_VPS
```

Ambil "sidik jari" VPS agar GitHub hanya mau terhubung ke VPS Anda yang asli:

```bash
ssh-keyscan -H IP_VPS
```

### 4b. Simpan secrets di GitHub
Buka repo → **Settings → Secrets and variables → Actions → New repository secret**:

| Nama secret | Isi |
|---|---|
| `VPS_HOST` | IP VPS, mis. `103.xx.xx.xx` |
| `VPS_SSH_KEY` | Seluruh isi file `gha_deploy` (kunci **privat**, termasuk baris `-----BEGIN ...` dan `-----END ...`) |
| `VPS_KNOWN_HOSTS` | Hasil perintah `ssh-keyscan` di atas |
| `VPS_USER` | *(opsional)* default `root` |
| `VPS_PORT` | *(opsional)* default `22` |
| `VPS_APP_DIR` | *(opsional)* default `/opt/meta-autopilot` |

Setelah disimpan di GitHub, **hapus** file `gha_deploy` dari komputer Anda.

### 4c. Selesai
Setiap kali Anda `git push` ke branch `main`:
1. Tab **Actions** di GitHub menjalankan tes otomatis.
2. Jika tes lulus, kode terbaru di-deploy ke VPS.
3. Jika aplikasi gagal menyala setelah update, VPS otomatis kembali ke versi sebelumnya dan tab Actions ditandai merah ❌.

Untuk deploy ulang tanpa push: tab **Actions → Test & Deploy → Run workflow**.

---

## Perintah berguna di VPS

Semua perintah dijalankan dari dalam folder aplikasi:

```bash
cd /opt/meta-autopilot
```

| Keperluan | Perintah |
|---|---|
| Lihat log langsung | `docker compose logs -f app` |
| Status | `docker compose ps` |
| Restart (misalnya setelah mengubah `.env`) | `docker compose restart app` |
| Update manual | `bash scripts/deploy.sh` |
| Stop | `docker compose --profile https down` |

**Backup**: semua data ada di folder `data/` dan file `.env`. Contoh perintah backup:

```bash
tar czf ~/backup-autopilot-$(date +%F).tgz -C /opt/meta-autopilot data .env
```

## Catatan
- Perubahan pada `data/config/business_profile.md` dan `reply_rules.json` langsung dipakai tanpa restart.
- Jika aplikasi berhenti tepat saat sedang memposting (misalnya saat deploy), postingan itu ditandai **failed**
  dengan catatan "cek manual". Postingan tidak diulang otomatis, agar tidak terbit dobel.
- Jangan simpan token atau API key di repo GitHub. Simpan hanya di `.env` di VPS.
