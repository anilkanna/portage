# Administrator manual

For the person who runs Portage and for the administrator of a tenant.

## First hour

1. Sign in with the data from `.env`, choose your own password.
2. Settings, My account: switch on two-step sign-in.
   Have a second administrator, so that one can help the other.
3. Settings, Company: name, colour, logo, support address, rule for two-step sign-in, days to keep data.
4. Settings, Users: create users.

| Role | For |
|---|---|
| Organization Admin | Everything inside the tenant |
| Migration Project Manager | Plans, approves the cutover, no user management |
| Migration Engineer | Connects, copies, validates. Cannot approve. |
| Read-only Auditor | Sees all, changes nothing |

Own roles: Settings, Roles, New role or Copy. A user who should see only one customer gets "Limited to one organization".

## Several customers

- **Tenant:** a separate company with its own users, settings and look. Settings, Platform (only the platform administrator). After creating one, choose it at the top and create its first user.
- **Organization:** a customer inside a tenant.

A plan limits the number of mailboxes that can be started. Changing it is your decision in the form. There is no connection to a payment service.

## Approve a cutover

Cutover page, Approve. Open points are shown and must be confirmed. The approval is written into the audit log with name and time. It can be withdrawn until the final run starts.

## Regular work

| When | What |
|---|---|
| Daily | Dashboard: open errors. Backup present? |
| Weekly | Connections: secrets that end soon. Notifications are also sent. |
| Monthly | Update images, look at the audit log, remove old users |
| After each project | Final reports, close the project, delete the connection, remove the access at Google and Microsoft |

## Delete data

Deleting a project removes its mapping, history, errors and reports. The audit log stays. Mail in both platforms is not touched.
