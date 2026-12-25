#!/usr/bin/env bash
# Crash and speed test of the desktop engine:  KILLS=2 BOXES=300 desktop/test/crash.sh
set -euo pipefail
R="$(cd "$(dirname "$0")/../.." && pwd)"; G=http://sim:9000/google
docker run --rm --init --add-host sim:127.0.0.1 --tmpfs /data:mode=1777 -u "$(id -u)" -e HOME=/tmp -e PARTS=/parts -e DATA=/data/p -e KILLS="${KILLS:-2}" -e BOXES="${BOXES:-300}" -e MESSAGES="${MESSAGES:-5}" -e ADMIN_EMAIL=admin@portage.example -e NEW_PW=Correct-Horse-7-Battery -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$HOME/.cache/portage-desktop/parts/linux-x64:/parts:ro" -v "$R/backend:/srv:ro" -v "$R/scripts/load.py:/load.py:ro" -v "$R/desktop/test/crash.py:/crash.py:ro" \
  -e PORTAGE_GOOGLE_TOKEN_URL=$G/token -e PORTAGE_GOOGLE_API_URL=$G -e PORTAGE_GMAIL_API_URL=$G -e PORTAGE_PEOPLE_API_URL=$G/people -e PORTAGE_ADMIN_API_URL=$G -e PORTAGE_MS_LOGIN_URL=http://sim:9000/ms -e PORTAGE_GRAPH_URL=http://sim:9000/graph/v1.0 -e PORTAGE_SIM_RATE_SCALE=1000 -e PORTAGE_ALLOW_PRIVATE_HOSTS=1 \
  mcr.microsoft.com/playwright:v1.66.1-noble /parts/python/bin/python3 /crash.py
