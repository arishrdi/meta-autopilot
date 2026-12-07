#!/usr/bin/env bash
# Update aplikasi ke versi terbaru di GitHub. Dijalankan otomatis oleh GitHub Actions,
# atau manual di VPS:  bash scripts/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

BRANCH="${1:-main}"
echo "==> Mengambil kode terbaru ($BRANCH)"
git fetch --prune origin "$BRANCH"
PREV=$(git rev-parse HEAD)
git reset --hard "origin/$BRANCH"
echo "    $PREV -> $(git rev-parse HEAD)"

COMPOSE="docker compose"
if grep -qE '^DOMAIN=.+' .env 2>/dev/null; then
  COMPOSE="docker compose --profile https"
fi

echo "==> Build & restart"
$COMPOSE up -d --build --remove-orphans

echo "==> Cek kesehatan aplikasi"
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo "    OK: $(curl -fsS http://127.0.0.1:8000/health)"
    docker image prune -f >/dev/null
    echo "==> Deploy selesai"
    exit 0
  fi
  sleep 2
done

echo "!! Aplikasi tidak sehat setelah deploy. Log terakhir:"
docker compose logs --tail=60 app
echo "!! Kembali ke versi sebelumnya ($PREV)"
git reset --hard "$PREV"
$COMPOSE up -d --build
exit 1
