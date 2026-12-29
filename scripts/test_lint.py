"""Break a copy of this repo one rule at a time and expect the lint to name it."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest

import lint


class LintTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = lint.git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")[:-1]
        for name in self.files:
            if (lint.REPO / name).is_file():
                (self.root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(lint.REPO / name, self.root / name)

    def edit(self, name, old, new):
        path = self.root / name
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def problems(self, changed=()):
        return "\n".join(lint.lint(self.root, self.files, changed))

    def test_the_repo_itself_is_clean(self):
        self.assertEqual(self.problems(), "")

    def test_each_broken_rule_is_named(self):
        version = json.loads((self.root / ".codex-plugin/plugin.json").read_text())["version"]
        personal = "/" + "Users/someone/notes"
        for name, old, new, expected in (
            (".codex-plugin/plugin.json", version, "0.0.1", "version differs"),
            (".claude-plugin/marketplace.json", '"tdd"', '"tdd2"', "keywords differs"),
            (".claude-plugin/plugin.json", '    "./skills/tdd",\n', "", "plugin.json skills does not match skills/: tdd"),
            ("README.md", "| [tdd](./skills/tdd/SKILL.md)", "| tdd", "README skills table does not match"),
            ("skills/deliver/agents/openai.yaml", "false", "true", "skills/deliver: SKILL.md and openai.yaml disagree"),
            ("skills/tdd/SKILL.md", "](tests.md)", "](missing.md)", "broken link missing.md"),
            ("skills/tdd/SKILL.md", "](mocking.md)", "](mocking.md#nowhere)", "no such heading mocking.md#nowhere"),
            ("AGENTS.md", "# Repo", f"{personal}\n# Repo", "AGENTS.md:1: personal path"),
        ):
            with self.subTest(expected):
                original = (self.root / name).read_text()
                self.edit(name, old, new)
                self.assertIn(expected, self.problems())
                (self.root / name).write_text(original)

    def test_changed_skills_need_a_new_version(self):
        released = json.loads(lint.git("show", "HEAD:.claude-plugin/plugin.json"))["version"]
        for name in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
            manifest = json.loads((self.root / name).read_text())
            (self.root / name).write_text(json.dumps({**manifest, "version": released}))
        self.assertIn(f"still {released}", self.problems(["skills/tdd/SKILL.md"]))
        self.assertNotIn("still", self.problems(["README.md"]))


if __name__ == "__main__":
    unittest.main()
