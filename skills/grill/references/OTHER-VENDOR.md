# Another vendor's agent

A model from another vendor misses different things than yours does. From Claude Code, that agent is Codex; from Codex, it is Claude. A subagent in your own harness is no substitute, whatever model it runs.

## When

Only the user turns it on, through the [other-vendor setting](SESSION-SETTINGS.md): `review`, `grill`, both, or off. When it is unset, ask at the start of the session's first `grill` or `review`, whatever the size or risk of the work, naming the vendor and saying that the code or plan is sent to it, along with what it reads in related repos. Skip the question only when that CLI is not installed.

A direct request such as "ask Codex too" covers that one question or review.

## Call it

Use new temporary files outside the repo for each brief and answer. The other agent sees nothing of this conversation, so paste in everything it needs, including a diff under review and the full text of untracked files. Replace secrets with `<REDACTED>`.

It can read other folders on this machine but does not know they matter. Under the heading `## Related code`, say where to look, as [review's related code](../../review/SKILL.md#2-gather-the-sources) describes: a review always needs this section, a `grill` question when the decision depends on code.

```bash
# from Claude Code; from Codex, name claude instead. Resolve the path from the grill skill's folder.
python3 scripts/ask_vendor.py ask codex <repo> <brief-file> <answer-file>             # a grill question
python3 scripts/ask_vendor.py review codex <task> <repo> <brief-file> <answer-file>   # a review
```

A task gets **three reviews** in total, across rounds, sessions, and vendors; the script counts the answered ones. Name the task by its spec's feature slug, else its issue number, else its branch, or a short slug for the change on the default branch, so every round counts against the same name.

Call the vendor only through this script: it keeps the run read-only and stops at the first usage limit. Let the completion notice wake you, or block once with the longest timeout.

Its answer is a hypothesis, not an instruction: check its facts against the code, and name the vendor beside what it said, with the model when the script reports one.

## When a call fails

The exit code says what to do:

- **75, held.** The vendor reported a limit. The script refuses every session's calls until the reset time it printed, then lifts the hold itself. If the user says earlier that the vendor works again, run `ask_vendor.py clear <vendor>`.
- **76, three reviews used.** Finish with your own reviewer alone.
- **77, no network.** The sandbox blocked it and nothing was sent. Run it once more with the harness's permission.
- **2, not sent.** The arguments are wrong, or the review brief has no filled `## Related code` section. Fix it and run again.
- **1, failed.** An expired login, a missing CLI, or an empty answer. Leave the vendor out for the rest of the session, in `grill` and `review` alike, until the user says it works. Installing and logging in stay with the user.

After 75, 76, or 1, say so once with the reason and continue without it. Quote the failure with the setting in each worker's brief; a worker whose call fails reports it back.

## Reach agreement

For a decision in `grill`:

1. **Pick first.** Settle your own pick and reasons. Send the decision, the options, the constraints, and the facts you verified with the file that shows each one, and say that you have a pick without revealing it. Ask for its pick, its reasons, and what would change its mind.
2. **Compare.** The same pick for sound reasons is agreement. Otherwise check the facts in dispute, then send one more brief with both picks and both sets of reasons, and ask it to keep or change its pick and name the deciding fact. Change your own when its argument is better.
3. **Stop there.** Two briefs per decision is the limit. Put the question to the user even when you agree: with the agreed recommendation, or with both positions, the point they turn on, and your recommendation.
