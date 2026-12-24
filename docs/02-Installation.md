# Installation

## What you need

- Linux with Docker 24 or newer and Compose 2.20 or newer
- 4 processor cores, 8 GB memory and 40 GB disk for up to about 1,000 mailboxes. See [Performance](19-Performance-Results.md) for more.
- Outgoing HTTPS to `googleapis.com`, `login.microsoftonline.com`, `graph.microsoft.com` and `outlook.office365.com`

## Start

```bash
scripts/install.sh
```

The script makes a file `.env` with random secrets, builds everything, prepares the database and starts. Then open http://localhost:8095. The first sign-in is in `.env` as `ADMIN_EMAIL` and `ADMIN_PASSWORD`. You must choose your own password at once.

**Keep a copy of `.env` in a safe place.** Without `PORTAGE_SECRET_KEY` the stored sign-ins and files cannot be read by anybody.

## Settings in `.env`

| Name | Meaning |
|---|---|
| PORTAGE_PUBLIC_URL | The address users type. Also used for the consent addresses. |
| HTTP_PORT, BIND_ADDRESS | Port 8095, only on this computer (`127.0.0.1`) by default |
| PORTAGE_COOKIE_SECURE | `true` as soon as HTTPS is used |
| WORKER_CONCURRENCY, WORKER_REPLICAS | How many mailboxes are copied at the same time |
| SMTP_* | Mail server for notifications and the mail flow test |
| ANTHROPIC_API_KEY | Optional. Lets the assistant use Claude, if a tenant switches it on. |
| S3_ENDPOINT, S3_BUCKET, S3_REGION, S3_ACCESS_KEY, S3_SECRET_KEY | Other object storage instead of the one that comes with it |

After a change:

```bash
docker compose up -d --wait
```

## For real use on the internet

1. Put a proxy with a certificate in front (nginx, Caddy, a cloud load balancer). It must set `X-Forwarded-Proto` and pass WebSockets.
2. Set `PORTAGE_PUBLIC_URL=https://...` and `PORTAGE_COOKIE_SECURE=true`.
3. Switch on two-step sign-in for everybody (Settings, Company).
4. Plan a daily backup, see [Backup and recovery](14-Backup-and-Recovery.md).

## New version

```bash
scripts/backup.sh
```
```bash
scripts/install.sh
```

Running copies stop at a checkpoint and continue after the start.
