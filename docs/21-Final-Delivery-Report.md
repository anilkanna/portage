# Final delivery report

Portage, 25 December 2026

## In short

The platform is built and runs. All four directions, recovery, validation, reports, backup and the interface work **against stand-in servers** that follow the official Google and Microsoft documents. **It has not been used with a real Google or Microsoft account yet**, because that needs an administrator who gives access. So it is ready for a pilot, not yet for paying customers.

## 1. Completed modules

All 16 modules are there. What is only partly covered is named in the [checklist](18-Progress-and-Checklist.md): payment, PST files, online archives, sign-in with company accounts, attendees towards Microsoft 365.

## 2. Supported migrations

| From | To | Data |
|---|---|---|
| Google Workspace | Microsoft 365 | mail, calendar, contacts |
| Microsoft 365 | Google Workspace | mail, calendar, contacts |
| Google Workspace | Google Workspace | mail, calendar, contacts |
| Microsoft 365 | Microsoft 365 | mail, calendar, contacts, complete copies with the export permission |
| IMAP server, MBOX, EML, ZIP | both | mail |

## 3. API integrations

Google: Gmail, Calendar, People, Admin Directory, Admin Reports. Microsoft: Graph v1.0 with delta queries, upload sessions, mailbox import and export. Optional: Claude for the assistant. DNS by normal queries. Only documented functions are used.

## 4. Tested workflows

| Test | Result |
|---|---|
| Conversion, whole copies, recovery, API | 74 of 74 passed |
| Browser (before the last small speed correction in the engine): first sign-in, connections, project, discovery, mapping, run, live view, errors, validation, report, assistant, cutover, automation, limited user, 16 pages in phone size | 5 of 5 passed, no error in the browser |
| Lost answers with double messages and messages without ID | 48 of 48 repeats passed |
| Backup and restore on the running system | all counts equal |
| IMAP | only the refused connection and the conversion. No copy from a real IMAP server. |

### Errors the tests found, all corrected

1. **Double messages:** between two Microsoft tenants, a message without a Message-ID could be written two or three times when answers got lost.
2. **Lost double copies:** two real copies of one message could be taken for one after an interruption.
3. **Live view:** was refused behind the proxy.
4. **Restore:** an older backup would have copied newer mail again.
5. **Slow large projects:** 10,000 mailboxes took 1,064 seconds, now 445.
6. **Sign-in form:** could have put the password into the address line if someone was faster than the page.

## 5. Security

Details in [Security](12-Security.md). Secrets encrypted, tenants separated in the database, two-step sign-in, unchangeable audit log, no mail content in the database or in logs. Scans of both images: no known high or critical hole with a fix. **Open:** a penetration test by outside people. No certificate (SOC 2, ISO 27001) exists.

## 6. Performance

Measured on one computer with 8 cores, with stand-in servers on the same computer, 12 worker processes. Details in [Performance](19-Performance-Results.md).

| Mailboxes | Messages | Discovery | Copy | Messages per second | Mailboxes per minute | Status page | Exactly once |
|---|---|---|---|---|---|---|---|
| 1 | 5 | 1.1 s | 0.6 s | too short to say | too short to say | | yes |
| 100 | 500 | 3.2 s | 8.6 s | 58 | 701 | | yes |
| 1,000 | 3,000 | 13 s | 47 s | 64 | 1,288 | 66 ms | yes |
| 5,000 | 15,000 | 70 s | 220 s | 68 | 1,360 | 142 ms | yes |
| 10,000 | 30,000 | 142 s | 445 s | 67 | 1,348 | 253 ms | yes |

This shows what the program itself can do. In reality Google and Microsoft set the speed: about 100 messages per minute for each Gmail source mailbox.

## 7. Known limitations

See [Known limitations](20-Known-Limitations.md).

## 8. Outstanding

| Point | Who |
|---|---|
| Pilot with real test accounts, 2 to 5 mailboxes in each direction | Owner gives access, see the connection documents |
| Address with HTTPS, mail server | Owner |
| Outside penetration test before offering it to others | Owner |
| Payment service, terms, privacy contract with customers | Owner decides |
| Google check of the app, only if "Consent of one user" is offered to outside users | Owner |
| Target for alarms | Owner |

## 9. Deployment

One command, `scripts/install.sh`. It runs at http://localhost:8095, reachable only from this computer. See [Installation](02-Installation.md).

## 10. Is it ready for production?

| Use | Answer |
|---|---|
| Show it, learn it, test it | **Yes** |
| Pilot with real test mailboxes | **Yes.** The source is only read, nothing is deleted there. |
| Real customers | **Not yet.** First the pilot with real accounts, then HTTPS, then the outside security test. |
