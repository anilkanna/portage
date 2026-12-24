#!/usr/bin/env bash
# Saves the database and all stored files. The platform keeps running.
#   scripts/backup.sh [folder]     KEEP=14 keeps the newest 14 backups
# The file .env is NOT part of it. Without PORTAGE_SECRET_KEY from .env the saved sign-ins cannot be read. Keep a copy in a safe place.
set -euo pipefail
cd "$(dirname "$0")/.."; umask 077
C="${COMPOSE:-docker compose}"; D="${1:-backups}/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$D.part"
$C exec -T db pg_dump -U portage_owner -d portage -Fc > "$D.part/database.dump"
$C exec -T worker-default python -m app.objects export > "$D.part/files.tar"
$C exec -T db pg_restore --list < "$D.part/database.dump" > /dev/null      # the file can be read completely
tar -tf "$D.part/files.tar" > /dev/null
(cd "$D.part" && sha256sum database.dump files.tar > SHA256SUMS); mv "$D.part" "$D"
ls -1d "$(dirname "$D")"/20??????-?????? 2>/dev/null | head -n -"${KEEP:-14}" | while read -r o; do rm -rf -- "$o"; done
echo "Backup: $D ($(du -sh "$D" | cut -f1))"
