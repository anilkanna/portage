#!/usr/bin/env bash
# Tests the Linux desktop version with the real window and the complete browser test, against stand-in providers.
# desktop/test/run.sh               program from the collected parts
# desktop/test/run.sh /opt/Portage  an unpacked or installed program
set -uo pipefail
R="$(cd "$(dirname "$0")/../.." && pwd)"; B="$HOME/.cache/portage-desktop"; O="$R/test-results/desktop"; rm -rf "$O"; mkdir -p "$O/data"; chmod -R 777 "$O"; I=mcr.microsoft.com/playwright:v1.66.1-noble; N=pdesk$$
if [ -n "${1:-}" ]; then M=(-v "$(cd "$1" && pwd):/prog:ro" -e EXE=/prog/portage); else M=(-v "$B/run:/prog:ro" -v "$R/desktop/app:/app:ro" -v "$B/parts/linux-x64:/parts:ro" -e EXE=/prog/electron -e APP=/app -e PORTAGE_PARTS=/parts); fi
export ADMIN_EMAIL=admin@portage.example NEW_PW="T$(head -c 40 /dev/urandom | base64 | tr -dc A-Za-z0-9 | cut -c1-19)" ADMIN_PASSWORD=unused
trap 'docker rm -f $N $N-sim >/dev/null 2>&1; docker network rm $N >/dev/null 2>&1' EXIT; docker network create $N >/dev/null
docker run -d --name $N-sim --network $N --network-alias sim -v "$B/parts/linux-x64/python:/py:ro" -v "$R/backend:/srv:ro" -w /srv $I /py/bin/python3 -B -m uvicorn simulators.app:app --host 0.0.0.0 --port 9000 --log-level warning >/dev/null
G=http://sim:9000/google; W=(-e NEW_PW -e ADMIN_EMAIL -e ADMIN_PASSWORD -v "$R/frontend/node_modules:/w/node_modules:ro" -v "$O:/out" -w /w --ipc=host -u "$(id -u)" -e HOME=/tmp)
docker run -d --init --name $N --network $N "${M[@]}" "${W[@]}" -v "$R/desktop/test:/w/dt:ro" -e PORTAGE_DATA=/out/data -e PORTAGE_GOOGLE_TOKEN_URL=$G/token -e PORTAGE_GOOGLE_API_URL=$G -e PORTAGE_GMAIL_API_URL=$G -e PORTAGE_PEOPLE_API_URL=$G/people -e PORTAGE_ADMIN_API_URL=$G -e PORTAGE_MS_LOGIN_URL=http://sim:9000/ms -e PORTAGE_GRAPH_URL=http://sim:9000/graph/v1.0 -e PORTAGE_SIM_RATE_SCALE=1000 -e PORTAGE_ALLOW_PRIVATE_HOSTS=1 $I xvfb-run -a node dt/window.js >/dev/null
for i in $(seq 120); do [ -e "$O/ready" ] || [ -e "$O/failed" ] || ! docker ps -q --filter name=^$N$ | grep -q . || { sleep .5; continue; }; break; done
r=0; if [ -e "$O/ready" ]; then docker run --rm --network container:$N "${W[@]}" -e BASE=http://localhost:8097 -v "$R/frontend/e2e:/w/e2e:ro" $I node_modules/.bin/playwright test -c e2e/playwright.config.ts --reporter=line || r=1; fi
touch "$O/stop"; w=$(docker wait $N); docker logs $N 2>&1 | tail -30; grep -vc '"info"' "$O/data/logs/portage.log"; [ "$w" = 0 ] && [ $r = 0 ]
