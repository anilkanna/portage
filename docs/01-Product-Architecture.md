# Product architecture

Portage moves mail, calendars and contacts between Google Workspace and Microsoft 365, in all four directions. It can also read IMAP servers and uploaded MBOX, EML and ZIP files.

## Parts

```mermaid
flowchart LR
  U[Browser] --> N[nginx<br/>one address, security headers]
  N --> W[web<br/>Next.js pages]
  N --> A[api<br/>FastAPI, WebSocket]
  A --> P[(PostgreSQL<br/>all state)]
  A --> R[(Redis<br/>queue, speed limits)]
  S[scheduler] --> R
  R --> D[worker-default<br/>discovery, validation, reports]
  R --> M[worker<br/>copies mailboxes]
  D --> P
  M --> P
  D --> O[(Object storage S3<br/>reports, uploads, encrypted)]
  M --> G[Google APIs]
  M --> X[Microsoft Graph]
  D --> G
  D --> X
  A -. metrics .-> Q[Prometheus, Grafana, Loki<br/>optional]
```

| Part | Task |
|---|---|
| nginx | The only door. Limits sign-ins, sets security headers. |
| web | The pages. Holds no data and no secrets. |
| api | Checks rights, stores decisions, sends live progress. Never copies mail itself. |
| scheduler, dispatcher | Decides every 5 seconds which mailbox may start. |
| worker | One process copies one kind of data of one mailbox at a time. |
| PostgreSQL | The truth: projects, mapping, one row for each item, checkpoints, errors, audit log. |
| Redis | Carries job numbers and shares the speed limits. If it is lost, no work is lost. |
| Object storage | Reports, uploaded files, logos. Encrypted before they are stored. |

## Migration data flow

```mermaid
sequenceDiagram
  participant S as Source
  participant W as Worker
  participant DB as PostgreSQL
  participant D as Destination
  W->>S: list items, page by page
  W->>DB: one row per item (pending) and the page checkpoint
  loop 20 items at a time
    W->>DB: mark as "writing" and save
    W->>S: read the item
    W->>W: convert, make a fingerprint
    W->>D: create the item with a mark
    W->>DB: store new ID and fingerprint, mark as "done"
  end
  Note over W,DB: The content stays in memory only, never on disk
```

## Worker architecture

```mermaid
flowchart TB
  T[Tick every 5 s and after every job] --> L{Database lock<br/>only one dispatcher}
  L --> B[Active runs]
  B --> C{Free places in this project?<br/>Mailbox not busy?}
  C -- yes --> Q[Queue: tenant and job number only]
  Q --> K[Worker takes the job<br/>gets a lease token]
  K --> H[Heartbeat every few seconds]
  H --> E[Job ends, tick starts the next]
  H -. silent for 90 s .-> V[Job goes back, next worker<br/>continues at the checkpoint]
```

Each write to the job checks the lease token. A worker that lost its lease cannot write any more.

## Incremental sync

```mermaid
flowchart LR
  A[First run] --> B[Marker taken before listing starts]
  B --> C[List and copy all]
  C --> D[Next run asks: what changed since the marker?]
  D --> E[New item: copy]
  D --> F[Changed: update the copy]
  D --> G[Deleted in source: only noted,<br/>the copy stays]
  D -- marker too old --> H[List everything again,<br/>known items are not copied again]
```

Gmail uses the history list, Microsoft Graph uses delta queries for each folder. Google Calendar uses sync tokens. Where no such service exists, everything is listed and compared.

## Error recovery

```mermaid
flowchart TB
  E[Request fails] --> R{Kind}
  R -- "429, 5xx, network" --> W[Wait as the provider says, slow down, try again<br/>up to 6 times]
  W -- still failing --> P[Item is planned again later, up to 5 tries]
  P -- all used up --> X[Dead letter: visible under Errors,<br/>waits for a person]
  R -- "answer lost" --> A[Look in the destination first]
  A -- found --> OK[Take over that copy]
  A -- not found --> W
  R -- "item not possible" --> F[Failed with cause and solution]
  R -- "sign-in or whole mailbox" --> J[Stop this mailbox, keep the checkpoint, tell the user]
```

No item is left out silently. Each one ends as done, skipped (with reason), failed or dead.

## Why nothing is copied twice

1. One database row per source item, unique by mailbox, kind of data and source ID.
2. The row is saved as "writing" before the destination is called.
3. Each copy carries a mark (a hidden property in Microsoft 365, the Message-ID in Gmail, the same event ID in Google Calendar).
4. After a crash or a lost answer the engine looks for the mark before it writes.
5. Two real copies of one message in the source stay two copies: a found copy that belongs to another item is not used.

## Decisions

| Decision | Reason |
|---|---|
| PostgreSQL holds the queue, Redis only carries numbers | A restart of Redis or a worker loses nothing. |
| Row level security in the database | A mistake in the program cannot show data of another tenant. |
| Official APIs only: Gmail, Calendar, People, Directory, Graph v1.0 | Exchange Web Services are being switched off by Microsoft. |
| Google admin access by delegation, Microsoft by app permissions | No administrator password is needed at any time. |
| Attendees become text in Microsoft 365 | Graph always sends invitations when attendees are set. Users would get thousands of mails. |
| Validation reads the destination again | A successful answer alone is no proof. |
