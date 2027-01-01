#!/usr/bin/env python3
"""Ask another vendor's CLI one read-only question, and stop asking once it reports a limit.

ask_vendor.py ask codex|claude REPO BRIEF_FILE ANSWER_FILE
ask_vendor.py review codex|claude TASK REPO BRIEF_FILE ANSWER_FILE
ask_vendor.py clear codex|claude      drop the hold after the user says the vendor works again

`review` answers at most three times per task and repo, across vendors and sessions. Its brief must
say where the code around the diff lives, under a `## Related code` heading, or `none` and why.

Exit 0: answered. 1: failed. 2: wrong arguments or brief. 75: held by a usage limit. 76: the task has had its three reviews.
77: this sandbox has no network. Nothing is sent on 2, 76 or 77, or while a hold lasts.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time


TIMEOUT = 1200
DEFAULT_HOLD = 5 * 3600
HOLD = "/tmp/shuaigle-{}-limit-{}.json"
REVIEWS_PER_TASK = 3
REVIEW_SLOT = "/tmp/shuaigle-review-{}-{}-{}"
LIMIT = re.compile(r"\b429\b|usage limit|rate.?limit|too many requests|hit your\b.*\blimit|quota", re.I)
RELATED_CODE = re.compile(r"^#+ *related code\b.*\n\s*(?!##? )\S", re.I | re.M)
VENDORS = {
    "codex": ["codex", "exec", "--json", "--sandbox", "read-only", "--ephemeral"],
    "claude": ["claude", "-p", "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
               "--tools", "Read,Grep,Glob", "--output-format", "stream-json", "--verbose"],
}


class Call:
    """What one vendor run has reported so far."""

    def __init__(self):
        self.answer = self.error = self.model = self.reset = None
        self.limited = False

    def fail(self, message):
        self.error = str(message)
        self.limited = self.limited or bool(LIMIT.search(self.error))

    def read(self, event):
        kind = event.get("type")
        if kind == "error":
            self.fail(event.get("message"))
        elif kind == "turn.failed":
            self.fail((event.get("error") or {}).get("message"))
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            if info.get("status") == "rejected" and not info.get("isUsingOverage"):
                self.limited, self.reset = True, info.get("resetsAt")
                self.error = self.error or f"{info.get('rateLimitType')} limit reached"
        elif kind == "system" and event.get("subtype") == "api_retry" and event.get("error_status") == 429:
            self.limited, self.error = True, "429 rate limit"
        elif kind == "assistant":
            self.model = (event.get("message") or {}).get("model") or self.model
        elif kind == "result":
            if event.get("is_error"):
                self.fail(event.get("result"))
            else:
                self.answer = event.get("result")


def hold_path(vendor):
    return Path(HOLD.format(vendor, os.getuid()))


def held(vendor):
    path = hold_path(vendor)
    try:
        if path.is_symlink() or path.stat().st_uid != os.getuid():
            return None
        hold = json.loads(path.read_text())
        return hold if hold["until"] > time.time() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def describe(hold):
    until = time.strftime("%Y-%m-%d %H:%M", time.localtime(hold["until"]))
    known = "" if hold["known"] else " (no reset time was given; this is a five-hour pause)"
    return f"held until {until}{known}: {hold['reason']}"


def set_hold(vendor, call):
    known = isinstance(call.reset, (int, float)) and call.reset > time.time()
    hold = {"until": call.reset if known else time.time() + DEFAULT_HOLD, "known": known, "reason": call.error}
    path = hold_path(vendor)
    try:
        path.unlink(missing_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            json.dump(hold, file)
    except OSError as error:
        print(f"ask_vendor: could not save the hold ({error}); do not call {vendor} again", file=sys.stderr)
    return hold


def ask(vendor, repo, brief, answer):
    hold = held(vendor)
    if hold:
        print(f"{vendor} {describe(hold)}")
        return 75
    if os.environ.get("CODEX_SANDBOX_NETWORK_DISABLED") == "1":
        print("This sandbox has no network. Run the same command again with the harness's network permission.")
        return 77
    command, answer = list(VENDORS[vendor]), Path(answer).resolve()
    if vendor == "codex":
        command += ["-C", str(Path(repo).resolve()), "-o", str(answer), "-"]
    answer.write_text("")
    call, noise = Call(), []
    with open(brief) as stdin:
        try:
            child = subprocess.Popen(command, cwd=repo, stdin=stdin, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
        except FileNotFoundError:
            print(f"{vendor} failed: its CLI is not installed")
            return 1

    def stop(*_):
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def interrupted(number, _):
        stop()
        sys.exit(128 + number)

    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number, interrupted)
    expired = threading.Event()
    timer = threading.Timer(TIMEOUT, lambda: (expired.set(), stop()))
    timer.start()
    for line in child.stdout:
        try:
            event = json.loads(line)
        except ValueError:
            noise = [*noise, line.strip()][-5:]
            continue
        if isinstance(event, dict):
            call.read(event)
        if call.limited:
            stop()
            break
    code = child.wait()
    timer.cancel()
    if call.limited:
        print(f"{vendor} {describe(set_hold(vendor, call))}")
        return 75
    if vendor == "claude" and call.answer:
        answer.write_text(call.answer)
    if code == 0 and answer.read_text().strip():
        print(f"{vendor} answered{f' ({call.model})' if call.model else ''}: {answer}")
        return 0
    reason = f"no answer after {TIMEOUT // 60} minutes" if expired.is_set() else call.error or " | ".join(noise)
    print(f"{vendor} failed: {reason or 'empty answer'}")
    return 1


def take_review_slot(task, repo):
    """Claim one of the task's reviews as (number, file), or None when all are used."""
    shared = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True).stdout.strip()
    identity = f"{shared or Path(repo).resolve()}\n{' '.join(task.casefold().split())}"
    key = hashlib.sha256(identity.encode()).hexdigest()[:16]
    for number in range(1, REVIEWS_PER_TASK + 1):
        slot = Path(REVIEW_SLOT.format(os.getuid(), key, number))
        try:
            os.close(os.open(slot, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            return number, slot
        except FileExistsError:
            continue
    return None


def review(vendor, task, repo, brief, answer):
    if not RELATED_CODE.search(Path(brief).read_text()):
        print("The brief does not say where the code around the diff lives, such as the other side of an API. "
              "Add it under `## Related code`, or write `none` and why.")
        return 2
    claimed = take_review_slot(task, repo)
    if claimed is None:
        print(f"{task}: another vendor has already reviewed this task {REVIEWS_PER_TASK} times")
        return 76
    number, slot = claimed
    code = None
    try:
        code = ask(vendor, repo, brief, answer)
    finally:
        if code != 0:
            slot.unlink(missing_ok=True)
    if code == 0:
        print(f"review {number} of {REVIEWS_PER_TASK} for {task}")
    return code


def main(args):
    if len(args) == 5 and args[0] == "ask" and args[1] in VENDORS:
        return ask(*args[1:])
    if len(args) == 6 and args[0] == "review" and args[1] in VENDORS and args[2].strip():
        return review(*args[1:])
    if len(args) == 2 and args[0] == "clear" and args[1] in VENDORS:
        hold_path(args[1]).unlink(missing_ok=True)
        return 0
    print(__doc__.strip())
    return 0 if args == ["--help"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
