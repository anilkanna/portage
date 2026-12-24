# Migration engineer manual

## Before you start

- Ask the customer for: list of users, sizes, shared mailboxes, delegates, special programs that send mail, access to DNS, date.
- Destination: users, licences and shared mailboxes exist.
- Read AI Assistant, Limits. Tell the customer what is not copied.

## Step by step

1. **Organizations:** create the customer.
2. **Connections:** source with Read, destination with Read and write. The page shows what the administrator must do. Test must show "Connected".
3. **Migration Projects:** direction, connections, data. Under More options: speed, folder rules, team.
4. **Discovery:** start, wait, look at errors and hints. "Deep scan" also counts duplicates and large mails of chosen mailboxes.
5. **User Mapping:** Map automatically with a domain rule (`old.com = new.com`), or import CSV or Excel (columns Source Email, Destination Email, Type, Priority, Group; there is a template). Correct every line "To correct" or exclude it. The assistant can propose waves.
6. **Pilot:** Migration Jobs, Start a run, type Pilot, choose the wave Pilot.
7. **Validation:** Validate. Then let the pilot users look at their mailbox themselves.
8. **Pre-stage or full run**, then a daily incremental run (Automation).
9. **Cutover:** see [Workflow](09-Migration-Workflow.md).
10. **Final run, final validation, reports, close.**

## Speed

- Mailboxes at the same time: begin with 10, raise to 50 when no throttling appears.
- One mailbox is copied by one worker process. `WORKER_CONCURRENCY` must be at least as high as the mailboxes you want at the same time.
- Time for one Gmail source mailbox: number of messages divided by 100, in minutes.
- The assistant calculates the project from your own measured speed as soon as three larger mailboxes are finished.

## Errors

1. Errors tab: groups show the cause and the solution.
2. Solve the cause, for example a licence.
3. Try all again. Copied items are not copied twice.
4. What cannot be moved is in the report "Failed items". Give it to the customer.

## Pause, cancel, continue

Pause waits for the present 20 items of each mailbox. Cancel keeps everything that is copied. A later run goes on from there.

## Result of the validation

| Result | Meaning |
|---|---|
| Verified | Every item was read again and is equal |
| Sample verified | All counted, a random part compared |
| Incomplete | Items failed or are still open |
| Differences | Something is missing or not equal. Open the line. |

"Extra in the destination" is mail that was there before or arrived meanwhile. "Copied with a note" lists items that changed a little, see the report "Changed properties".
