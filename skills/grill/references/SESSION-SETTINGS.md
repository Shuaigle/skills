# Session settings

Routine permissions and preferences belong to the session, not to a run, a ticket, or a skill. Ask each at most once per session.

| Setting | Settles |
|---|---|
| Commit | Every commit on the branches this session works on |
| Push | Every ordinary push of those branches to their own remote |
| Review fixes | Which findings to fix, such as "every confirmed one" |
| Finished issues | Whether to close generated spec and ticket issues once their work is done |
| Other vendor | Whether [another vendor's agent](OTHER-VENDOR.md) joins `review`, `grill`, both, or neither |
| Destination | Which repo holds the specs and tickets, when several qualify |

- **Read before asking.** An answer, an instruction such as "commit, then push", or the repo's own policy sets it, unless the user limited it to one change. Apply it and mention it in the report; do not ask again, not even as a closing question.
- **Ask together.** Settings a run needs and nobody has set go into one set of questions, before the work starts.
- **It holds** until the user changes it. A new session starts unset; write no state file.
- **Workers inherit it.** Quote the settings in the brief of every subagent or session you start. They do not ask again.

A repo rule that forbids an action still wins. No setting covers deleting files, force-pushing, changing an existing documentation record, or a decision about the work itself. Ask for those each time.
