# Known limitations

## The most important one

**No real Google or Microsoft account was used so far.** All tests ran against stand-in servers that were written after the official documents. Real services can behave differently. These points need a look in the first real pilot:

1. Microsoft: whether message IDs stay the same after a move (immutable IDs) in all cases
2. Microsoft: whether sent date, draft state and flags are taken over exactly as set
3. Microsoft: adding large attachments to a message that is not a draft
4. Microsoft: folder IDs in the complete copy between two tenants
5. Google: how long the delegation needs to become active, exact error texts
6. Both: real speed and real throttling

Start with 2 to 5 test mailboxes, then a pilot of 10.

## Not copied

| What | Instead |
|---|---|
| Mail rules, filters, signatures, automatic answers | The user sets them again |
| Delegates and mailbox rights | Discovery lists them, the assistant writes PowerShell commands |
| Online archive mailboxes | Separate step with Microsoft tools |
| Files in Drive and OneDrive, Teams, Chat, Tasks, Keep, Sites | Other tools |
| Groups and distribution lists as objects | Only used to translate addresses |
| PST files directly | Convert with `readpst`, see [Troubleshooting](13-Troubleshooting.md) |

## Changes by direction

| Direction | Change |
|---|---|
| Google to Microsoft 365 | Attendees become text, because Microsoft always sends invitations. One label becomes the folder, the others become categories. The mail is rebuilt, so a digital signature (S/MIME) would break; the original is attached as a file. Some rare repeat rules are not possible and are reported. |
| Microsoft 365 to Google | Files at events are left out and listed. "Tentative" and "Out of office" become "Busy". |
| Google to Google | Chats are not copied |
| Microsoft 365 to Microsoft 365 | Without the export permission the mail is rebuilt. A message without a Message-ID is always rebuilt. |

## Desktop version

- The Mac files were never started on a Mac. Only their contents were checked: chip, libraries, signatures.
- The Windows file was tested with Wine on Linux, not on a real Windows.
- The files have no paid signature. Windows and macOS warn at the first start.
- macOS 15 or newer is needed. On Intel Macs two libraries are older, because no newer ready files exist: `cryptography` 48.0.1 has three known weaknesses. Portage does not use the functions concerned. The server version and the other files have the present version.
- No automatic updates. The key for stored sign-ins lies in the data folder.

## Technical

- Gmail lets one program read about 100 messages per minute and mailbox. A mailbox with 100,000 messages needs about 17 hours.
- Largest message: 150 MB. Uploaded file: 512 MB.
- One server only was tested. Several servers need a shared PostgreSQL, Redis and S3 storage; that was not tested.
- Alarms are visible in Prometheus and Grafana. Sending them needs a target that you set up.
- The complete copy between Microsoft 365 tenants works only in the worldwide cloud, not in the clouds for authorities or China.
- The interface is in English only.
- No Kubernetes files, see [Docker deployment](03-Docker-Deployment.md).
