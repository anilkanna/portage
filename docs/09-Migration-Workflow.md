# Migration workflow

```mermaid
flowchart LR
  A[Connect both sides] --> B[Discovery] --> C[Mapping] --> D[Pilot] --> E[Validate pilot]
  E --> F[Pre-stage or full run] --> G[Incremental runs] --> H[Approve cutover]
  H --> I[DNS administrator changes MX] --> J[Final run] --> K[Final validation] --> L[Reports, close]
```

The project page shows these steps, marks what is really done, and names the next one.

| Run | What it does |
|---|---|
| Pilot | At most 50 mailboxes. Use real but unimportant ones, and one difficult one. |
| Pre-stage | Older mail first, limited by date. Users notice nothing. |
| Full | Everything that is not copied yet. |
| Incremental | Only what is new or changed. Can repeat by itself (Automation). |
| Final | Last changes after the MX change. Needs an approved cutover and one more confirmation. |

## DNS cutover

```mermaid
sequenceDiagram
  participant E as Engineer
  participant P as Portage
  participant A as Administrator
  participant D as DNS administrator
  E->>P: enter domain, Check DNS
  P->>P: save present records for the way back
  Note over D: one day before: TTL of MX to 300 seconds
  A->>P: approve the cutover (open points are listed)
  D->>D: change MX, SPF, DKIM, autodiscover
  E->>P: Check DNS (asks Google, Cloudflare and Quad9)
  E->>P: mail flow test
  E->>P: final run, then final validation
  Note over P: Portage never changes DNS
  Note over D: Way back: the page shows the old records
```

Keep mail delivery on the old platform for at least 3 days. Late mail still arrives there, one more final run copies it.

## What happens to the content

| Direction | Mail | Calendar | Contacts |
|---|---|---|---|
| Google to Microsoft 365 | Labels become folders, further labels become categories. Read state, star, dates, attachments and headers stay. | Attendees and answers become text in the event. Series and exceptions stay. | Groups become categories, photo stays |
| Microsoft 365 to Google | Folders become labels, categories become labels. Original message byte for byte. | Attendees stay, nobody is notified. Files at events are not copied. | Folders and categories become groups |
| Google to Google | Original message byte for byte, all labels | All, nobody is notified | All |
| Microsoft 365 to Microsoft 365 | Complete copy with the export permission, else rebuilt | Same | Rebuilt from all fields |

The source is only read. Nothing is ever deleted there. When somebody deletes a mail in the source later, the copy stays.
