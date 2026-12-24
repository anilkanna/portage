# Domain-wide delegation

This lets the service account act for the users of the domain, limited to the listed scopes.

1. Open https://admin.google.com as super administrator.
2. Security, Access and data control, API controls, Domain-wide delegation, Manage.
3. Add new. Enter the **Client ID** of the service account (a long number, not the mail address).
4. Copy the scope list from the Portage page "New connection" (button Copy) and paste it.
5. Authorise.

| Scope | Reason | Source | Destination |
|---|---|---|---|
| admin.directory.user.readonly | List of users | needed | needed |
| admin.directory.group.readonly, admin.directory.resource.calendar.readonly | Groups and rooms | optional | optional |
| admin.reports.usage.readonly | Mailbox sizes | optional | optional |
| gmail.readonly | Read mail | needed | needed |
| gmail.modify | Write mail and labels | never | needed |
| calendar.readonly / calendar | Read / write calendars | read | write |
| contacts.readonly / contacts | Read / write contacts | read | write |

All scopes begin with `https://www.googleapis.com/auth/`. The page in Portage shows the exact current list.

| Message | Reason |
|---|---|
| unauthorized_client | The entry is missing, a scope is missing, or the change is not active yet |
| invalid_grant | The administrator address does not exist, or the clock of the server is wrong |
| access denied for the user list | The address is not an administrator |
