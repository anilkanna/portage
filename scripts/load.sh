#!/usr/bin/env bash
# Load test on the running test stack (scripts/test-stack.sh up):  scripts/load.sh 1 100 1000 5000 10000
set -euo pipefail
cd "$(dirname "$0")/.."; g() { grep "^$1=" .env.test | cut -d= -f2-; }
export NEW_PW="$(g NEW_PW)" ADMIN_EMAIL="$(g ADMIN_EMAIL)"
docker run --rm --network portage-test_internal -e NEW_PW -e ADMIN_EMAIL -e MESSAGES="${MESSAGES:-5}" -v "$PWD/scripts/load.py:/srv/load.py:ro" portage/backend:latest python load.py "$@"
