#!/usr/bin/env bash
# Installs the finished Linux files in fresh systems without Python, Node or a database, and starts them with a virtual screen.
set -uo pipefail
R="$(cd "$(dirname "$0")/../.." && pwd)"; O="$R/test-results/install"; mkdir -p "$O"; chmod 777 "$O"
L="libgtk-3-0 libnotify4 libnss3 libxss1 libxtst6 xdg-utils libatspi2.0-0 libuuid1 libsecret-1-0 libgbm1 xvfb x11-apps imagemagick procps"
image() { printf 'FROM %s\nENV DEBIAN_FRONTEND=noninteractive\nRUN apt-get update -q && apt-get install -yq %s %s && useradd -m joe\n' "$1" "$L" "$2" | docker build -q -t "pt-${1%%:*}" - >/dev/null; }
go() { docker run --rm --init --shm-size 512m -e NAME="$1" -v "$R/desktop/dist:/d:ro" -v "$R/desktop/test/inside-linux.sh:/go.sh:ro" -v "$O:/out" "$2" bash -c "$3"; }
image ubuntu:24.04 libasound2t64 & image debian:12 libasound2 & wait
I='dpkg -i /d/Portage-*-Linux.deb >/tmp/i 2>&1 || tail -4 /tmp/i; echo "$NAME: other languages here: $(for x in python3 node psql java; do command -v $x; done | wc -l)"; su joe -c "bash /go.sh portage"; dpkg -r portage >/dev/null 2>&1; [ -e /opt/Portage ] && echo "$NAME: FILES LEFT" || echo "$NAME: removed cleanly"'
go ubuntu pt-ubuntu "$I" & go debian pt-debian "$I" & go appimage pt-ubuntu 'su joe -c "APPIMAGE_EXTRACT_AND_RUN=1 bash /go.sh /d/Portage-*-Linux.AppImage"' & wait
