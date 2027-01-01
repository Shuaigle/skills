#!/usr/bin/env python3
"""Check the facts about a release that need no judgement. Reads GitHub through `gh`, changes nothing.

release_check.py check OWNER/REPO VERSION [--base TAG] [--candidate REF] [--milestone TITLE]
release_check.py closeout OWNER/REPO VERSION [--milestone TITLE]

`check` looks at the commits between the previous version's tag and the candidate, which defaults to
the head of the default branch on GitHub. `closeout` looks at what a shipped version left behind.

Each finding is under BLOCKED, DECIDE (the user rules), VERIFY (this script cannot tell) or PASSED.
Exit 0: nothing blocked. 1: something is blocked. 2: wrong arguments, or GitHub could not be read.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess
import sys
from urllib.parse import quote


BLOCKING = 2  # P0 to P2 hold a release; P3 moves on
VERSION = re.compile(r"(?<![\d.])v?(\d+(?:\.\d+){1,2})(?![\d.]*\d)", re.I)
RELEASED = re.compile(r"v?\d+(\.\d+){1,2}", re.I)  # a whole tag; leaves out 1.2.0-rc.1
PRIORITY = re.compile(r"(?<![A-Za-z0-9])P([0-3])(?![A-Za-z0-9])", re.I)
REFERENCE = re.compile(r"(?:https://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/|((?:[\w.-]+/)?[\w.-]+)?#)(\d+)\b")
NEEDS = re.compile(r"^[\s>*-]*Needs in production:?[\s*]*:?\s*(.+)$", re.I | re.M)
NEED = re.compile(r"([\w.-]+/[\w.-]+)\s+(v?\d+(?:\.\d+){1,2})")


class Unreadable(Exception):
    pass


class Missing(Unreadable):
    pass


def api(path):
    """Every JSON page `gh` returns for this path."""
    done = subprocess.run(["gh", "api", "--paginate", path], capture_output=True, text=True)
    if done.returncode:
        problem = (done.stderr or done.stdout).strip()
        raise (Missing if re.search(r"HTTP (404|410)", problem) else Unreadable)(f"{path}: {problem[:300]}")
    decoder, text, pages = json.JSONDecoder(), done.stdout.strip(), []
    while text:
        page, end = decoder.raw_decode(text)
        pages.append(page)
        text = text[end:].lstrip()
    return pages


def items(path, key=None):
    pages = api(path)
    found = [item for page in pages for item in (page[key] if key else page)]
    if key and len(found) != pages[0]["total_count"]:
        raise Unreadable(f"{path}: GitHub listed {len(found)} of {pages[0]['total_count']}")
    return found


def version_of(text):
    """(1, 30, 0) for "1.30.0", "v1.30" or "App v1.30.0 — title"; None when it names no version."""
    found = VERSION.search(text)
    if not found:
        return None
    parts = [int(part) for part in found[1].split(".")]
    return tuple(parts + [0] * (3 - len(parts)))


def tags_of(repo):
    """Version tags only, as {version: name}."""
    names = (tag["name"] for tag in items(f"repos/{repo}/tags?per_page=100"))
    return {version_of(name): name for name in names if RELEASED.fullmatch(name)}


def find_milestone(repo, version, title):
    found = [m for m in items(f"repos/{repo}/milestones?state=all&per_page=100")
             if (m["title"] == title if title else version_of(m["title"]) == version)]
    if title and not found:
        raise Unreadable(f"no milestone is titled {title!r}")
    if len(found) > 1:
        raise Unreadable("several milestones match, pass --milestone: " + "; ".join(m["title"] for m in found))
    return found[0] if found else None


def priority(issue):
    texts = [label["name"] for label in issue["labels"]] + [re.match(r"(?:\s*\[[^]]*\])*", issue["title"])[0]]
    found = [int(level) for text in texts for level in PRIORITY.findall(text)]
    return min(found) if found else None


def line(issue):
    level = priority(issue)
    return f"#{issue['number']} ({'no priority' if level is None else f'P{level}'}) {issue['title']}"


def check_leftovers(repo, tag, report):
    """What the version before this one left open."""
    for milestone in items(f"repos/{repo}/milestones?state=all&per_page=100"):
        if milestone["open_issues"] and version_of(milestone["title"]) == version_of(tag):
            for issue in milestone_issues(repo, milestone):
                if issue["state"] == "open":
                    report["DECIDE"].append(f"left open in {milestone['title']}: {line(issue)}")


def check_issues(issues, report):
    still_open = [issue for issue in issues if issue["state"] == "open"]
    for issue in still_open:
        level = priority(issue)
        if level is not None and level <= BLOCKING:
            report["BLOCKED"].append(f"not finished: {line(issue)}")
        else:
            report["DECIDE"].append(f"not finished: {line(issue)}")
    if len(issues) > len(still_open):
        report["PASSED"].append(f"{len(issues) - len(still_open)} of {len(issues)} issues are closed")


def references(message, repo):
    """Issue numbers of this repo that a commit message names."""
    name = repo.split("/")[1].lower()
    found = set()
    for url_repo, prefix, number in REFERENCE.findall(message):
        target = (url_repo or prefix).lower()
        if target in ("", name, repo.lower()):
            found.add(int(number))
    return found


def check_commits(repo, base, sha, issues, report):
    """Returns the issues outside the milestone whose commits are in the release."""
    pages = api(f"repos/{repo}/compare/{quote(base, safe='')}...{sha}?per_page=100")
    commits = [commit for page in pages for commit in page["commits"]]
    if len(commits) != pages[0]["total_commits"]:
        raise Unreadable(f"GitHub listed {len(commits)} of {pages[0]['total_commits']} commits since {base}")
    if pages[0]["behind_by"]:
        report["VERIFY"].append(f"the candidate lacks {pages[0]['behind_by']} commits that are in {base}")
    if not commits:
        report["BLOCKED"].append(f"no commits since {base}")
        return []
    planned, outside, matched = {issue["number"]: issue for issue in issues}, {}, 0
    for commit in commits:
        if len(commit["parents"]) > 1:
            continue
        message = commit["commit"]["message"]
        subject = f"{commit['sha'][:8]} {message.partition(chr(10))[0]}"
        named = references(message, repo)
        known = [planned[number] for number in sorted(named & planned.keys())]
        matched += bool(known)
        if known and all(issue["closed_at"] and issue["closed_at"] < commit["commit"]["committer"]["date"] for issue in known):
            report["VERIFY"].append(f"committed after its issue was closed: {subject}")
        for number in named - planned.keys() or ([] if named else [None]):
            outside.setdefault(number, []).append(subject)
    for subject in outside.pop(None, []):
        report["VERIFY"].append(f"commit names no issue: {subject}")

    def read(number):
        try:
            return api(f"repos/{repo}/issues/{number}")[0]
        except Missing:
            return None

    shipped = []
    with ThreadPoolExecutor(8) as pool:
        for number, issue in zip(sorted(outside), pool.map(read, sorted(outside))):
            about = f"{issue['state']}, {line(issue)}" if issue else f"#{number}, which does not exist"
            report["VERIFY"].append(f"outside the milestone, named by {len(outside[number])} commits: {about}")
            shipped += [issue] if issue else []
    report["PASSED"].append(f"{matched} of {len(commits)} commits since {base} name a milestone issue")
    return shipped


def check_ci(repo, sha, report):
    runs = items(f"repos/{repo}/commits/{sha}/check-runs?per_page=100", "check_runs")
    if not runs:
        if any(flow["state"] == "active" for flow in items(f"repos/{repo}/actions/workflows?per_page=100", "workflows")):
            report["BLOCKED"].append(f"CI has no result for {sha[:8]}")
        else:
            report["VERIFY"].append("this repo has no CI; look for its own test record")
        return
    green = []
    for run in runs:
        name, result = run["name"], run["conclusion"]
        if result == "success":
            green.append(name)
        elif result in ("skipped", "neutral"):
            report["VERIFY"].append(f"CI {result}: {name}")
        elif run["status"] != "completed":
            report["BLOCKED"].append(f"CI still running: {name}")
        elif never_started(repo, run):
            report["BLOCKED"].append(f"CI never started, so it tested nothing: {name}. {reason(repo, run)}".strip())
        else:
            report["BLOCKED"].append(f"CI {result}: {name} {run['html_url']}")
    if green:
        report["PASSED"].append(f"CI passed on {sha[:8]}: {', '.join(sorted(green))}")
    elif not any(finding.startswith("CI ") for finding in report["BLOCKED"]):
        report["BLOCKED"].append(f"CI ran nothing that passed on {sha[:8]}")


def never_started(repo, run):
    if (run["app"] or {}).get("slug") != "github-actions" or run["conclusion"] != "failure":
        return False
    return api(f"repos/{repo}/actions/jobs/{run['id']}")[0]["steps"] == []


def reason(repo, run):
    return " ".join(note["message"] for note in items(f"repos/{repo}/check-runs/{run['id']}/annotations"))[:300]


def check_needs(issues, report, missing="BLOCKED"):
    """`Needs in production: owner/repo 1.2.0` lines. A tag shows the version exists, not that it is live."""
    needs = {}
    for issue in issues:
        for text in NEEDS.findall(issue["body"] or ""):
            pairs = NEED.findall(text)
            if not pairs or re.search(r"[\w/]", NEED.sub("", text)):
                report["VERIFY"].append(f"#{issue['number']} needs in production, format not recognised: {text.strip()}")
            for other, wanted in pairs:
                needs.setdefault((other, wanted), []).append(issue["number"])
    for (other, wanted), numbers in sorted(needs.items()):
        who = ", ".join(f"#{number}" for number in numbers)
        if version_of(wanted) in tags_of(other):
            report["VERIFY"].append(f"{other} {wanted} is tagged; confirm it is in production ({who})")
        else:
            report[missing].append(f"{other} {wanted} is not tagged, and {who} needs it in production")


def milestone_issues(repo, milestone):
    return items(f"repos/{repo}/issues?milestone={milestone['number']}&state=all&per_page=100")


def check(args, version, report):
    tags = tags_of(args.repo)
    older = [known for known in tags if known < version]
    base = args.base or (tags[max(older)] if older else None)
    if not base:
        raise Unreadable("no earlier version tag, pass --base")
    ref = args.candidate or api(f"repos/{args.repo}")[0]["default_branch"]
    sha = api(f"repos/{args.repo}/commits/{quote(ref, safe='')}")[0]["sha"]
    milestone = find_milestone(args.repo, version, args.milestone)
    print(f"{args.repo} {args.version}: {base}..{sha[:8]} ({ref}), milestone: {milestone['title'] if milestone else 'none'}")
    if milestone and milestone["description"]:
        print(f"Its description: {milestone['description']}")
    if version in tags:
        report["VERIFY"].append(f"tag {tags[version]} already exists")
    issues = milestone_issues(args.repo, milestone) if milestone else []
    if milestone:
        check_issues(issues, report)
    else:
        report["VERIFY"].append("no milestone holds this version; its scope is the issues its commits name")
    check_leftovers(args.repo, base, report)
    shipped = check_commits(args.repo, base, sha, issues, report)
    check_ci(args.repo, sha, report)
    if milestone:
        check_needs(issues, report)
        check_needs(shipped, report, missing="VERIFY")  # a commit may only mention such an issue
    else:
        check_issues(shipped, report)
        check_needs(shipped, report)


def closeout(args, version, report):
    tags = tags_of(args.repo)
    if version in tags:
        report["PASSED"].append(f"tag {tags[version]} exists")
    else:
        report["BLOCKED"].append("no tag for this version")
    releases = items(f"repos/{args.repo}/releases?per_page=100")
    if not releases:
        report["PASSED"].append("this repo does not use GitHub Releases")
    elif any(RELEASED.fullmatch(release["tag_name"]) and version_of(release["tag_name"]) == version
             and not release["draft"] and not release["prerelease"] for release in releases):
        report["PASSED"].append("its GitHub Release exists")
    else:
        report["BLOCKED"].append("no GitHub Release, and this repo publishes them")
    milestone = find_milestone(args.repo, version, args.milestone)
    print(f"{args.repo} {args.version}, milestone: {milestone['title'] if milestone else 'none'}")
    if milestone:
        for issue in milestone_issues(args.repo, milestone):
            if issue["state"] == "open":
                report["DECIDE"].append(f"still open: {line(issue)}")
        if milestone["state"] == "open":
            report["BLOCKED"].append("the milestone is still open")
        else:
            report["PASSED"].append("the milestone is closed")
    for other in items(f"repos/{args.repo}/milestones?state=open&per_page=100"):
        if not other["open_issues"] and other["closed_issues"] and (not milestone or other["number"] != milestone["number"]):
            report["DECIDE"].append(f"another milestone is open with nothing left in it: {other['title']}")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, run in (("check", check), ("closeout", closeout)):
        command = commands.add_parser(name)
        command.set_defaults(run=run)
        command.add_argument("repo")
        command.add_argument("version")
        command.add_argument("--milestone")
        if name == "check":
            command.add_argument("--base")
            command.add_argument("--candidate")
    args = parser.parse_args(argv)
    version = version_of(args.version)
    if not RELEASED.fullmatch(args.version) or not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
        parser.error("expected OWNER/REPO and a version such as 1.30.0")
    report = {"BLOCKED": [], "DECIDE": [], "VERIFY": [], "PASSED": []}
    try:
        args.run(args, version, report)
    except (Unreadable, FileNotFoundError) as error:
        print(f"not checked: {error}", file=sys.stderr)
        return 2
    for heading, findings in report.items():
        if findings:
            print(f"\n{heading}")
            print("\n".join(f"- {finding}" for finding in findings))
    return bool(report["BLOCKED"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
