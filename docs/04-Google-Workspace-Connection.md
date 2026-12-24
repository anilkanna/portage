# Google Workspace connection

A super administrator needs about 15 minutes. No password is given to Portage.

1. Open https://console.cloud.google.com and create a project, for example "Migration".
2. APIs and services, Library: switch on **Gmail API, Google Calendar API, People API, Admin SDK API**.
3. IAM and admin, Service accounts: create a service account. It needs no role.
4. Open it, Keys, Add key, JSON. Keep the file safe. If your organization forbids keys (rule `iam.disableServiceAccountKeyCreation`), an administrator must allow it for this project.
5. Give the service account rights for the domain, see [Domain-wide delegation](07-Domain-Wide-Delegation.md).
6. In Portage: Connections, New connection, Google Workspace. Enter the address of a super administrator and choose the file. The page shows the exact list of scopes.
7. Save and test. Each scope is tested one by one, and missing ones are named.

Use **Read** for a source. Then Portage gets no right to write there.

## Good to know

- After the entry in the admin console it can take some minutes, sometimes up to 24 hours, until it works.
- Suspended accounts are listed, but Google does not open their mailbox. Activate them for the time of the migration.
- Gmail allows about 100 full messages per minute and mailbox for reading. A mailbox with 100,000 messages therefore needs about 17 hours. More workers do not change that. Many mailboxes at the same time do.
- For a single account without a domain, use "Consent of one user".

## After the project

Remove the delegation in the admin console, delete the key and the Google Cloud project, and delete the connection in Portage.
