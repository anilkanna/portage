# Performance results

Measured on 25 December 2026 with `scripts/load.sh`.

**These numbers show what the program can do. They do not show what Google or Microsoft allow.** The other side was a stand-in server without waiting times and with its limits set 1,000 times higher. All parts, also the stand-in server, ran on one computer.

| Setting | Value |
|---|---|
| Computer | 8 cores, 31 GB memory |
| Direction | Google Workspace to Microsoft 365, mail only |
| Worker processes | 12 |
| Mail | 3 small messages of about 2 KB for each mailbox |

## Results

| Mailboxes | Messages | Discovery | Copy | Messages per second | Mailboxes per minute | Status page | Exactly once |
|---|---|---|---|---|---|---|---|
| 1 | 5 | 1.1 s | 0.6 s | too short to say | too short to say | | yes |
| 100 | 500 | 3.2 s | 8.6 s | 58 | 701 | | yes |
| 1,000 | 3,000 | 13 s | 47 s | 64 | 1,288 | 66 ms | yes |
| 5,000 | 15,000 | 70 s | 220 s | 68 | 1,360 | 142 ms | yes |
| 10,000 | 30,000 | 142 s | 445 s | 67 | 1,348 | 253 ms | yes |

The rows for 1 and 100 mailboxes were measured before the correction described below, with 5 messages for each mailbox.

After each run the test reads the destination and checks that every message is there exactly once. No job failed.

"Status page" is the usual waiting time for the progress of a project during the run.

## What was found and corrected

In the first measurement 10,000 mailboxes were only half as fast as 1,000 (564 instead of 1,206 per minute). Every job read the address list of the whole project, although only calendars need it. After the correction 5,000 mailboxes took 220 seconds instead of 374, and 10,000 took 445 instead of 1,064.

Calendar jobs still read this list, in a lighter form. The speed of large calendar projects was not measured.

## Limits in real life

- One Gmail source mailbox gives about 100 messages per minute. 12 worker processes copy 12 mailboxes at once, so about 1,200 messages per minute. For more, raise `WORKER_CONCURRENCY`.
- The processor was the limit in this test. One worker process needs about 100 MB of memory.
- A real mailbox has thousands of messages, not 3. Use the number of messages for planning, not the number of mailboxes. The assistant calculates with the speed of your own project.

## Not measured

Real Google and Microsoft accounts, large attachments at high speed, many calendars, several servers, and a run over many days.
