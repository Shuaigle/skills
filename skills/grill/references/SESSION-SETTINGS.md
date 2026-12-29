# Session settings

Routine permissions and preferences are set once for the session, not per run, ticket, or skill.

| Setting | Settles |
|---|---|
| Commit | Every commit on the branches this session works on |
| Push | Every ordinary push of those branches to their own remote |
| Review fixes | Which findings to fix, such as "every confirmed one" |
| Finished issues | Whether to close generated spec and ticket issues once their work is done |
| Other vendor | Whether [another vendor's agent](OTHER-VENDOR.md) joins `review`, `grill`, both, or neither |
| Destination | Which repo holds the specs and tickets, when several qualify |

- **Read before asking.** An answer, an instruction such as "commit, then push", or the repo's own policy sets it, unless the user limited it to one change. Apply it and mention it in the report instead of asking again, closing questions included.
- **Ask once, together.** Put the unset settings a run needs into one set of questions before the work starts.
- **It holds** until the user changes it. A new session starts unset; write no state file.
- **Workers inherit it.** Quote the settings in the brief of every subagent or session you start. A worker that cannot ask treats an unset one as no.

A repo rule that bans an action outright, such as pushing to `main`, still wins. Deleting files, force-pushing, changing an existing documentation record, and decisions about the work itself are never settings: ask each time.
