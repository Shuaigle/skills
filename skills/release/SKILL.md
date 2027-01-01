---
name: release
description: Plan, gate, and close out one version of a repo. Use when the user wants a milestone created or filled, asks whether a version can ship or be submitted, wants its release report or steps, or says a version is live.
---

# Release

Carry one version of one repo from scope to close-out. A GitHub **milestone** is the version's issue list, and each repo has its own versions: work that another repo ships goes in that repo's milestone.

| The user | Run |
|---|---|
| Asks what goes into a version, or for a milestone | [Plan](#plan) |
| Asks whether it can ship, or for the report or the steps | [Gate](#gate) |
| Says it is live | [Close out](#close-out) |

Deploying is outside this skill. When the user says to start, follow the repo's own release documents, then come back to Close out.

**Confirm once:** Plan and Close out end in one list of every GitHub change they would make. Write nothing before the user confirms it, apply it as confirmed, then read it back.

## The repo's own rules

Locate each repo through the project's instructions or a skill that maps the user's projects. Before any branch, find the documents that govern a release here: follow the pointers in `AGENTS.md` or `CLAUDE.md`, then look for release, deploy and QA documents, release scripts, and the workflows that a tag or a GitHub Release triggers. Write down each **gate** (a condition the repo sets before a stage, such as deploy, store submission, publishing, or turning a flag on) with the file and heading that sets it, and what each tag or Release sets off.

These documents decide the stages, the steps and their order, and can add gates. They do not replace this skill's confirmation or what blocks a release. Where a repo has none, say so in the report.

## Plan

1. **Gather** every open issue that could go in: what the last version left behind, the backlog milestone, the issues without a milestone, and follow-ups that waited for an earlier version to go live.

   ```bash
   gh api --paginate 'repos/<owner>/<repo>/milestones?state=open' --jq '.[] | "\(.title): \(.open_issues) open"'
   gh api --paginate 'repos/<owner>/<repo>/issues?state=open&per_page=100' \
     --jq '.[] | select(.pull_request | not) | "#\(.number) [\(.milestone.title // "none")] \(.title)"'
   ```

2. **Choose** by the user's theme when there is one, then priority, then what another repo waits for. Read the body of every issue you put in. Propose a priority for one that has none.
3. **Order across repos.** When an issue only works once another repo's version is live, its body gets this line, which the gate reads:

   ```markdown
   **Needs in production:** <owner>/<repo> <version>
   ```

4. **Propose** the version number with its reason, the issues in, and the issues left out, each with one line of why.

Done when the milestone, read back from GitHub, holds exactly the confirmed issues.

## Gate

### 1. Pin the release

The **candidate** is the pushed commit that will ship, and the **base** is the tag of the version now live. A hotfix runs the same gate from the live version's tag, with or without a milestone. Uncommitted and unpushed work is not in the release; say so when there is some.

When the repo's documents call for a version bump or another release commit first, and it is missing, today's head is not the candidate yet. Gate it anyway, and place the long checks, such as full CI, after that commit in the steps, so they run once.

### 2. Run the script

Resolve the path from this skill's folder. It needs `gh` and only reads.

```bash
python3 scripts/release_check.py check <owner>/<repo> <version> [--base <tag>] [--candidate <ref>]
```

Take its BLOCKED findings as they are, CI aside. Settle that and every VERIFY finding yourself:

- **A commit without an issue, outside the milestone, or after its issue closed:** read it, and say whether it belongs, such as a version bump, or is unplanned work. An open issue with commits in the release may ship half-finished.
- **CI that was skipped, never started, or has no result:** read the workflow and its recent runs for what starts it, why it did not run, and when it last passed.
- **No CI, or no workflow that runs the tests:** the repo's own test record for this candidate takes its place, and clears that block. Without one, the tests are evidence you could not get.

Exit code 2 means nothing was checked; fix the cause and run it again.

### 3. Check what the script cannot

- Every gate from the repo's documents, for the stage the user is about to enter. In a long document, start from `git diff <base>..<candidate>` on that file: this version's own gates are usually there.
- What the milestone's issues still owe: their last comments often name a check put off until now.
- The tested build: the environment the repo tests on ran this same candidate.
- Every `Needs in production` version: seen live, through the repo's documented check, not inferred from a tag.
- What the diff asks of each environment: migrations and what runs them there, new settings and secrets, flags, and external consoles. Include what the last version left undone, such as a migration that has not run.
- Mixed versions: the clients already installed against the new backend, and the new client against the backend now live.

Use read-only evidence. Reading production beyond its public endpoints needs the user's word.

### 4. Review the whole release

Every version gets one review of the full diff, looking for what appears only when its issues ship together. Hold it while the milestone has an unfinished P0 to P2 issue, and report it as waiting. Follow steps 2 to 5 of [review](../review/SKILL.md), with these changes:

- The diff is `git diff <base>..<candidate>`, without the working tree. For several repos shipping together, give each diff to the same reviewer.
- The brief asks for correctness across issues: two issues changing the same state or contract, migration order, mixed versions, and half-finished work that ships switched on. Each issue had its own review.
- The [other-vendor setting](../grill/references/SESSION-SETTINGS.md) decides whether another vendor joins. Name the task `<repo>-<major>.<minor>.<patch>`, the same for every round. When the vendor is unavailable, your own reviewer is enough; the report says so.
- The findings go into the report of step 6, in place of a review report.

After fixes, pin the new candidate, rerun the script, and review only the commits that were added.

### 5. Decide

Decide for the stage the user asked about, which is production or store submission when they named none. Add one line when the repo's documents already allow an earlier stage, such as the test environment.

The release is **blocked** by any of these:

- An unfinished P0, P1 or P2 issue.
- CI that failed, is still running, never started, or has no result for the candidate.
- A required gate of the repo that failed, or whose evidence you could not get.
- A version it needs that is not in production.
- A review of the whole release that has not run, or that confirmed a finding which loses or exposes data, or breaks a main flow.

Only the user lifts a block, by name, or clears an issue by moving it to another version; the report records which. A milestone description that already allows an issue to slip is a reason to propose the move, not the decision. Propose the next version for every unfinished P3, and ask about an issue without a priority and about what the last version left open.

### 6. Report

Answer in the conversation, in the user's language, verdict first. Leave out an empty section.

```markdown
# <repo> <version>: cannot ship yet | can be deployed | can be submitted

## Blocked (n)
1. what is wrong, and what would clear it

## Your call (n)
- the choice, with your recommendation

## Could not check (n)
- the evidence missing for a gate, and who can get it; the release waits for it too

Passed: one line for everything that passed. Review: who reviewed, or why nobody did.

## Steps
1. repo · action · how to tell it worked
```

The steps come from the repos' release documents, in one order across every repo involved: what others depend on goes first, and a flag comes on last. Link the heading behind each step, and name the ones only the user can do. The repos' rollback policy decides whether rollback steps belong here.

## Close out

1. Confirm the version is live through the repo's documented check or the public store listing. The user's word is enough when neither exists.
2. Run `python3 scripts/release_check.py closeout <owner>/<repo> <version>`.
3. Propose, in the one list: the missing tag and GitHub Release, unless it would start a build or deploy, which stays with the repo's documents; every open issue, closed with the evidence that it is done, or moved to the next version; the milestone closed; the repo's own release record brought up to date; and the follow-ups in any repo that waited for this version.

Done when every item on the list is applied or declined, and a second run that could read GitHub reports only what the user declined or what stays with the repo's documents.
