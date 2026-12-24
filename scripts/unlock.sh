#!/usr/bin/env bash
# New start password for a user who cannot sign in any more:  scripts/unlock.sh you@example.com
set -euo pipefail
cd "$(dirname "$0")/.."; read -rsp "New start password (at least 12 characters): " p; echo
printf '%s\n' "$p" | ${COMPOSE:-docker compose} exec -T api python -m app.unlock "${1:?e-mail address}"
