"""Drive ask_vendor.py against fake CLIs; never contact a vendor."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


SCRIPT = Path(__file__).resolve().parent / "ask_vendor.py"
FAKE = """#!{python}
import json, os, pathlib, sys, time
root = pathlib.Path({root!r})
with open(root / "calls", "a") as calls: calls.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdin.read()
for line in (root / "script").read_text().splitlines():
    if line == "HANG": time.sleep(60)
    elif line.startswith("ANSWER "): pathlib.Path(sys.argv[sys.argv.index("-o") + 1]).write_text(line[7:])
    elif line.startswith("EXIT "): sys.exit(int(line[5:]))
    else: print(line, flush=True)
"""


class AskVendorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "bin").mkdir()
        for name in ("codex", "claude"):
            path = self.root / "bin" / name
            path.write_text(FAKE.format(python=sys.executable, root=str(self.root)))
            path.chmod(0o755)
        (self.root / "brief").write_text("question")
        self.answer = self.root / "answer"

    def run_script(self, *args, **environment):
        code = (f"import sys; sys.path.insert(0, {str(SCRIPT.parent)!r}); import ask_vendor; "
                f"ask_vendor.HOLD = {str(self.root / 'hold-{}-{}')!r}; "
                f"ask_vendor.REVIEW_SLOT = {str(self.root / 'slot-{}-{}-{}')!r}; "
                "sys.exit(ask_vendor.main(sys.argv[1:]))")
        env = {**os.environ, "CODEX_SANDBOX_NETWORK_DISABLED": "",
               "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}", **environment}
        return subprocess.run([sys.executable, "-c", code, *args], capture_output=True, text=True, env=env, timeout=30)

    def fake(self, *lines):
        (self.root / "script").write_text("\n".join(
            line if isinstance(line, str) else json.dumps(line) for line in lines))

    def review(self, vendor, task, *lines, repo=None, brief="diff\n\n## Related code\n\nnone: one file\n"):
        self.fake(*lines)
        (self.root / "brief").write_text(brief)
        return self.run_script("review", vendor, task, str(repo or self.root), str(self.root / "brief"), str(self.answer))

    def ask(self, vendor, *lines, **environment):
        self.fake(*lines)
        return self.run_script("ask", vendor, str(self.root), str(self.root / "brief"), str(self.answer), **environment)

    def calls(self):
        path = self.root / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_answers_are_saved_and_calls_stay_read_only(self):
        done = self.ask("codex", {"type": "turn.started"}, "ANSWER pick A")
        self.assertEqual((done.returncode, self.answer.read_text()), (0, "pick A"))
        done = self.ask("claude", {"type": "assistant", "message": {"model": "claude-x"}},
                        {"type": "result", "is_error": False, "result": "pick B"})
        self.assertEqual((done.returncode, self.answer.read_text()), (0, "pick B"))
        self.assertIn("claude-x", done.stdout)
        codex, claude = self.calls()
        self.assertEqual(codex[codex.index("--sandbox") + 1], "read-only")
        self.assertEqual(claude[claude.index("--tools") + 1], "Read,Grep,Glob")

    def test_a_limit_stops_the_call_and_every_later_one(self):
        limits = {
            "codex": {"type": "error", "message": "exceeded retry limit, last status: 429 Too Many Requests"},
            "claude": {"type": "system", "subtype": "api_retry", "error_status": 429, "error": "rate_limit"},
        }
        for count, (vendor, event) in enumerate(limits.items(), 1):
            with self.subTest(vendor):
                started = time.monotonic()
                self.assertEqual(self.ask(vendor, event, "HANG").returncode, 75)
                self.assertLess(time.monotonic() - started, 20)
                self.assertEqual(self.ask(vendor, "ANSWER unused").returncode, 75)
                self.assertEqual(len(self.calls()), count)

    def test_the_reported_reset_time_ends_the_hold(self):
        def rejected(reset):
            return {"type": "rate_limit_event", "rate_limit_info": {
                "status": "rejected", "rateLimitType": "five_hour", "resetsAt": reset}}
        self.assertEqual(self.ask("claude", rejected(time.time() + 3), "HANG").returncode, 75)
        self.assertEqual(self.ask("claude").returncode, 75)
        time.sleep(3)
        self.assertEqual(self.ask("claude", {"type": "result", "is_error": False, "result": "back"}).returncode, 0)

    def test_clear_lifts_the_hold(self):
        self.ask("codex", {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}})
        self.assertEqual(self.ask("codex", "ANSWER x").returncode, 75)
        self.assertEqual(self.run_script("clear", "codex").returncode, 0)
        self.assertEqual(self.ask("codex", "ANSWER x").returncode, 0)

    def test_other_failures_and_mentions_of_limits_do_not_hold(self):
        done = self.ask("codex", {"type": "error", "message": "Not logged in"}, "EXIT 1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("Not logged in", done.stdout)
        self.assertEqual(self.ask("codex", {"type": "turn.completed"}).returncode, 1)
        mention = {"type": "item.completed", "item": {"type": "agent_message", "text": "429 rate limit handling"}}
        self.assertEqual(self.ask("codex", mention, "ANSWER handles 429").returncode, 0)
        allowed = {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": time.time() + 99}}
        self.assertEqual(self.ask("claude", allowed, {"type": "result", "result": "ok"}).returncode, 0)

    def test_a_task_gets_three_reviews_across_vendors_and_worktrees(self):
        repo, tree = self.root / "repo", self.root / "tree"
        for command in (["init", "-q", str(repo)],
                        ["-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                         "commit", "-q", "--allow-empty", "-m", "x"],
                        ["-C", str(repo), "worktree", "add", "-q", str(tree)]):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *command], check=True, capture_output=True)
        answered = {"type": "result", "is_error": False, "result": "fine"}
        self.assertIn("review 1 of 3", self.review("codex", "inbox-search", "ANSWER a", repo=repo).stdout)
        self.assertEqual(self.review("claude", "Inbox-Search ", answered, repo=tree).returncode, 0)
        self.assertIn("review 3 of 3", self.review("codex", "inbox-search", "ANSWER c", repo=repo).stdout)
        sent = len(self.calls())
        self.assertEqual(self.review("codex", "inbox-search", "ANSWER d", repo=repo).returncode, 76)
        self.assertEqual(self.review("claude", "inbox-search", answered, repo=tree).returncode, 76)
        self.assertEqual(len(self.calls()), sent)
        self.assertEqual(self.review("codex", "other-task", "ANSWER e", repo=repo).returncode, 0)
        self.assertEqual(self.ask("codex", "ANSWER grill").returncode, 0)

    def test_reviews_without_an_answer_are_not_counted(self):
        for _ in range(4):
            self.assertEqual(self.review("codex", "task", "EXIT 1").returncode, 1)
        self.assertIn("review 1 of 3", self.review("codex", "task", "ANSWER a").stdout)

    def test_a_review_brief_must_say_where_the_related_code_is(self):
        for brief in ("diff", "## Related code\n", "## Related code\n\n## Axes\ntext", "see Related code\ntext"):
            with self.subTest(brief):
                done = self.review("codex", "task", "ANSWER a", brief=brief)
                self.assertEqual((done.returncode, self.calls()), (2, []))
        for brief in ("## Related code\n\n- `/srv/api` on main\n", "## Related code\n### api\n`/srv/api`\n"):
            self.assertEqual(self.review("codex", "task", "ANSWER a", brief=brief).returncode, 0)
        self.assertIn("review 3 of 3", self.review("codex", "task", "ANSWER a").stdout)

    def test_a_sandbox_without_network_sends_nothing(self):
        done = self.ask("claude", "ANSWER x", CODEX_SANDBOX_NETWORK_DISABLED="1")
        self.assertEqual((done.returncode, self.calls()), (77, []))


if __name__ == "__main__":
    unittest.main()
