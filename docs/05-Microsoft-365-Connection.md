# Microsoft 365 connection

1. Register an app, see [Entra app setup](08-Entra-App-Setup.md). A Global Administrator is needed for the consent.
2. In Portage: Connections, New connection, Microsoft 365. Choose Read for a source and Read and write for a destination.
3. Enter tenant ID, application ID and the secret or certificate. Enter the end date too, then Portage reminds you.
4. Save, then press **Give admin consent** and sign in at Microsoft.
5. Press **Test**. Missing permissions are named with their reason.

## Before a migration into Microsoft 365

- The users exist and have a licence with a mailbox. A new mailbox can need some hours.
- Shared mailboxes are created as shared mailboxes. Portage does not create users or mailboxes.
- Messages above 35 MB: raise the limit of the mailbox first (`Set-Mailbox -MaxReceiveSize 150MB -MaxSendSize 150MB`).
- Security rules (Defender, retention, transport rules) stay as they are. Portage does not go around them.

## Complete copies between two Microsoft 365 tenants

With `MailboxItem.Export.All` in the source and `MailboxItem.ImportExport.All` in the destination, items are copied whole, with all properties and attendees, and without invitations. Without them mail is rebuilt from its parts. This service exists only in the worldwide Microsoft cloud.

## Limit the app to some mailboxes

By default app permissions reach every mailbox. An Exchange administrator can narrow that with "RBAC for Applications" in Exchange Online. Portage works inside whatever is allowed and reports the other mailboxes as not available.

## Limits of Microsoft

10,000 requests in 10 minutes, 4 requests at the same time and 150 MB upload in 5 minutes for each app and mailbox. Portage stays below them and follows every "wait" answer.
