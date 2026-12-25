#!/usr/bin/env bash
# The same as install-linux.sh for the .rpm file. Slower, because Fedora loads its system packages first.
R="$(cd "$(dirname "$0")/../.." && pwd)"; O="$R/test-results/install"; mkdir -p "$O"; chmod 777 "$O"
docker run --rm --init --shm-size 512m -e NAME=fedora -v "$R/desktop/dist:/d:ro" -v "$R/desktop/test/inside-linux.sh:/go.sh:ro" -v "$O:/out" fedora:43 bash -c 'for i in 1 2 3; do dnf install -yq --setopt=zchunk=False /d/Portage-*-Linux.rpm >/tmp/i 2>&1 && break; tail -3 /tmp/i; done; dnf install -yq xorg-x11-server-Xvfb ImageMagick procps-ng >/dev/null 2>&1; useradd -m joe; su joe -c "bash /go.sh portage"; rpm -e portage; [ -e /opt/Portage ] && echo "FILES LEFT" || echo "fedora: removed cleanly"'
