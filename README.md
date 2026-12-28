# Portage

Moves mail, calendars and contacts between Google Workspace and Microsoft 365, in all four directions, for many customers and mailboxes.

**[Download for Windows, Mac or Linux](https://github.com/anilkanna/portage/releases/latest)**

[![Donate with PayPal](https://img.shields.io/badge/Donate-PayPal-0070ba?style=for-the-badge&logo=paypal&logoColor=white)](https://paypal.me/anilkanna)

Portage is free. A donation is welcome, but never needed.

There are two versions:

- **Normal program** for one person: one file for Windows, Mac or Linux, nothing else needed. See [Desktop version](docs/22-Desktop-Version.md).
- **Server** for a team, with Docker:

```bash
scripts/install.sh
```

Then open http://localhost:8095. The first sign-in is in the file `.env` (`ADMIN_EMAIL`, `ADMIN_PASSWORD`).

**Read this first:** [Final delivery report](docs/21-Final-Delivery-Report.md) and [Known limitations](docs/20-Known-Limitations.md). The program was tested with stand-in servers that behave like Google and Microsoft. A test with real accounts is still open.

## Documents

| Start | Set up Google and Microsoft | Work | Technical |
|---|---|---|---|
| [Installation](docs/02-Installation.md) | [Google Workspace](docs/04-Google-Workspace-Connection.md) | [Workflow](docs/09-Migration-Workflow.md) | [Architecture](docs/01-Product-Architecture.md) |
| [Docker](docs/03-Docker-Deployment.md) | [Delegation](docs/07-Domain-Wide-Delegation.md) | [Administrator](docs/15-Administrator-Manual.md) | [API](docs/10-API.md) |
| [Backup](docs/14-Backup-and-Recovery.md) | [Microsoft 365](docs/05-Microsoft-365-Connection.md) | [Engineer](docs/16-Migration-Engineer-Manual.md) | [Database](docs/11-Database-Schema.md) |
| [Troubleshooting](docs/13-Troubleshooting.md) | [Entra app](docs/08-Entra-App-Setup.md) | [User](docs/17-User-Manual.md) | [Security](docs/12-Security.md) |
| [Progress and checklist](docs/18-Progress-and-Checklist.md) | [OAuth](docs/06-OAuth-Configuration.md) | | [Performance](docs/19-Performance-Results.md) |

## Folders

`desktop` window program and installers. `backend` program, engine, tests and stand-in servers. `frontend` pages and browser test. `infrastructure` nginx, monitoring. `scripts` install, backup, restore, tests. `docs` documents.

## Tests

```bash
scripts/test.sh
```
```bash
scripts/test-stack.sh up && scripts/test-browser.sh && scripts/load.sh 1 100
```
```bash
scripts/test-stack.sh down
```

The test stack is a second copy on port 8096 with stand-in servers. It never touches the real one.

## Licence

Open source under the [MIT licence](LICENSE): free to use, change and share. The installers also contain other open source programs, such as PostgreSQL, Python and Electron, which keep their own licences.
