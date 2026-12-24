#!/usr/bin/env bash
# First installation: creates .env with random secrets, builds and starts everything.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
r() { head -c 200 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | cut -c1-"$1"; }
if [ ! -f .env ]; then
  mail="${ADMIN_EMAIL:-admin@portage.example}"
  cat > .env <<EOF
PORTAGE_PUBLIC_URL=${PORTAGE_PUBLIC_URL:-http://localhost:${HTTP_PORT:-8095}}
HTTP_PORT=${HTTP_PORT:-8095}
BIND_ADDRESS=${BIND_ADDRESS:-127.0.0.1}
PORTAGE_COOKIE_SECURE=${PORTAGE_COOKIE_SECURE:-false}
OWNER_DB_PASSWORD=$(r 32)
APP_DB_PASSWORD=$(r 32)
REDIS_PASSWORD=$(r 32)
PORTAGE_SECRET_KEY=$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')
S3_ACCESS_KEY=$(r 20)
S3_SECRET_KEY=$(r 40)
METRICS_TOKEN=$(r 40)
GRAFANA_PASSWORD=$(r 20)
ADMIN_EMAIL=$mail
ADMIN_PASSWORD=$(r 20)
WORKER_CONCURRENCY=12
WORKER_REPLICAS=1
# Optional: mail server for notifications and the mail-flow test
SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=
# Optional: Claude for the assistant. Each tenant must also switch it on in the settings.
ANTHROPIC_API_KEY=
EOF
  echo ".env was created. The first sign-in is stored there as ADMIN_EMAIL and ADMIN_PASSWORD."
fi
docker compose build --quiet
docker compose up -d --wait
echo "Ready: $(grep ^PORTAGE_PUBLIC_URL .env | cut -d= -f2-)"
