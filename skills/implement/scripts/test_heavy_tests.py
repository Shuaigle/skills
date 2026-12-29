"""Heavy-test recognition, hook output, and the machine-wide turn; starts no real test."""

import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import heavy_tests


HEAVY = [
    "npx playwright test tests/login.spec.ts",
    "pnpm exec playwright test",
    "./node_modules/.bin/playwright test | tail -5",
    "cd web && CI=1 pnpm test:e2e 2>&1 | tail -20",
    "pnpm --filter web run test:browser:run",
    "node tests/support/run-browser-suites.mjs",
    "node --test tests/home-rooms.browser.test.mjs",
    "./gradlew :integrationTest --tests 'com.example.FooIT'",
    "./gradlew :forum-worker:integrationTest",
    "./gradlew qaE2eTest",
    "./gradlew check",
    "./gradlew integrationTest -x test",
    "gradle build",
    "xcodebuild test -scheme App",
    "xcrun xcodebuild test-without-building -only-testing:AppUITests/LoginTests",
    "timeout 600 bash -lc 'npx cypress run'",
    "nice -n 10 uv run pytest tests/e2e -q",
    "bash scripts/run-e2e.sh",
    "./scripts/e2e.sh",
    "for i in 1 2; do npx playwright test; done",
    "echo start # note\nnpx playwright test",
    "result=$(maestro test flow.yaml)",
]
LIGHT = [
    "pnpm test",
    "pnpm test:unit",
    "pnpm test:browser:install",
    "npx playwright install chromium",
    "npx playwright test --list",
    "npx vitest run src/browser/history.test.ts",
    "vitest run packages/ui/tests/button.test.ts",
    "node scripts/build-browser.js",
    "node -e 'console.log(\"e2e\")'",
    "./gradlew test --tests 'com.example.FooTest'",
    "./gradlew compileIntegrationTestKotlin",
    "./gradlew build -x test",
    "./gradlew test -x integrationTest",
    "npm run lint:e2e",
    "pnpm typecheck:e2e",
    "npx vitest run src/browser.test.ts",
    "./gradlew assemble",
    "xcodebuild build -scheme App",
    "xcodebuild test -scheme App -only-testing:AppTests/ModelTests",
    "rg 'playwright test' .",
    "cat tests/e2e/login.spec.ts",
    "git commit -m 'run playwright test; pnpm test:e2e later'",
    "cat > notes.md <<'EOF'\nnpx playwright test\nEOF",
    "bash -n scripts/run-e2e.sh",
    f"cd web && python3 {heavy_tests.SCRIPT} run pnpm test:e2e",
]


class RecognitionTests(unittest.TestCase):
    def decision(self, command, cwd=".", tool="Bash", key="command"):
        event = {"tool_name": tool, "tool_input": {key: command}, "cwd": str(cwd)}
        done = subprocess.run([sys.executable, str(heavy_tests.SCRIPT), "hook"],
                              input=json.dumps(event), capture_output=True, text=True, check=True)
        return json.loads(done.stdout).get("hookSpecificOutput", {}).get("permissionDecision")

    def test_heavy_commands_are_found(self):
        for command in HEAVY:
            with self.subTest(command):
                self.assertIsNotNone(heavy_tests.find_heavy(command, Path(".")))

    def test_light_commands_pass(self):
        for command in LIGHT:
            with self.subTest(command):
                self.assertIsNone(heavy_tests.find_heavy(command, Path(".")))

    def test_package_scripts_are_followed(self):
        with tempfile.TemporaryDirectory() as root:
            web = Path(root, "web")
            web.mkdir()
            (web / "package.json").write_text(json.dumps({"scripts": {
                "test": "vitest run", "release": "pnpm lint && pnpm smoke", "smoke": "playwright test",
                "loop": "pnpm loop"}}))
            self.assertEqual(self.decision("cd web && pnpm release", root), "deny")
            self.assertIsNone(self.decision("cd web && pnpm test", root))
            self.assertIsNone(self.decision("cd web && pnpm loop", root))

    def test_both_hosts_and_bad_input(self):
        self.assertEqual(self.decision("npx playwright test"), "deny")
        self.assertEqual(self.decision("npx playwright test", tool="functions.exec_command", key="cmd"), "deny")
        self.assertIsNone(self.decision("npx playwright test", tool="Read"))
        self.assertIsNone(self.decision("echo 'unbalanced"))
        self.assertIsNone(self.decision(["npx", "playwright", "test"]))
        done = subprocess.run([sys.executable, str(heavy_tests.SCRIPT), "hook"],
                              input="not json", capture_output=True, text=True)
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, {}))


class TurnTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.code = (f"import sys; sys.path.insert(0, {str(heavy_tests.SCRIPT.parent)!r}); import heavy_tests; "
                     f"heavy_tests.LOCK = {str(self.root / 'lock')!r}; "
                     "sys.exit(heavy_tests.main(sys.argv[1:]))")

    def start(self, body):
        return subprocess.Popen([sys.executable, "-c", self.code, "run", sys.executable, "-c", body],
                                stderr=subprocess.PIPE, text=True)

    def until(self, path):
        deadline = time.monotonic() + 20
        while not path.exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def test_second_run_waits_and_exit_code_is_kept(self):
        started, release, second = (self.root / name for name in ("started", "release", "second"))
        first = self.start(f"import pathlib, time\npathlib.Path({str(started)!r}).touch()\n"
                           f"while not pathlib.Path({str(release)!r}).exists(): time.sleep(0.05)")
        self.until(started)
        other = self.start(f"import pathlib, sys\npathlib.Path({str(second)!r}).touch()\nsys.exit(3)")
        self.assertIn("waiting for pid", other.stderr.readline())
        self.assertFalse(second.exists())
        release.touch()
        first.communicate(timeout=20)
        other.communicate(timeout=20)
        self.assertEqual((first.returncode, other.returncode, second.exists()), (0, 3, True))

    def test_no_lock_means_no_test(self):
        ran = self.root / "ran"
        (self.root / "lock").symlink_to(self.root / "elsewhere")
        child = self.start(f"import pathlib; pathlib.Path({str(ran)!r}).touch()")
        self.assertIn("cannot take a turn", child.communicate(timeout=20)[1])
        self.assertEqual((child.returncode, ran.exists()), (1, False))

    def test_terminating_the_wrapper_stops_the_test(self):
        started = self.root / "started"
        child = self.start(f"import pathlib, time\npathlib.Path({str(started)!r}).touch()\ntime.sleep(60)")
        self.until(started)
        child.send_signal(signal.SIGTERM)
        child.communicate(timeout=20)
        self.assertEqual(child.returncode, 128 + signal.SIGTERM)

    def test_only_newly_booted_simulators_are_reported(self):
        with mock.patch.object(heavy_tests, "LOCK", str(self.root / "lock")), \
                mock.patch.object(heavy_tests.subprocess, "Popen") as popen, \
                mock.patch.object(heavy_tests, "booted_simulators", side_effect=[{"A": "old"}, {"A": "old", "B": "new"}]), \
                mock.patch("sys.stderr") as stderr:
            popen.return_value.wait.return_value = 0
            handlers = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGHUP)}
            try:
                self.assertEqual(heavy_tests.run(["xcodebuild", "test"]), 0)
            finally:
                for number, handler in handlers.items():
                    signal.signal(number, handler)
        text = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("shutdown B", text)
        self.assertNotIn("shutdown A", text)


if __name__ == "__main__":
    unittest.main()
