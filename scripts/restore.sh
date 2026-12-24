#!/usr/bin/env bash
# Replaces the whole database and brings back the stored files:  scripts/restore.sh backups/20261224-030000
# Needs the same .env (PORTAGE_SECRET_KEY) as at the time of the backup.
set -euo pipefail
cd "$(dirname "$0")/.."
C="${COMPOSE:-docker compose}"; B="${1:?name the backup folder}"
(cd "$B" && sha256sum -c --quiet SHA256SUMS)
if [ "${YES:-}" != "replace" ]; then read -rp "All present data is replaced by the backup $B. Type replace to go on: " a; [ "$a" = replace ] || { echo "Nothing was changed."; exit 1; }; fi
$C up -d --wait db redis storage
$C stop -t 60 proxy api worker worker-default scheduler
q() { $C exec -T db psql -v ON_ERROR_STOP=1 -qU portage_owner -d postgres -c "$1"; }
q "drop database if exists portage_new"; q "create database portage_new"
q "do \$\$ begin if not exists (select from pg_roles where rolname='portage_app') then create role portage_app nologin; end if; end \$\$"
$C exec -T db pg_restore -U portage_owner -d portage_new --exit-on-error < "$B/database.dump"      # the old database stays until this has worked
q "drop database if exists portage_old with (force)"; q "alter database portage rename to portage_old"; q "alter database portage_new rename to portage"
$C exec -T redis redis-cli flushall > /dev/null
$C run --rm -T migrate
$C run --rm -T --no-deps worker-default python -m app.objects import < "$B/files.tar"
$C run --rm -T --no-deps worker-default python -m app.objects after-restore
$C up -d --wait
echo "Restored. The former database is kept as portage_old. Runs are paused, look at them and press Go on."
