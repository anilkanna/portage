# Development progress and feature checklist

State: 25 December 2026. "Tested" means an automatic test or a check on the running system, always against stand-in servers, **not** against real Google or Microsoft accounts.

## Phases

| Phase | State |
|---|---|
| Research of the official provider documents | done |
| Architecture, database, protection between tenants | done, tested |
| Connectors and engine, four directions | done, tested |
| Recovery: crash, lost answers, throttling | done, tested |
| API, reports, assistant, cutover | done, tested |
| Web interface | done, tested in a browser, phone size, dark colours |
| Monitoring, backup, restore | done, tested |
| Load test up to 10,000 mailboxes | done, see [results](19-Performance-Results.md) |
| Documents | done |
| Pilot with real tenants | **open**, needs access that only the owner can give |

## Checklist by module

| Module | Ready | Partly or not |
|---|---|---|
| 1 SaaS administration | Tenants, plans with mailbox limits, users, 4 roles and own roles, branding, notifications, API, webhooks | No payment service. White label covers name, logo, colour and support address, not an own domain per tenant. |
| 2 Projects | Create, copy, templates, archive, close, team, notes, history, planned start | |
| 3 Connectors | Google delegation and consent, Microsoft secret and certificate, IMAP, MBOX/EML/ZIP | PST only after conversion. No Exchange on-premises except by IMAP. |
| 4 Discovery | Users, shared, groups, rooms, sizes, deep scan, folder list, hints | Sizes need the optional report permission |
| 5 Mapping | Automatic rules, CSV, Excel, checks, bulk change, waves, priority | |
| 6 Mail | Folders, labels, attachments up to 150 MB, read state, flags, drafts, unicode, filters, duplicates | Online archives |
| 7 Calendar | Series, exceptions, all-day, time zones, private, reminders, shares | Attendees become text towards Microsoft 365. Files at events towards Google. |
| 8 Contacts | Fields, photo, groups | Unknown fields go into the notes |
| 9 Engine | Delta, checkpoints, retry, dead letters, pause, resume, cancel, speed limits, priorities | |
| 10 Live view | WebSocket with fallback, speed, time left, workers | |
| 11 Errors | 18 kinds with cause and solution, retry for one or all | |
| 12 Assistant | Built-in analysis: errors, risk, time, waves, limits, PowerShell. Claude is optional. | The Claude way was not tested with a real key |
| 13 Validation | Reads the destination again, counts, compares content | |
| 14 DNS and cutover | Reads DNS, target records, checklist, approval, mail flow test, way back | Changes no DNS, on purpose |
| 15 Reports | 15 kinds in PDF, Excel, CSV, JSON, by schedule | |
| 16 Security | Encryption, two-step sign-in, tenant protection, audit log, limits | No sign-in with company accounts (SAML, OIDC). No outside penetration test. |

## Tests

| Group | Number | Contents |
|---|---|---|
| Conversion | 33 | Mail, time zones, series, contacts, special characters |
| Whole copies | 11 | Four directions, changes between runs, 1,200 messages, empty mailbox, filters, files |
| Recovery | 24 | Lost answers, crash, double workers, lost lease, throttling, ended sign-in, older backup, double messages |
| API | 6 | Roles, tenants, two-step sign-in, whole project, reminder |
| Browser | 5 | The way from the first sign-in to the report, limited user, 16 pages in phone size |
