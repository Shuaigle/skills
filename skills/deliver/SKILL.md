---
name: deliver
description: Run one feature end to end — grill, to-spec, optional to-tickets, implement in fresh subagents, review in a fresh session, full checks once, to-docs — keeping each step's own checkpoints. With Jev on, Jev picks the optional steps.
argument-hint: "[docs] | <spec issue URL or path to resume>"
disable-model-invocation: true
---

# Deliver

Carry one feature from discussion to documented, reviewed code. This session is the **conductor**: it runs grill, to-spec, to-tickets, the full checks and to-docs itself, and hands implement and review to **fresh** workers. A fresh worker knows only its brief: no conversation context, and no account of the design beyond the spec and tickets. It works in this checkout, or this session's worktree, so its commits land on this branch, and this session writes nothing while it runs. The steps below are the fixed flow; [Jev](#route-with-jev) can shorten it.

Run each step by reading its `SKILL.md` and following it. Keep every checkpoint inside a step: grill's questions, to-spec's seam check, to-tickets' breakdown approval, review's fix selection, to-docs' one-at-a-time proposals. A session setting answers its checkpoint without a new question. Skip only a step's closing instruction to stop and point the user at the next step; continue to the next step instead.

## Start

| Argument | Run |
|---|---|
| none | New run; step 1 uses `grill` |
| `docs` | New run; step 1 uses `grill docs` |
| spec issue URL or path | Resume (see below) |

Before step 1, or before the first step of a resumed run, settle these [session settings](../grill/references/SESSION-SETTINGS.md): commit, review fixes, other vendor and, when the repo uses issues, finished issues. Keep those already set and ask for the rest together, with the available question tool.

- **Commit yes**: commit on the current branch: one implementation commit per ticket (one in total without tickets), review fixes, and documentation in its own commit.
- **Commit no**: at the first commit point, stop and report the diff. The user commits and resumes.

## Steps

1. **Grill** — [grill](../grill/SKILL.md). The user's confirmation of the summary is the gate to step 2.
2. **Spec** — [to-spec](../to-spec/SKILL.md). Keep the spec locator. The commit the spec records is the run's **fixed point**.
3. **Tickets** — decide yourself: skip when the spec is one vertical slice that fits one context; otherwise run [to-tickets](../to-tickets/SKILL.md). State the decision and its reason in one line; do not ask.
4. **Implement** — in fresh subagents. See below. Done when every ticket, or the spec when there are none, has a handoff that matches the repo; keep the handoffs for steps 5 to 7.
5. **Review** — in a fresh session, once, after all implementation. See below.
6. **Full checks** — back in this session, once, after the last review fix. See below.
7. **Docs** — run [to-docs](../to-docs/SKILL.md) with the implementation handoffs and the review fix commits since the fixed point.

## Route with Jev

When Jev's `skill` decision is on in this conversation, Jev picks which optional steps run. Spec, Implement and Full checks always run. Send each request below through [Jev's Route](../jev/SKILL.md#route), offering the steps as skill candidates with the descriptions from their `SKILL.md`.

| When | Task summary | Candidates |
|---|---|---|
| Before step 1, if the requirement is already stated and the argument is not `docs` | The requirement | `grill` |
| After step 2 | The spec | `to-tickets`, `review`, `to-docs` |

Run the selected steps and skip the rest; Jev's answer replaces step 3's own decision. State the route in one line; do not ask. When Review is skipped, the final report says the diff is unreviewed. When Grill is skipped and the requirement changes the interface, still ask grill's [UI demo](../grill/SKILL.md#ui-demo) question before step 2.

A request that fails runs every candidate step it covered, with step 3 decided as written. A resumed run sends the second request again for the steps still ahead.

Jev routes each implement subagent as it does any planned child. Leave `review`, `grill` and `tdd` out of its skill candidates: the author does not review its own code, a subagent cannot question the user, and implement already applies `tdd`.

## Implement in fresh subagents

Start one subagent per ticket in blocking order, or one for the whole spec when there are no tickets. Start the next only after the previous returns a handoff. Each brief holds:

- The target repo, the spec locator, its ticket locator, and the fixed point.
- The commit setting, quoted as the user gave it.
- The absolute path of [implement](../implement/SKILL.md)'s `SKILL.md`, resolved from this skill's directory.
- The instruction: read that file and follow it for this ticket, then return its handoff or stop report.
- The [waiting rule](#wait-for-and-continue-workers), quoted, for its own long-running commands.
- That this session runs the full checks after review, so the subagent runs focused checks only.
- After the first ticket: from the earlier handoffs, the newest reading-list entry for each file this ticket touches, the check commands that passed, and the boxes waiting for the full checks; and any answer the user gave to an earlier stop that applies here, quoted.

When a handoff arrives, check only that it matches the repo: the commits it names exist, none of its changes are left uncommitted when the run may commit, and the ticket's ticked boxes are the ones it reports. Send a mismatch back to that subagent. Reading the diff belongs to review; the next brief takes what it needs from the handoff.

A subagent that cannot proceed from the spec and ticket has found a gap in them. Handle its stop under [Ask once](#ask-once-reuse-answers); never fill the gap with your own reading of this conversation.

When the harness cannot start a subagent, run implement in this session.

## Review in a fresh session

The review session's brief holds:

- The target repo, spec and ticket locators, the fixed point, and the implementation commits.
- The checks that passed, from the implement handoffs.
- The commit, review-fixes and other-vendor settings, quoted as the user gave them.
- The absolute path of [review](../review/SKILL.md)'s `SKILL.md`, resolved from this skill's directory.
- The instruction: read that file and follow it against the fixed point, fix what the review-fixes setting selects, then stop without running to-docs.
- That this session runs the full checks after review, so the review session runs focused checks only.
- The [waiting rule](#wait-for-and-continue-workers), quoted, for its own long-running commands.

When the harness can start a session, start it with that brief and wait for it to finish. The brief names the file because a started session cannot be relied on to invoke `review` by name: its install may be older, or may restrict invocation. Otherwise stop and give the user one command block to paste into a new session, using this install's invocation syntax for `review`; continue at step 6 when the user returns.

## Full checks once

After the last review fix, or after Implement when Review is skipped, run the whole test suite, lint, and the build here. This is the run's only full pass. Then tick the acceptance boxes that waited for it, under [implement](../implement/SKILL.md#loop)'s ticking rules.

Hand a failure to a fresh subagent with the failing command, its output, the run's commits, and the commit setting. Then rerun the failed check and any other the fix could affect. The final report lists these fixes as unreviewed.

## Ask once, reuse answers

Never ask ticket by ticket.

- **Reuse**: an answer the user already gave in this conversation settles the same question on every later ticket and step. Apply it, or send it quoted to the worker that stopped, and list it in the final report.
- **Collect**: when a ticket stops on anything no earlier answer settles, run the other tickets that neither depend on it nor touch its files, then ask everything still open together. When it left uncommitted changes the next ticket would build on, ask now.
- **Always ask**: whatever no [session setting](../grill/references/SESSION-SETTINGS.md) covers, such as deleting files or changing an existing record in to-docs. An earlier answer never covers these.

## Wait for and continue workers

**Waiting rule:** let the harness's completion notice wake you. Where there is none, block once with the longest timeout the tool accepts, and again only after it expires. Every check in between resends the whole conversation.

A worker that ends without a handoff, stop report or review report, for example on a usage limit or a crash, was interrupted. Continue that same worker once it can run: it still holds what it read. Start a replacement only when it cannot be continued, and put the commits and uncommitted changes it left in the new brief.

## Resume

Write no state file. Read the spec at the given locator and infer the next step from the artifacts:

| Artifacts | Next step |
|---|---|
| No generated tickets for this spec, no commits after the fixed point | 3 |
| Tickets with unticked acceptance boxes whose command is not a full check, or implementation unfinished | 4 |
| Implementation complete, review status unknown | Ask whether review finished; then 5 or 6 |
| Documentation commit citing the implementation | Done |

When the artifacts cannot settle whether a step finished, ask the user one question.

## STOP if

- A step stops on its own STOP condition, drift check, or conflict, and [Ask once](#ask-once-reuse-answers) leaves nothing else to run. Report it in plain language; the user resumes later with the spec locator.
- The fixed point does not resolve to a commit.
