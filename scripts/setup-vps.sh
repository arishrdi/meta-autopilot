#!/usr/bin/env bash
# Setup pertama kali di VPS Ubuntu/Debian. Jalankan sebagai root atau user dengan sudo:
#   curl -fsSL https://raw.githubusercontent.com/arishrdi/meta-autopilot/main/scripts/setup-vps.sh | bash
# atau setelah clone:  bash scripts/setup-vps.sh
set -euo pipefail

REPO="${REPO:-https://github.com/arishrdi/meta-autopilot.git}"
DIR="${DIR:-/opt/meta-autopilot}"
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

echo "==> Install Docker (jika belum ada)"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | $SUDO sh
fi
$SUDO apt-get install -y git curl >/dev/null 2>&1 || true
if [ "$(id -u)" -ne 0 ]; then
  $SUDO usermod -aG docker "$USER" || true
fi

echo "==> Ambil kode ke $DIR"
if [ ! -d "$DIR/.git" ]; then
  $SUDO mkdir -p "$DIR" && $SUDO chown "$(id -u):$(id -g)" "$DIR"
  git clone "$REPO" "$DIR"
fi
cd "$DIR"

echo "==> Siapkan .env & folder data"
[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "    .env dibuat dari contoh - WAJIB diisi"; }
mkdir -p data/config
[ -f data/config/business_profile.md ] || cp config/business_profile.md data/config/
[ -f data/config/reply_rules.json ] || cp config/reply_rules.json data/config/

echo "==> Firewall (jika ufw aktif)"
if command -v ufw >/dev/null && $SUDO ufw status | grep -q active; then
  $SUDO ufw allow 22/tcp; $SUDO ufw allow 80/tcp; $SUDO ufw allow 443/tcp
fi

cat <<MSG

Selesai. Langkah berikutnya:
  1. nano $DIR/.env                              # isi token Meta, API key AI, password, DOMAIN
  2. nano $DIR/data/config/business_profile.md   # profil bisnis Anda
  3. nano $DIR/data/config/reply_rules.json      # template balasan
  4. cd $DIR && bash scripts/deploy.sh           # jalankan aplikasi
MSG
