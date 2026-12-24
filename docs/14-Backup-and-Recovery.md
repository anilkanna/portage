# Backup and recovery

## Backup

```bash
scripts/backup.sh
```

Saves the database and all stored files into `backups/<date>` while everything runs. The newest 14 stay (`KEEP=30` for more). Checksums are written and the files are read once as a test.

Every night at 3 (`crontab -e`):

```
0 3 * * * /path/to/portage/scripts/backup.sh /safe/place >> /var/log/portage-backup.log 2>&1
```

Copy the folder to another computer. Keep `.env` separately: with both together, somebody can read the stored sign-ins.

## Restore

```bash
scripts/restore.sh backups/20261224-030000
```

1. Checks the checksums and asks for the word `replace`.
2. Loads the backup into a new database. The old one is renamed to `portage_old` only after that worked.
3. Brings back the files and starts everything.
4. **All runs are paused, all schedules are off, all users sign in again.**
5. All projects get a mark: the engine now looks in the destination before each item. So mail that was copied *after* the backup is found and not copied twice. This makes further runs slower but safe.

Then look at the projects and press Go on.

On a new server: copy the program, `.env` and the backup, run `scripts/install.sh`, then `scripts/restore.sh`.

## Tested

On the test stack: backup in 1 second, restore in 35 seconds, all counts equal before and after. The case "the database is older than the copies" is an automatic test for all four directions.

## What is lost if something breaks

| Broken | Lost |
|---|---|
| Worker, scheduler, Redis | Nothing. Work goes on at the last checkpoint. |
| Storage | Reports, uploads and logos since the last backup. Reports can be created again. |
| Database | Entries since the last backup. The copied mail itself is in the destination. |
| `.env` | Stored sign-ins must be entered again |
