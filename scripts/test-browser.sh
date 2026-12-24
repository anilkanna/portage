#!/usr/bin/env bash
# Browser test against the running test stack (scripts/test-stack.sh up). Pictures go to test-results/.
set -euo pipefail
cd "$(dirname "$0")/.."; mkdir -p test-results; chmod 777 test-results
g() { grep "^$1=" .env.test | cut -d= -f2-; }
grep -q ^NEW_PW= .env.test || echo "NEW_PW=$(head -c 40 /dev/urandom | base64 | tr -dc A-Za-z0-9 | cut -c1-20)" >> .env.test
export NEW_PW="$(g NEW_PW)" ADMIN_EMAIL="$(g ADMIN_EMAIL)" ADMIN_PASSWORD="$(g ADMIN_PASSWORD)"
docker run --rm --network portage-test_internal --ipc=host -e NEW_PW -e ADMIN_EMAIL -e ADMIN_PASSWORD -e BASE=http://localhost:8096 -v "$PWD/frontend/e2e:/w/e2e:ro" -v "$PWD/frontend/node_modules:/w/node_modules:ro" -v "$PWD/test-results:/out" -w /w mcr.microsoft.com/playwright:v1.66.1-noble node_modules/.bin/playwright test -c e2e/playwright.config.ts --reporter=line "$@"
