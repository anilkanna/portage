#!/usr/bin/env bash
# Complete copy of the platform with stand-in providers, on port 8096. "scripts/test-stack.sh up|down". Never use it for customers.
set -euo pipefail
cd "$(dirname "$0")/.."; umask 077
C="docker compose -p portage-test --env-file .env.test -f docker-compose.yml -f docker-compose.test.yml"
case "${1:-up}" in
  up) if [ ! -f .env.test ]; then r() { head -c 200 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | cut -c1-"$1"; }
        printf '%s\n' "PORTAGE_PUBLIC_URL=http://localhost:8096" "HTTP_PORT=8096" "OWNER_DB_PASSWORD=$(r 32)" "APP_DB_PASSWORD=$(r 32)" "REDIS_PASSWORD=$(r 32)" "PORTAGE_SECRET_KEY=$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')" "S3_ACCESS_KEY=$(r 20)" "S3_SECRET_KEY=$(r 40)" "METRICS_TOKEN=$(r 40)" "ADMIN_EMAIL=admin@test.example" "ADMIN_PASSWORD=$(r 20)" "SIM_RATE_SCALE=${SIM_RATE_SCALE:-1}" > .env.test; fi
      docker build -q -t portage/backend:latest backend >/dev/null & a=$!; docker build -q -t portage/web:latest frontend >/dev/null & b=$!; wait $a; $C build -q sim; wait $b
      $C up -d --wait --quiet-pull ;;
  down) $C down -v ;;
  *) $C "$@" ;;
esac
