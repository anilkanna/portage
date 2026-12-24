#!/usr/bin/env bash
# Writes the API and database documents again from the code
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm --network none --user "$(id -u):$(id -g)" -e PORTAGE_SECRET_KEY=MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE= -v "$PWD/scripts/gen_docs.py:/srv/gen_docs.py:ro" -v "$PWD/docs:/docs" portage/backend:latest python gen_docs.py /docs
