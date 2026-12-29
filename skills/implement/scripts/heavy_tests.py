#!/usr/bin/env python3
"""Keep heavy tests until the end of a task, and run them one at a time on this machine.

heavy_tests.py run COMMAND [ARG...]   wait for this machine's turn, then run the test
heavy_tests.py hook                   PreToolUse hook: stop a heavy test started without `run`

The hook recognises UI, end-to-end, and container-backed tests by their command. It lets
through anything it does not recognise or cannot parse.
"""

import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time


SCRIPT = Path(__file__).resolve()
LOCK = f"/tmp/shuaigle-heavy-tests-{os.getuid()}.lock"
MAX_WAIT = 1800

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n\s*\2(?=\n|$)", re.S)
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{"}
PREFIXES = {"env", "nohup", "time", "command", "exec", "caffeinate", "nice", "timeout", "gtimeout", "xcrun"}
SHELLS = {"bash", "sh", "zsh"}
MANAGERS = {"npm", "pnpm", "yarn", "bun", "npx", "pnpx", "bunx", "uv", "poetry"}
MANAGER_VERBS = {"run", "run-script", "exec", "dlx", "x"}
VALUE_OPTIONS = {"--filter", "-F", "-C", "--dir", "--prefix", "--cwd", "-w", "--workspace", "-p", "--package"}
E2E_TOOLS = {"playwright": {"test"}, "cypress": {"run", "open"}, "detox": {"test"}, "maestro": {"test"}}
E2E_NAMES = {"e2e", "uitest", "uitests"}
TEST_RUNNERS = {"pytest", "vitest", "jest", "mocha"}
INTERPRETERS = {"node", "tsx", "ts-node", "deno", "python", "python3"}
GRADLE_TASK = re.compile(
    r"check|build|(?:integration|e2e|ui|connected)\w*Tests?|\w*(?:Integration|E2e|E2E|Ui|UI|Connected)\w*Tests?")
NOT_A_RUN = {"install", "report", "codegen", "lint", "typecheck", "format", "build"}
INSPECT_ONLY = {"--help", "--version", "--list", "--dry-run"}


def simple_commands(command):
    """Split shell text into the word lists it runs, without heredoc bodies."""
    text = HEREDOC.sub(r"\3", command).replace("\\\n", " ")
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    words = []
    for token in lexer:
        if token.strip(";&|()\n"):
            words.append(token)
        elif words:
            yield words
            words = []
    if words:
        yield words


def without_prefixes(words):
    while words:
        if words[0] in KEYWORDS or re.match(r"\w+=", words[0]):
            words = words[1:]
        elif os.path.basename(words[0]) in PREFIXES:
            words = words[1:]
            while words and re.match(r"-|\d+[smh]?$", words[0]):
                words = words[1:]
        else:
            break
    return words


def parts(text):
    return set(re.split(r"[^a-z0-9]+", text.lower()))


def names_heavy_test(name):
    whole = parts(name)
    if whole & E2E_NAMES:
        return True
    return "browser" in parts(os.path.basename(name)) and bool(whole & {"test", "tests", "spec"})


def package_script(name, cwd):
    try:
        return json.loads((cwd / "package.json").read_text())["scripts"].get(name)
    except (OSError, ValueError, KeyError, AttributeError):
        return None


def is_heavy(words, cwd, depth):
    tool, args = os.path.basename(words[0]), words[1:]
    if INSPECT_ONLY & set(args):
        return False
    if tool in SHELLS:
        for index, arg in enumerate(args):
            if re.fullmatch(r"-\w*c", arg):
                return index + 1 < len(args) and find_heavy(args[index + 1], cwd, depth + 1) is not None
        if "-n" in args:
            return False
        return names_heavy_test(next((arg for arg in args if not arg.startswith("-")), ""))
    if tool in MANAGERS:
        while args and (args[0].startswith("-") or args[0] in MANAGER_VERBS):
            args = args[2 if args[0] in VALUE_OPTIONS else 1:]
        if not args:
            return False
        if names_heavy_test(args[0]) and not parts(args[0]) & NOT_A_RUN:
            return True
        script = package_script(args[0], cwd)
        if script:
            return find_heavy(script, cwd, depth + 1) is not None
        return is_heavy(args, cwd, depth)
    if tool in E2E_TOOLS:
        return bool(args) and args[0] in E2E_TOOLS[tool]
    if tool in {"gradle", "gradlew"}:
        excluded = {i + 1 for i, arg in enumerate(args) if arg in {"-x", "--exclude-task"}}
        skipped = {args[i].rsplit(":", 1)[-1] for i in excluded if i < len(args)}
        tasks = {arg.rsplit(":", 1)[-1] for i, arg in enumerate(args) if i not in excluded and not arg.startswith("-")}
        if skipped & {"test", "check"}:
            tasks -= {"check", "build"}
        return any(GRADLE_TASK.fullmatch(task) for task in tasks - skipped)
    if tool == "xcodebuild":
        only = [arg for arg in args if arg.startswith("-only-testing")]
        return bool({"test", "test-without-building"} & set(args)) and (
            not only or any("uitests" in arg.lower() for arg in only))
    if tool in TEST_RUNNERS or tool in INTERPRETERS and ("--test" in args or args[:2] == ["-m", "pytest"]):
        return any(parts(arg) & E2E_NAMES or ".browser." in os.path.basename(arg)
                   for arg in args if not arg.startswith("-"))
    if tool in INTERPRETERS:
        return bool(args) and not args[0].startswith("-") and names_heavy_test(args[0])
    return "/" in words[0] and names_heavy_test(tool)


def find_heavy(command, cwd, depth=0):
    """Return the first heavy test the shell text would start, or None."""
    if depth > 5:
        return None
    for words in simple_commands(command):
        words = without_prefixes(words)
        if not words or len(words) > 1 and os.path.basename(words[1]) == SCRIPT.name:
            continue
        if words[0] == "cd" and len(words) == 2:
            cwd = cwd / os.path.expanduser(words[1])
        elif is_heavy(words, cwd, depth):
            return shlex.join(words)
    return None


def hook(event):
    tool = str(event.get("tool_name", "")).split(".")[-1].lower()
    arguments = event.get("tool_input") or {}
    command = arguments.get("command", arguments.get("cmd"))
    if tool not in {"bash", "exec_command"} or not isinstance(command, str):
        return {}
    found = find_heavy(command, Path(event.get("cwd") or "."))
    if found is None:
        return {}
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            f"Heavy test: {found}\n"
            "It waits until the whole task is done or nearly done: every ticket's code is written and at most "
            "small fixes remain. Until then run the light tests for the code you changed, and report this one as "
            "waiting.\n"
            "If that point is reached, or the user asked for this test now, start it with "
            f"`python3 {shlex.quote(str(SCRIPT))} run` in front of the test command. It waits for heavy tests "
            "from other sessions, so allow a long timeout or run it in the background.")}}


def take_turn(command):
    """Hold the machine-wide lock; the returned file must stay open while the test runs."""
    try:
        lock = os.fdopen(os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+")
    except OSError as error:
        sys.exit(f"heavy_tests: cannot take a turn ({error}); rerun with permission to write {LOCK}")
    deadline, announced = time.monotonic() + MAX_WAIT, False
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            lock.seek(0)
            holder = lock.read().strip()
            if not announced:
                print(f"heavy_tests: waiting for {holder}", file=sys.stderr, flush=True)
                announced = True
            if time.monotonic() > deadline:
                sys.exit(f"heavy_tests: still waiting after {MAX_WAIT // 60} minutes for {holder}")
            time.sleep(1)
    lock.seek(0)
    lock.truncate()
    lock.write(f"pid {os.getpid()} in {os.getcwd()}: {shlex.join(command)}")
    lock.flush()
    return lock


def booted_simulators():
    try:
        listing = subprocess.run(["xcrun", "simctl", "list", "devices", "booted"],
                                 capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return {udid: name for name, udid in re.findall(r"^\s+(.+) \(([0-9A-F-]{36})\) \(Booted\)", listing, re.M)}


def run(command):
    turn = take_turn(command)
    uses_simulator = any(os.path.basename(word) == "xcodebuild" for word in command)
    before = booted_simulators() if uses_simulator else {}
    try:
        child = subprocess.Popen(command)
    except OSError as error:
        sys.exit(f"heavy_tests: {error}")
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda received, _: child.send_signal(received))
    while True:
        try:
            code = child.wait()
            break
        except KeyboardInterrupt:
            continue
    turn.close()
    if uses_simulator:
        for udid, name in booted_simulators().items():
            if udid not in before:
                print(f"heavy_tests: {name} was booted during this run; unless something else uses it: "
                      f"xcrun simctl shutdown {udid}", file=sys.stderr)
    return code if code >= 0 else 128 - code


def main(args):
    if args == ["hook"]:
        try:
            result = hook(json.load(sys.stdin))
        except Exception:
            result = {}
        print(json.dumps(result))
        return 0
    if len(args) > 1 and args[0] == "run":
        return run(args[1:])
    print(__doc__.strip())
    return 0 if args == ["--help"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
