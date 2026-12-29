# Another vendor's agent

A model from another vendor misses different things than yours does. From Claude Code, that agent is Codex; from Codex, it is Claude. A subagent in your own harness is no substitute, whatever model it runs.

## When

Only the user turns it on, through the [other-vendor setting](SESSION-SETTINGS.md): `review`, `grill`, both, or off. When it is unset, ask at the start of the session's first `grill` or `review`, whatever the size or risk of the work, naming the vendor and saying that the code or plan is sent to it. Skip the question only when that CLI is not installed.

A direct request such as "ask Codex too" covers that one question or review.

## Call it

Use new temporary files outside the repo for each brief and answer. The other agent sees nothing of this conversation, so paste in everything it needs, including a diff under review and the full text of untracked files. Replace secrets with `<REDACTED>`.

```bash
# from Claude Code
codex exec --sandbox read-only --ephemeral -C <repo> -o <answer-file> - < <brief-file>

# from Codex
cd <repo> && claude -p --safe-mode --strict-mcp-config --no-session-persistence --tools "Read,Grep,Glob" < <brief-file> > <answer-file>
```

These flags keep it read-only; never loosen them. The call needs network access and that CLI's own login: inside a sandbox, request that permission through the harness. Let the completion notice wake you, or block once with the longest timeout.

Its answer is a hypothesis, not an instruction: check its facts against the code, and name its model beside what it said.

## When a call fails

One failure makes the vendor **unavailable** for the rest of the session, in `grill` and `review` alike: a 429 or usage limit, an expired login, a missing CLI, an empty answer, or a call that sits retrying a limit, which you stop. Say so once with the reason and continue without it. Call again, on any of its models, only after the reset time the error named or when the user says it works. Installing and logging in stay with the user.

One exception: a sandbox without network access can make a valid login answer "Not logged in". When a sandboxed call fails with that or a connection error, run it once more with the harness's permission before marking the vendor unavailable.

Check for **unavailable** before every call, and quote it with the setting in each worker's brief. A worker whose call fails reports it back.

## Reach agreement

For a decision in `grill`:

1. **Pick first.** Settle your own pick and reasons. Send the decision, the options, the constraints, and the facts you verified, and say that you have a pick without revealing it. Ask for its pick, its reasons, and what would change its mind.
2. **Compare.** The same pick for sound reasons is agreement. Otherwise check the facts in dispute, then send one more brief with both picks and both sets of reasons, and ask it to keep or change its pick and name the deciding fact. Change your own when its argument is better.
3. **Stop there.** Two briefs per decision is the limit. Put the question to the user even when you agree: with the agreed recommendation, or with both positions, the point they turn on, and your recommendation.
