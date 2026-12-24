# Docker deployment

`docker-compose.yml` starts ten services: db, redis, storage, migrate (ends after its work), api, worker, worker-default, scheduler, web, proxy.

| Point | How it is done |
|---|---|
| Network | Only the proxy has a port. Database, Redis and storage sit in a network without internet. |
| Rights | Own programs run without root, without extra rights (`cap_drop: ALL`, `no-new-privileges`). |
| Health | Each service that serves requests has a health check, `--wait` waits for them. |
| Stop | Workers get 60 seconds to reach a checkpoint. |
| Logs | JSON on the standard output, at most 5 files of 10 MB for each service. |

## More speed

```bash
WORKER_REPLICAS=3 docker compose up -d --scale worker=3 --wait
```

One worker process copies one mailbox and needs about 90 MB memory. Database connections: count about 2 for each process, 300 are allowed.

## Monitoring

```bash
docker compose --profile monitoring up -d --wait
```

Grafana: http://localhost:3095, user `admin`, password `GRAFANA_PASSWORD` in `.env`. It shows speed, queue, throttling, errors and all logs. Seven alarm rules are in `infrastructure/alerts.yml`. They are visible in Prometheus. To get them by mail or chat, connect an Alertmanager or set up a contact point in Grafana. The log collector reads the Docker socket. Leave the profile off if your rules forbid that.

## Kubernetes

There are no ready Kubernetes files. The images fit: settings come only from the environment, logs go to the standard output, `api`, `web` and `worker` can run many times, no local files are kept. Rules to follow:

- `migrate` runs as a Job before each new version.
- `scheduler` runs once. A second one does no harm, a database lock protects the dispatcher.
- Use managed PostgreSQL and S3 storage through the settings above.
- Give workers `terminationGracePeriodSeconds: 60` or more.
