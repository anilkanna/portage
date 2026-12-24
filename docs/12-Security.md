# Security

Portage holds no certificate such as SOC 2 or ISO 27001. This page lists what is built in.

| Topic | How it works |
|---|---|
| Provider sign-ins | Only delegation, app permissions or consent. Administrator passwords are never asked for. Secrets are encrypted (Fernet: AES-128 and HMAC-SHA256), shown to nobody, and never logged. |
| User passwords | Argon2 hashes, at least 12 characters, own password at the first sign-in |
| Two-step sign-in | Authenticator app. A tenant can require it from everybody. Another administrator can switch it off for a user who lost the phone. |
| Sessions | Cookie not readable by scripts, end after 12 hours or 2 hours without use. Users see and end their sessions. |
| Wrong sign-ins | Limits for each address and account, short lock of the account |
| Tenants | Checked in the program and again in PostgreSQL (row level security). The program's database user cannot switch it off. |
| Rights | 18 rights, 4 ready roles, own roles. A user can be limited to one organization. Nobody can give rights they do not have. |
| Browser | Protection against forged requests (CSRF token), content security policy, no frames |
| Webhooks, IMAP hosts | Private and internal addresses are refused, also after a DNS change |
| Audit log | Sign-ins, changes, runs, approvals, downloads. The program cannot change or delete entries. |
| Mail content | Only in the memory of the worker during the copy. In the database: IDs, sizes, dates, fingerprints. Subject lines are not stored. |
| Stored files | Reports and uploads are encrypted before they reach the storage. Uploaded archives are deleted with their connection. |
| Assistant | Works inside the server. Claude is used only with a key **and** the consent of the tenant. Then numbers, error texts and addresses are sent, never mail content. The model used (Claude Opus 5.6) requires that Anthropic keeps requests for 30 days. |
| Containers | No root, no extra rights, database without a way to the internet |

## What was checked

- Trivy: no known high or critical hole with a fix in both images. `npm audit`: 0.
- Tests: a user of tenant A gets nothing of tenant B, neither through the interface nor directly in the database.
- Logs of a full test run hold no mail text, address, key or password.
- **Not done:** a penetration test by outside people. Do that before you offer the service to others.

## What you must do

1. HTTPS in front, `PORTAGE_COOKIE_SECURE=true`.
2. Keep `.env` readable for one user only, with a copy in a password safe.
3. Encrypt the disk of the server. The database itself is not encrypted, only secrets and files are.
4. Update the images regularly (`docker compose build --pull`).
5. Remove the access in Google and Microsoft after each project.

## Change the encryption key

Put a new key in front of the old one, separated by a comma, in `PORTAGE_SECRET_KEY`, then start again. New data uses the new key and old data stays readable. Keep the old key until all sign-ins were renewed and old reports are deleted. Create a key with:

```bash
head -c 32 /dev/urandom | base64 | tr '+/' '-_'
```

## Weak spots we know

- Scripts inside the page are allowed by the content policy (`unsafe-inline`), because Next.js needs them for static pages.
- `/api/docs` loads its viewer from cdn.jsdelivr.net.
- With the monitoring profile the log collector can read the Docker socket.
