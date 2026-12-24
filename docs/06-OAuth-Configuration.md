# OAuth configuration

## Authentication

```mermaid
sequenceDiagram
  participant A as Administrator
  participant P as Portage
  participant V as Google or Microsoft
  A->>P: enters app data (no password)
  P->>P: encrypts and stores
  A->>P: presses Give consent
  P-->>A: sends the browser to the provider with a one-time value
  A->>V: signs in there and agrees
  V-->>P: returns to /api/oauth/.../callback
  P->>P: checks the one-time value, the user and the time
  loop when work is done
    P->>V: signed request or secret
    V-->>P: token for about 1 hour, kept in memory only
  end
```

| Way | Used for | Stored (encrypted) |
|---|---|---|
| Google service account | All mailboxes of a domain | Private key of the service account |
| Google consent of one user | One mailbox | Client secret, refresh token |
| Microsoft with secret | All mailboxes of a tenant | Client secret |
| Microsoft with certificate (better) | All mailboxes of a tenant | Private key of the certificate |
| IMAP | Old servers, one mailbox each | App passwords |

## Redirect addresses

They must match exactly what you register:

- Google: `<PORTAGE_PUBLIC_URL>/api/oauth/google/callback`
- Microsoft: `<PORTAGE_PUBLIC_URL>/api/oauth/microsoft/callback`

`http` works only with `localhost`. Every other address needs `https`.

## Google consent of one user

1. In the Google Cloud console create an OAuth client of the type "Web application" with the redirect address above.
2. Set the consent screen to "Internal" if you own the Workspace. For "External" apps, Google wants a check of the app because Gmail scopes are restricted. In the state "Testing" the sign-in ends after 7 days.

## Renew

Connections, Renew the sign-in. The mapping and the state of all projects stay. If an access is revoked during a run, the affected mailboxes stop at a checkpoint. After the renewal press "Try all again".
