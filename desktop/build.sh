#!/usr/bin/env bash
# Builds the installers into desktop/dist:  desktop/build.sh [linux] [win] [mac]      (needs Docker, about 5 minutes the first time)
set -euo pipefail
R="$(cd "$(dirname "$0")/.." && pwd)"; B="$HOME/.cache/portage-desktop"; E=45.8.2; W=${*:-linux win mac}; V=$(sed -n 's/.*"version": "\(.*\)".*/\1/p' "$R/desktop/app/package.json"); D="$R/desktop/dist"; mkdir -p "$D" "$B"/{builder,electron,eb,out}
cd "$B/builder"; [ -d node_modules/electron-builder ] || { [ -f package.json ] || npm init -y >/dev/null; npm i --silent --no-audit --no-fund electron-builder@26.18.0 @electron/packager@20.3.1; }
z() { [ -f "$B/electron/electron-v$E-$1.zip" ] || { U=https://github.com/electron/electron/releases/download/v$E; curl -sfL $U/SHASUMS256.txt -o "$B/electron/SHASUMS256.txt"; curl -sfL -o "$B/electron/electron-v$E-$1.zip" $U/electron-v$E-$1.zip; (cd "$B/electron"; grep "electron-v$E-$1.zip$" SHASUMS256.txt | sha256sum -c --quiet); }; }
box() { docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp/h -e ELECTRON_BUILDER_CACHE=/cache/eb -e CSC_IDENTITY_AUTO_DISCOVERY=false -v "$B:/cache" -v "$R/desktop:/src:ro" -v "$B/out:/out" -w /cache/builder electronuserland/builder:wine sh -c "mkdir -p /tmp/h; $1"; }
eb() { rm -rf "$B/out/$1"; mkdir -p "$B/out/$1"; box "sed 's#\"/out\"#\"/out/$1\"#' /src/builder.json > /tmp/b.json && node_modules/.bin/electron-builder --$1 ${TARGETS:-} --x64 --config /tmp/b.json --projectDir /cache/builder"; mv "$B/out/$1"/Portage-*.{exe,deb,rpm,AppImage} "$D/" 2>/dev/null || true; }
one_mac() {      # Apple allows its own tools only on a Mac. The program is put together here and gets a local signature without an Apple account.
  local a=$1 o="$B/out/mac-$1"; rm -rf "$o"; mkdir -p "$o"
  box "node -e \"import('@electron/packager').then(m=>m.packager({dir:'/src/app',name:'Portage',platform:'darwin',arch:'$a',electronVersion:'$E',electronZipDir:'/cache/electron',out:'/out/mac-$a',asar:true,appBundleId:'com.portage.desktop',icon:'/cache/icon.icns',extraResource:[],extendInfo:{LSMinimumSystemVersion:'15.0'},appCategoryType:'public.app-category.business',quiet:true}))\""
  local app; app=$(ls -d "$o"/*/Portage.app); cp -a "$B/parts/mac-$a" "$app/Contents/Resources/parts"
  "$B"/tools/apple-codesign*/rcodesign sign "$app" >"$o/sign.log" 2>&1 || { tail -5 "$o/sign.log"; return 1; }
  mkdir "$o/dmg"; mv "$app" "$o/dmg/"; ln -s /Applications "$o/dmg/Applications"; local n=Intel; [ "$a" = x64 ] || n=AppleSilicon; local f=Portage-$V-Mac-$n.dmg
  python3 "$R/desktop/test/mac-check.py" "$o/dmg/Portage.app" "$a"
  docker run --rm --network none -v "$o:/o" -v "$D:/d" portage/dmg sh -c "xorrisofs -quiet -D -l -V Portage -no-pad -r -dir-mode 0755 -o /tmp/x.iso /o/dmg && dmg dmg /tmp/x.iso /d/$f >/dev/null && chown $(id -u):$(id -g) /d/$f"
}
case " $W " in *" mac "*) docker build -q -t portage/dmg - >/dev/null <<'F'
FROM debian:13-slim AS b
RUN apt-get update -q && apt-get install -yq --no-install-recommends git ca-certificates cmake make gcc g++ libc6-dev zlib1g-dev libbz2-dev liblzma-dev libssl-dev && git clone -q --depth 1 https://github.com/mozilla/libdmg-hfsplus /s && cmake -S /s -B /b -DCMAKE_BUILD_TYPE=Release && make -C /b -j4 dmg-bin
FROM debian:13-slim
RUN apt-get update -q && apt-get install -yq --no-install-recommends xorriso zlib1g libbz2-1.0 liblzma5 libssl3t64 && rm -rf /var/lib/apt/lists/*
COPY --from=b /b/dmg/dmg /usr/local/bin/dmg
F
esac
p=(); for w in $W; do case $w in linux) z linux-x64; "$R/desktop/collect.sh" linux-x64;; win) z win32-x64; "$R/desktop/collect.sh" win-x64;; mac) for a in x64 arm64; do z darwin-$a; "$R/desktop/collect.sh" mac-$a; done;; esac; done
"$B/parts/linux-x64/python/bin/python3" -c "import sys;from PIL import Image;Image.open(sys.argv[1]).save(sys.argv[2])" "$R/desktop/app/icon.png" "$B/icon.icns"
for w in $W; do case $w in linux) eb linux & p+=($!);; win) eb win & p+=($!);; mac) one_mac x64 & p+=($!); one_mac arm64 & p+=($!);; esac; done
for x in "${p[@]}"; do wait "$x"; done; cd "$D"; sha256sum Portage-*.* > SHA256SUMS.txt; ls -lh
