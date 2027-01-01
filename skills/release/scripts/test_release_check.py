#!/usr/bin/env python3
"""Runs release_check.py's commands against a made-up GitHub."""

import contextlib
import io
import sys
from pathlib import Path
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_check  # noqa: E402

SHA = "c" * 40


def issue(number, title, state="closed", labels=(), body=""):
    return {"number": number, "title": title, "state": state, "labels": [{"name": name} for name in labels], "body": body,
            "closed_at": None if state == "open" else "2027-01-02T00:00:00Z"}


def commit(sha, message, parents=1, date="2027-01-01T00:00:00Z"):
    return {"sha": sha * 40, "parents": [{}] * parents, "commit": {"message": message, "committer": {"date": date}}}


def run(name, conclusion="success", status="completed", app="github-actions", number=7):
    return {"id": number, "name": name, "conclusion": conclusion, "status": status, "html_url": "https://ci", "app": app and {"slug": app}}


class ReleaseCheck(unittest.TestCase):
    def setUp(self):
        self.issues = [issue(1, "[P2] Done")]
        self.commits = [commit("a", "Add it (#1)")]
        self.runs = [run("Tests")]
        self.steps = [{"name": "checkout"}]
        self.workflows = [{"state": "active"}]
        self.releases = [{"tag_name": "1.2.0", "draft": False, "prerelease": False}]
        self.tags = {"o/app": ["1.2.0", "1.10.0", "1.9.0", "screener-2026-07-13"], "o/api": ["v2.0.0"]}
        self.milestones = [{"number": 3, "title": "app 1.11.0", "state": "open", "open_issues": 0, "closed_issues": 1,
                            "description": "Ships the thing"}]
        self.earlier = []
        self.elsewhere = {9: issue(9, "[P1] Elsewhere", "open")}
        self.total = self.run_total = None
        self.asked = []

    def api(self, path):
        self.asked.append(path)
        repo = "/".join(path.split("/")[1:3])
        rest = path[len(f"repos/{repo}"):].split("?")[0]
        if rest == "":
            return [{"default_branch": "main"}]
        if rest == "/tags":
            return [[{"name": name} for name in self.tags[repo]]]
        if rest == "/milestones":
            return [[m for m in self.milestones if "state=all" in path or m["state"] == "open"]]
        if rest == "/issues":
            return [self.issues if "milestone=3&" in path else self.earlier]
        if rest.startswith("/issues/"):
            number = int(rest.rsplit("/", 1)[1])
            if number in self.elsewhere:
                return [self.elsewhere[number]]
            raise release_check.Missing("HTTP 404")
        if rest.startswith("/compare/"):
            total = len(self.commits) if self.total is None else self.total
            return [{"commits": self.commits, "total_commits": total, "behind_by": 0}]
        if rest.endswith("/check-runs"):
            return [{"check_runs": self.runs, "total_count": len(self.runs) if self.run_total is None else self.run_total}]
        if rest == "/actions/workflows":
            return [{"workflows": self.workflows, "total_count": len(self.workflows)}]
        if rest.startswith("/actions/jobs/"):
            return [{"steps": self.steps}]
        if rest.endswith("/annotations"):
            return [[{"message": "The job was not started because of billing."}]]
        if rest == "/releases":
            return [self.releases]
        if rest.startswith("/commits/"):
            return [{"sha": SHA}]
        raise AssertionError(path)

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(release_check, "api", self.api), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = release_check.main(list(args))
        sections, heading = {}, None
        for text in out.getvalue().splitlines():
            if text in ("BLOCKED", "DECIDE", "VERIFY", "PASSED"):
                heading = text
            elif text.startswith("- "):
                sections.setdefault(heading, []).append(text[2:])
        return code, sections, out.getvalue() + err.getvalue()

    def check(self, *more):
        return self.call("check", "o/app", "1.11.0", *more)

    def test_clean_release_passes_against_the_highest_earlier_tag(self):
        code, sections, text = self.check()
        self.assertEqual((code, set(sections)), (0, {"PASSED"}), text)
        self.assertIn("1.10.0..cccccccc", text)
        self.assertIn("Ships the thing", text)

    def test_what_the_last_version_left_open(self):
        self.earlier = [issue(6, "[P1] Rotate", "open"), issue(7, "Done")]
        self.milestones.append({"number": 2, "title": "app 1.10.0", "state": "open", "open_issues": 1, "closed_issues": 1, "description": ""})
        code, sections, _ = self.check()
        self.assertEqual((code, sections["DECIDE"]), (0, ["left open in app 1.10.0: #6 (P1) [P1] Rotate"]))

    def test_work_added_after_its_issue_closed(self):
        self.commits = [commit("a", "Add it (#1)"), commit("b", "More (#1)", date="2027-01-03T00:00:00Z")]
        self.assertEqual(self.check()[1]["VERIFY"], ["committed after its issue was closed: bbbbbbbb More (#1)"])

    def test_p0_to_p2_block_and_the_rest_is_for_the_user(self):
        self.issues = [issue(1, "[P2] A", "open"), issue(2, "B", "open", ["P0-urgent"]), issue(3, "C", "open", ["priority-p1"]),
                       issue(4, "[P3] D", "open"), issue(5, "E [P1]", "open", ["v1.0.1"]), issue(6, "[UI] [P1] F", "open")]
        code, sections, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual([text.split("#")[1][0] for text in sections["BLOCKED"]], ["1", "2", "3", "6"])
        self.assertEqual([text.split("#")[1][0] for text in sections["DECIDE"]], ["4", "5"])

    def test_commits_outside_the_milestone_are_listed(self):
        self.commits = [commit("a", "One (#1)"), commit("b", "Two #1 and #9"), commit("7", "Typo #404"), commit("8", ""), commit("d", "See other/repo#1 and repo#1"),
                        commit("e", "Merge", parents=2), commit("f", "Three https://github.com/o/app/issues/1"), commit("9", "Four app#1")]
        _, sections, text = self.check()
        self.assertEqual(sections["VERIFY"], ["commit names no issue: 88888888 ",
                                              "commit names no issue: dddddddd See other/repo#1 and repo#1",
                                              "outside the milestone, named by 1 commits: open, #9 (P1) [P1] Elsewhere",
                                              "outside the milestone, named by 1 commits: #404, which does not exist"], text)
        self.assertIn("4 of 8 commits since 1.10.0 name a milestone issue", sections["PASSED"])

    def test_an_unreadable_issue_is_an_error(self):
        self.commits = [commit("b", "Two #9")]
        self.elsewhere = mock.MagicMock()
        self.elsewhere.__contains__.side_effect = release_check.Unreadable("HTTP 403")
        self.assertEqual(self.check()[0], 2)

    def test_a_truncated_commit_list_is_an_error(self):
        self.total = 300
        self.assertEqual(self.check()[0], 2)

    def test_a_truncated_ci_list_is_an_error(self):
        self.run_total = 2
        self.assertEqual(self.check()[0], 2)

    def test_ci_states(self):
        for runs, steps, heading, words in (
                ([run("Tests", "failure")], [{}], "BLOCKED", "CI failure: Tests"),
                ([run("Tests", "failure")], [], "BLOCKED", "never started, so it tested nothing: Tests. The job was not started because of billing."),
                ([run("Tests", None, "in_progress")], [{}], "BLOCKED", "still running"),
                ([run("Tests", "cancelled")], [{}], "BLOCKED", "CI cancelled"),
                ([run("Tests", "failure", app=None)], [], "BLOCKED", "CI failure: Tests"),
                ([run("Tests", "failure")], None, "BLOCKED", "CI failure: Tests"),
                ([run("Tests", "skipped"), run("Lint")], [{}], "VERIFY", "CI skipped: Tests"),
                ([run("Tests", "skipped")], [{}], "BLOCKED", "CI ran nothing that passed"),
                ([run("Tests", "neutral")], [{}], "BLOCKED", "CI ran nothing that passed"),
                ([], [{}], "BLOCKED", "CI has no result")):
            with self.subTest(words):
                self.runs, self.steps = runs, steps
                code, sections, text = self.check()
                self.assertTrue(any(words in finding for finding in sections[heading]), text)
                self.assertEqual(code, heading == "BLOCKED")

    def test_a_repo_without_ci_is_not_blocked(self):
        self.runs, self.workflows = [], []
        code, sections, _ = self.check()
        self.assertEqual(code, 0)
        self.assertIn("no CI", sections["VERIFY"][0])

    def test_needs_in_production(self):
        self.issues = [issue(1, "A", body="text\n**Needs in production:** o/api 2.0.0\n"),
                       issue(2, "B", body="Needs in production: o/api 2.1.0"), issue(3, "C", body="Needs in production: the backend"),
                       issue(4, "D", body="Needs in production: o/api 2.0.0, o/auth >=1.3")]
        code, sections, _ = self.check()
        self.assertEqual(code, 1)
        self.assertEqual(sections["BLOCKED"], ["o/api 2.1.0 is not tagged, and #2 needs it in production"])
        self.assertEqual(sections["VERIFY"], ["#3 needs in production, format not recognised: the backend",
                                              "#4 needs in production, format not recognised: o/api 2.0.0, o/auth >=1.3",
                                              "o/api 2.0.0 is tagged; confirm it is in production (#1, #4)"])

    def test_a_hotfix_without_a_milestone_gets_the_same_checks(self):
        self.commits = [commit("a", "Fix it (#9)")]
        code, sections, text = self.call("check", "o/app", "1.10.1")
        self.assertEqual((code, sections["BLOCKED"]), (1, ["not finished: #9 (P1) [P1] Elsewhere"]))
        self.assertIn("1.10.0..", text)
        self.assertIn("no milestone holds this version", sections["VERIFY"][0])
        self.elsewhere[9]["state"] = "closed"
        self.assertEqual(self.call("check", "o/app", "1.10.1")[0], 0)
        self.elsewhere[9]["body"] = "Needs in production: o/api 9.0"
        self.assertEqual(self.call("check", "o/app", "1.10.1")[0], 1)

    def test_an_issue_that_is_only_mentioned_does_not_block(self):
        self.commits = [commit("a", "Add it (#1), unrelated to #9")]
        self.elsewhere[9]["body"] = "Needs in production: o/api 9.0"
        code, sections, _ = self.check()
        self.assertEqual(code, 0)
        self.assertIn("o/api 9.0 is not tagged, and #9 needs it in production", sections["VERIFY"])

    def test_two_matching_milestones_need_a_title(self):
        self.milestones.append({**self.milestones[0], "number": 4, "title": "other v1.11"})
        self.assertEqual(self.check()[0], 2)
        self.assertEqual(self.check("--milestone", "app 1.11.0")[0], 0)
        self.assertEqual(self.check("--milestone", "typo")[0], 2)

    def test_a_prerelease_is_not_the_release(self):
        self.tags["o/app"].append("1.11.0")
        for release, found in (({"tag_name": "1.11.0-rc.1", "draft": False, "prerelease": False}, False),
                               ({"tag_name": "1.11.0", "draft": False, "prerelease": True}, False),
                               ({"tag_name": "v1.11.0", "draft": False, "prerelease": False}, True)):
            with self.subTest(release):
                self.releases.append(release)
                _, sections, _ = self.call("closeout", "o/app", "1.11.0")
                self.assertEqual("its GitHub Release exists" in sections["PASSED"], found)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            release_check.main(["check", "o/app", "1.11.0-rc.1"])

    def test_closeout_lists_what_was_left_behind(self):
        self.issues = [issue(1, "[P1] Rotate", "open")]
        self.milestones.append({"number": 9, "title": "old", "state": "open", "open_issues": 0, "closed_issues": 2})
        code, sections, _ = self.call("closeout", "o/app", "1.11.0")
        self.assertEqual(code, 1)
        self.assertEqual(sections["BLOCKED"], ["no tag for this version", "no GitHub Release, and this repo publishes them",
                                               "the milestone is still open"])
        self.assertEqual(sections["DECIDE"], ["still open: #1 (P1) [P1] Rotate", "another milestone is open with nothing left in it: old"])

    def test_closeout_of_a_repo_without_releases(self):
        self.tags["o/app"].append("v1.11")
        self.releases, self.milestones[0]["state"] = [], "closed"
        code, sections, _ = self.call("closeout", "o/app", "1.11.0")
        self.assertEqual((code, set(sections)), (0, {"PASSED"}))

    def test_reading_github_fails_closed(self):
        failed = mock.Mock(returncode=1, stdout="", stderr="HTTP 401")
        with mock.patch.object(release_check.subprocess, "run", return_value=failed), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(release_check.main(["check", "o/app", "1.11.0"]), 2)

    def test_pages_are_read_to_the_end(self):
        done = mock.Mock(returncode=0, stdout='[{"a": 1}]\n[{"a": 2}]', stderr="")
        with mock.patch.object(release_check.subprocess, "run", return_value=done):
            self.assertEqual(release_check.items("x"), [{"a": 1}, {"a": 2}])


if __name__ == "__main__":
    unittest.main()
