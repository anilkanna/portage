#!/usr/bin/env bash
# Runs the backend tests in parallel groups. K="name" picks tests, REPEAT=10 repeats them until one fails.
# Each group has its own database and its own stand-in providers.
set -uo pipefail
cd "$(dirname "$0")/.."
I=portage/backend:latest; N=ptest$$; A=${*:-transform flows/1/3 flows/2/3 flows/3/3 recovery/1/3 recovery/2/3 recovery/3/3 api}
trap 'docker rm -f $(docker ps -aq --filter name=^$N) >/dev/null 2>&1; docker network rm $N >/dev/null 2>&1' EXIT
docker network create $N >/dev/null
docker run -d --rm --name $N-db --network $N --tmpfs /var/lib/postgresql/data -e POSTGRES_PASSWORD=x postgres:17-alpine -c fsync=off >/dev/null
docker run -d --rm --name $N-redis --network $N redis:8.8.6-alpine >/dev/null
until docker exec $N-db pg_isready -q -h 127.0.0.1; do sleep .3; done
R() { [ -n "${LOCAL:-}" ] || echo redis://$N-redis:6379/$1; }      # LOCAL=1 tests the desktop mode without Redis
env_for() { echo "-e PORTAGE_APP_DB_PASSWORD=x -e PORTAGE_REDIS_URL=$(R $1) -e PORTAGE_DATABASE_URL=postgresql+psycopg://portage_app:x@$N-db/t$1 -e PORTAGE_OWNER_DATABASE_URL=postgresql+psycopg://postgres:x@$N-db/t$1"; }
docker exec $N-db psql -qU postgres -c "create database t0" >/dev/null
docker run --rm --network $N $(env_for 0) -v "$PWD/backend:/srv:ro" $I sh -c "alembic upgrade head 2>/tmp/mig || { tail -5 /tmp/mig; exit 1; }" || exit 1
k=0; pids=()
for g in $A; do      # every group gets a copy of the prepared database
  k=$((k+1)); docker exec $N-db psql -qU postgres -c "create database t$k template t0" >/dev/null; f=${g%%/*}; shard=${g#$f}; shard=${shard#/}
  ( docker run --rm --name $N-$k --network $N $(env_for $k) -e SHARD=$shard -e K="${K:-}" -e REPEAT="${REPEAT:-1}" -v "$PWD/backend:/srv:ro" $I sh -c 'r=0; for i in $(seq $REPEAT); do python -m pytest -q --tb=short -p no:cacheprovider --durations=3 -k "$K" "$0" || { r=$?; break; }; done; exit $r' tests/test_$f.py > /tmp/$N-$k.log 2>&1; r=$?; echo "== $g (exit $r)"; tail -${LINES_OUT:-25} /tmp/$N-$k.log; rm -f /tmp/$N-$k.log; exit $r ) & pids+=($!)
done
bad=0; for p in "${pids[@]}"; do wait $p || bad=1; done; exit $bad
