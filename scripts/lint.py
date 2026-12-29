#!/usr/bin/env python3
"""Check the rules that keep this repo's skills, manifests, and docs in step.

lint.py            check the working tree
lint.py --staged   check exactly what the next commit contains (pre-commit hook)
"""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote


REPO = Path(__file__).resolve().parents[1]
PERSONAL_PATH = re.compile(r"/(?:Users|home)/[A-Za-z0-9_.-]+")
LINK = re.compile(r"\]\(([^)\s]+)\)")
FENCE = re.compile(r"^(\s*)(```+|~~~+).*?^\s*\2", re.S | re.M)


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True).stdout


def anchors(text):
    found = set()
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*#*$", FENCE.sub("", text), re.M):
        slug = re.sub(r"[^\w\- ]", "", re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", heading).lower()).replace(" ", "-")
        number, name = 0, slug
        while name in found:
            number += 1
            name = f"{slug}-{number}"
        found.add(name)
    return found


def check_manifests(root):
    claude = json.loads((root / ".claude-plugin/plugin.json").read_text())
    codex = json.loads((root / ".codex-plugin/plugin.json").read_text())
    market = json.loads((root / ".claude-plugin/marketplace.json").read_text())["plugins"][0]
    for field in ("description", "keywords"):
        if not claude[field] == codex[field] == market[field]:
            yield f"{field} differs between the two plugin.json files and marketplace.json"
    if claude["version"] != codex["version"]:
        yield f"version differs: Claude {claude['version']}, Codex {codex['version']}"
    skills = {path.parent.name for path in root.glob("skills/*/SKILL.md")}
    listed = {Path(path).name for path in claude["skills"]}
    readme = set(re.findall(r"^\| \[[^]]+\]\(\./skills/([^/]+)/SKILL\.md\)", (root / "README.md").read_text(), re.M))
    for place, names in ((".claude-plugin/plugin.json skills", listed), ("README skills table", readme)):
        if names != skills:
            yield f"{place} does not match skills/: {', '.join(sorted(names ^ skills))}"
    for name in sorted(skills):
        front = (root / "skills" / name / "SKILL.md").read_text().split("---")[1]
        agent = root / "skills" / name / "agents/openai.yaml"
        if not agent.exists():
            yield f"skills/{name}/agents/openai.yaml is missing"
        elif ("disable-model-invocation: true" in front) != ("allow_implicit_invocation: false" in agent.read_text()):
            yield f"skills/{name}: SKILL.md and openai.yaml disagree on who may invoke it"


def check_text(root, files):
    for name in files:
        path = root / name
        try:
            text = path.read_text()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if PERSONAL_PATH.search(line):
                yield f"{name}:{number}: personal path"
        if path.suffix != ".md":
            continue
        for link in LINK.findall(re.sub(r"`[^`\n]*`", "", FENCE.sub("", text))):
            target, _, anchor = link.partition("#")
            if re.match(r"[a-z]+:", link):
                continue
            other = path if not target else path.parent / unquote(target)
            if not other.exists():
                yield f"{name}: broken link {link}"
            elif anchor and other.suffix == ".md" and unquote(anchor) not in anchors(other.read_text()):
                yield f"{name}: no such heading {link}"


def check_version_bump(root, changed):
    if any(name.startswith(("skills/", "hooks/")) for name in changed):
        version = json.loads((root / ".claude-plugin/plugin.json").read_text())["version"]
        if version == json.loads(git("show", "HEAD:.claude-plugin/plugin.json"))["version"]:
            yield f"skills or hooks changed but the version is still {version}"


def lint(root, files, changed):
    return [*check_manifests(root), *check_text(root, files), *check_version_bump(root, changed)]


def main(args):
    if args == ["--staged"]:
        with tempfile.TemporaryDirectory() as temp:
            git("checkout-index", "--all", f"--prefix={temp}/")
            root = Path(temp)
            problems = lint(root, git("ls-files", "-z").split("\0")[:-1],
                            git("diff", "--cached", "--name-only", "-z", "HEAD").split("\0")[:-1])
            if shutil.which("claude"):
                done = subprocess.run(["claude", "plugin", "validate", temp, "--strict"], capture_output=True, text=True)
                if done.returncode:
                    problems.append((done.stdout + done.stderr).strip())
    elif not args:
        new = git("ls-files", "-z", "--others", "--exclude-standard").split("\0")[:-1]
        files = git("ls-files", "-z").split("\0")[:-1] + new
        problems = lint(REPO, files, git("diff", "--name-only", "-z", "HEAD").split("\0")[:-1] + new)
    else:
        print(__doc__.strip())
        return 0 if args == ["--help"] else 2
    print("\n".join(problems) or "lint: ok")
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
