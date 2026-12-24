# Troubleshooting

Look first at Migration Jobs, Errors. Each entry has the answer of the platform, the cause and the solution.

| You see | Do this |
|---|---|
| Connection "not ready", missing permissions | Give the permissions, wait some minutes, press Test |
| Google: `unauthorized_client` | Client ID and scopes in the admin console, see [Delegation](07-Domain-Wide-Delegation.md). Can take up to 24 hours. |
| Microsoft: `AADSTS7000215` | Wrong secret. Copy the value, not the ID. |
| Microsoft: `AADSTS700016` | Wrong tenant or application ID |
| "A run cannot start yet" | The list below it names each point, mostly a missing destination |
| Source mailbox unavailable | Account suspended, without licence, or the app may not open it |
| Many "API throttling" entries | Normal at high speed. If it repeats, lower "Mailboxes at the same time". |
| One mailbox is very slow | Gmail allows about 100 messages per minute and mailbox. Start large ones first. |
| Attachment too large | Raise the limit in Exchange Online up to 150 MB, then try again |
| Mailbox quota exceeded | More space or licence in the destination, then try again |
| Unsupported message | The destination has no equivalent. Export this one item by hand. |
| Validation "incomplete" | Items failed or were not copied yet. Open the line. |
| Live line interrupted | Your own proxy must pass WebSockets, and `PORTAGE_PUBLIC_URL` must be the address you type |
| "Account is locked for some minutes" | Too many wrong passwords. Wait 15 minutes. |
| Waves stand still | Look whether the workers run, see below |

```bash
docker compose ps
```
```bash
docker compose logs --tail 100 worker worker-default scheduler
```

A stopped worker is no problem: after 90 seconds another one goes on at the checkpoint.

## Outlook PST files

PST cannot be read directly. Convert it first with the free program `readpst` (package `pst-utils`):

```bash
readpst -r -o out mailbox.pst
```

Pack the created mailbox files with the ending `.mbox` into a ZIP and upload it (Connections, Uploaded files).

## Password forgotten or phone lost

Another administrator opens Settings, Users, Edit: new start password, or "Switch off two-step sign-in".

If nobody can sign in any more, a person with access to the server runs this. It asks for a new start password, switches the second step off and writes an entry into the audit log:

```bash
scripts/unlock.sh you@example.com
```
