#!/usr/bin/env bash
# Collects the parts of the desktop version for one system:  desktop/collect.sh linux-x64|win-x64|mac-x64|mac-arm64
# Result: ~/.cache/portage-desktop/parts/<system>/{python,pg,engine,web}. Needs internet only for parts that are not in the cache yet.
set -euo pipefail
R="$(cd "$(dirname "$0")/.." && pwd)"; B="${PORTAGE_CACHE:-$HOME/.cache/portage-desktop}"; PG=17.12.0; PY=3.13; UV=0.14.0
case $1 in linux-x64) T=x86_64-unknown-linux-gnu P=linux-x86_64-gnu;; win-x64) T=x86_64-pc-windows-msvc P=windows-x86_64-none;; mac-x64) T=x86_64-apple-darwin P=macos-x86_64-none;; mac-arm64) T=aarch64-apple-darwin P=macos-aarch64-none;; *) exit 2;; esac
mkdir -p "$B"/{pg,tools}; O="$B/parts/$1"; rm -rf "$O"; mkdir -p "$O"
uv="$B/tools/uv-x86_64-unknown-linux-musl/uv"; [ -x "$uv" ] || curl -sfL https://github.com/astral-sh/uv/releases/download/$UV/uv-x86_64-unknown-linux-musl.tar.gz | tar xz -C "$B/tools"
# database
if [ ! -d "$B/pg/$T/bin" ]; then
  U=https://github.com/theseus-rs/postgresql-binaries/releases/download/$PG/postgresql-$PG-$T.tar.gz
  curl -sfL -o "$B/pg/$T.tgz" "$U"; [ "$(curl -sfL "$U.sha256" | cut -c1-64)" = "$(sha256sum "$B/pg/$T.tgz" | cut -c1-64)" ]; mkdir -p "$B/pg/$T"; tar xzf "$B/pg/$T.tgz" -C "$B/pg/$T" --strip-components=1
fi
S="$B/pg/$T"; mkdir -p "$O/pg/bin"; cp -a "$S"/{lib,share,COPYRIGHT,dependency-notices} "$O/pg/"; X=; [ "$1" = win-x64 ] && X=.exe
cp -a "$S"/bin/{postgres,initdb,pg_ctl,pg_dump,pg_restore}$X "$O/pg/bin/"; [ -z "$X" ] || { cp -a "$S"/bin/*.dll "$O/pg/bin/"; rm -f "$O"/pg/bin/{python3*,libecpg*,pkgconf*,libexslt*,libpgtypes*}.dll; }
rm -rf "$O"/pg/lib/{libLLVM*,llvmjit*,bitcode,*plpython*,*plperl*,pltcl*,Python,libsqlite3*,pgxs,pkgconfig,cmake,python*,*.a,*.lib} "$O"/pg/share/{doc,man,locale,info}
# language runtime and libraries
"$uv" python install -q --no-bin --install-dir "$B/py" "cpython-$PY-$P"; cp -a "$(ls -d "$B"/py/cpython-$PY.*-"$P" | sort -V | tail -1)" "$O/python"
L="$O/python/lib/python$PY"; [ -z "$X" ] || L="$O/python/Lib"
grep -vE '^(pytest|boto3)' "$R/backend/requirements.txt" > "$O/req.txt"; cp "$R/backend/requirements.lock" "$O/lock.txt"
[ "$1" != mac-x64 ] || sed -i "s/^cryptography==.*/cryptography==48.0.1/; /^argon2-cffi-bindings==/d" "$O/lock.txt"      # the last versions with ready files for Intel Macs
"$uv" pip install -q --python-platform $T --python-version $PY --only-binary :all: -c "$O/lock.txt" -r "$O/req.txt" --target "$L/site-packages"; rm "$O"/{req,lock}.txt
rm -rf "$L"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3} "$L"/site-packages/{pip,pip-*,bin} "$O"/python/{include,share,tcl,libs} "$O"/python/bin/{idle*,pip*,pydoc*,2to3*,*-config} "$O"/python/lib/{libtcl*,tcl*,tk*,itcl*,thread*,pkgconfig}; find "$O/python" \( -name '*.pdb' -o -name '_tkinter*' \) -delete
find "$L" -name EXTERNALLY-MANAGED -delete
find "$O/python" -xtype l -delete      # links to parts that were left out
# own program and pages
mkdir -p "$O/engine"; cp -a "$R"/backend/{app,migrations} "$O/engine/"; find "$O" -name __pycache__ -prune -exec rm -rf {} +
"$(ls -d "$B"/py/cpython-$PY.*-linux-x86_64-gnu/bin/python3 | tail -1)" -m compileall -q --invalidation-mode unchecked-hash -j 4 "$L" "$O/engine" >/dev/null || true
if [ ! -d "$B/web" ] || [ -n "${NEW_WEB:-}" ]; then rm -rf "$B/web"; mkdir -p "$B/web"; docker build -q -t portage/web:latest "$R/frontend" >/dev/null; c=$(docker create portage/web:latest); docker cp -q "$c:/app/." "$B/web"; docker rm "$c" >/dev/null; rm -rf "$B"/web/node_modules/@img "$B"/web/node_modules/sharp; fi
cp -a "$B/web" "$O/web"
du -sh "$O"/* | tr '\n' ' '; echo
