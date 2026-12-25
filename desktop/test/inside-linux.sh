# Runs inside the test system: start as a normal user, wait for the account form, take a picture, close, check that the database is closed.
cd ~; (Xvfb :9 -screen 0 1280x860x24 >/dev/null 2>&1 &); export DISPLAY=:9; sleep 1; "$@" --no-sandbox --disable-gpu >/tmp/app.log 2>&1 & p=$!
L=~/.local/share/Portage/logs; for i in $(seq 60); do grep -qs "ready to accept" $L/database.log && break; sleep .5; done; sleep 5
import -window root "/out/$NAME.png"; ps ax -o args | grep "^[^ ]*python3 -m app.desktop" >/dev/null && echo "$NAME: engine runs" || { echo "$NAME: ENGINE DOES NOT RUN"; tail -5 /tmp/app.log $L/*.log; }
pkill -TERM -o -f 'resources/parts|/portage --no-sandbox|/tmp/appimage' ; kill $p 2>/dev/null; for i in $(seq 40); do pgrep -x postgres >/dev/null || break; sleep .5; done
pgrep -x postgres >/dev/null && echo "$NAME: DATABASE STILL RUNS" || echo "$NAME: closed in order, $(tail -1 $L/database.log | grep -o 'database system is shut down')"
