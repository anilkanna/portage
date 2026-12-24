# Entra app setup

1. Open https://entra.microsoft.com, App registrations, New registration. Name "Portage migration", accounts in this directory only.
2. Redirect address, type Web: `<PORTAGE_PUBLIC_URL>/api/oauth/microsoft/callback`
3. API permissions, Add, Microsoft Graph, **Application permissions**:

| Permission | Reason | Source | Destination |
|---|---|---|---|
| User.Read.All | List of users | needed | needed |
| Mail.Read | Read mail | needed | – |
| Mail.ReadWrite | Write mail | – | needed |
| Calendars.Read | Read calendars | needed | – |
| Calendars.ReadWrite | Write calendars | – | needed |
| Contacts.Read | Read contacts | needed | – |
| Contacts.ReadWrite | Write contacts | – | needed |
| MailboxSettings.Read | Recognise shared mailboxes and rooms | optional | optional |
| Group.Read.All, Organization.Read.All | Groups, tenant name | optional | optional |
| Reports.Read.All | Mailbox sizes | optional | optional |
| MailboxItem.Export.All | Complete copies (Microsoft to Microsoft) | optional | – |
| MailboxItem.ImportExport.All | Complete copies (Microsoft to Microsoft) | – | optional |

4. Certificates and secrets: upload a certificate (better) or create a secret with a short life.
5. Copy tenant ID, application ID and the secret **value** (not its ID) into Portage.
6. Save, then press Give admin consent.

Make a test certificate on your own computer:

```bash
openssl req -x509 -newkey rsa:3072 -nodes -keyout portage.key -out portage.crt -days 180 -subj "/CN=portage"
```

Upload `portage.crt` in Entra and paste both files in Portage. Then delete the files.

If the report names users only as codes, switch off "Display concealed user names" in the Microsoft 365 admin center, Settings, Org settings, Reports.

After the project: delete the app registration and the connection.
