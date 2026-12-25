# Runs inside the wine container: install, copy mail with the installed engine, open the window, uninstall.
export HOME=/tmp/h WINEDEBUG=-all WINEPREFIX=/tmp/h/.wine XDG_RUNTIME_DIR=/tmp/h DISPLAY=:9 WINEDLLOVERRIDES="mscoree=;mshtml="; mkdir -p /tmp/h; (Xvfb :9 -screen 0 1280x860x24 >/dev/null 2>&1 &); wineboot -i >/dev/null 2>&1; wineserver -w
# the PowerShell of wine is empty and says yes to every question, also to "is Portage running?"
for f in $(find $WINEPREFIX/drive_c/windows -iname powershell.exe); do mv "$f" "$f.off"; done
timeout 120 wine /d/Portage-*-Windows.exe /S >/dev/null 2>&1; echo "installer finished, code $?, ${SECONDS}s"; W=$(find $WINEPREFIX/drive_c -name Portage.exe | head -1); [ -n "$W" ] || { echo "NOT INSTALLED"; exit 1; }
echo "installed: ${W#*drive_c}"; W=$(dirname "$W"); find $WINEPREFIX/drive_c -name "Portage.lnk" | sed "s/.*drive_c/shortcut: /"
DATA="C:/users/Test User/Portage" WIN="$W/resources/parts" timeout 150 /parts/python/bin/python3 /crash.py
L=$WINEPREFIX/drive_c/users/$(id -un 2>/dev/null || echo wine)/AppData/Local/Portage/logs; [ -d "$(dirname "$(dirname "$L")")" ] || L=$(ls -d $WINEPREFIX/drive_c/users/*/AppData/Local | grep -v Public | head -1)/Portage/logs
(wine "$W/Portage.exe" --no-sandbox --disable-gpu >/tmp/app.log 2>&1 &); for i in $(seq 70); do grep -qs "ready to accept" "$L/database.log" && break; sleep .5; done; sleep 8
P=Correct-Horse-7-Battery; K="xdotool type --delay 40"; $K admin@portage.example; xdotool key Tab; $K $P; xdotool key Tab; $K $P; xdotool key Return; sleep 14      # account form
xdotool mousemove 640 360; $K admin@portage.example; xdotool key Tab; $K $P; xdotool key Return; sleep 9; import -window root /out/windows.png                         # sign-in, the picture must show the dashboard
wine taskkill /IM Portage.exe >/dev/null 2>&1; for i in $(seq 30); do ps ax -o args | grep -q "[p]ostgres.exe" || break; sleep .5; done; echo "window closed: $(tail -1 "$L/database.log" | grep -o "database system is shut down")"
wineserver -k; sleep 2; timeout 60 wine "$W/Uninstall Portage.exe" /S >/dev/null 2>&1; sleep 8; echo "files after uninstall: $(ls "$W" 2>/dev/null | wc -l)"
