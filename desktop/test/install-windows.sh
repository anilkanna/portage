#!/usr/bin/env bash
# Installs the finished Windows file with wine (Windows programs on Linux), starts the installed engine and copies mail with it.
# This is not a real Windows. It finds missing files and most path and file errors.
set -euo pipefail
R="$(cd "$(dirname "$0")/../.." && pwd)"; G=http://sim:9000/google; O="$R/test-results/install"; mkdir -p "$O"; chmod 777 "$O"
printf 'FROM electronuserland/builder:wine\nUSER root\nRUN apt-get update -q && apt-get install -yq xvfb imagemagick xdotool\n' | docker build -q -t pt-wine - >/dev/null
docker run --rm --init --add-host sim:127.0.0.1 --shm-size 512m -u "$(id -u)" -e LC_ALL=C.UTF-8 -e PARTS=/parts -e KILLS=0 -e BOXES="${BOXES:-60}" -e ADMIN_EMAIL=admin@portage.example -e NEW_PW=Correct-Horse-7-Battery -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$R/desktop/dist:/d:ro" -v "$O:/out" -v "$HOME/.cache/portage-desktop/parts/linux-x64:/parts:ro" -v "$R/backend:/srv:ro" -v "$R/scripts/load.py:/load.py:ro" -v "$R/desktop/test/crash.py:/crash.py:ro" \
  -e PORTAGE_GOOGLE_TOKEN_URL=$G/token -e PORTAGE_GOOGLE_API_URL=$G -e PORTAGE_GMAIL_API_URL=$G -e PORTAGE_PEOPLE_API_URL=$G/people -e PORTAGE_ADMIN_API_URL=$G -e PORTAGE_MS_LOGIN_URL=http://sim:9000/ms -e PORTAGE_GRAPH_URL=http://sim:9000/graph/v1.0 -e PORTAGE_SIM_RATE_SCALE=1000 -e PORTAGE_ALLOW_PRIVATE_HOSTS=1 -v "$R/desktop/test/inside-windows.sh:/go.sh:ro" pt-wine bash /go.sh
