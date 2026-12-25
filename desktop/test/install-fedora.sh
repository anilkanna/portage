#!/usr/bin/env bash
# The same as install-linux.sh for the .rpm file. The system packages are loaded once and kept in the image pt-fedora.
set -euo pipefail
R="$(cd "$(dirname "$0")/../.." && pwd)"; O="$R/test-results/install"; mkdir -p "$O"; chmod 777 "$O"
printf 'FROM fedora:43\nRUN for i in 1 2 3; do dnf install -yq --setopt=zchunk=False --setopt=install_weak_deps=False gtk3 libnotify nss libXScrnSaver libXtst xdg-utils at-spi2-core libuuid alsa-lib mesa-libgbm xorg-x11-server-Xvfb ImageMagick procps-ng && break; done; useradd -m joe\n' | docker build -q -t pt-fedora - >/dev/null
docker run --rm --init --network none --shm-size 512m -e NAME=fedora -v "$R/desktop/dist:/d:ro" -v "$R/desktop/test/inside-linux.sh:/go.sh:ro" -v "$O:/out" pt-fedora bash -c 'rpm -i /d/Portage-*-Linux.rpm; su joe -c "bash /go.sh portage"; rpm -e portage; echo "fedora: files left after removal: $(find /opt/Portage -type f 2>/dev/null | wc -l)"'
