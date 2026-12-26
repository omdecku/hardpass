#!/usr/bin/env python3
"""Unit tests for tools/check_changed_code_is_tested.py."""
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import check_changed_code_is_tested as ckt


def run_cli(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = ckt.main(args)
    return code, out.getvalue(), err.getvalue()


class CheckChangedCodeIsTestedTests(unittest.TestCase):
    def _make_sample_repo(self, tmp: Path) -> Path:
        (tmp / "app.py").write_text(
            '''def _build_table():
    return {"a": 1}

TABLE = _build_table()

def covered(x):
    """Add one."""
    return x + 1

def swallowed(x):
    try:
        return _inner_swallowed(x)
    except Exception:
        return -1

def _inner_swallowed(x):
    return x * 2

def untouched(x):
    return x - 1

def oneliner(x): return x + 10
''',
            encoding="utf-8",
        )
        (tmp / "test_app.py").write_text(
            '''import unittest
import app

class AppTests(unittest.TestCase):
    def test_covered(self):
        self.assertEqual(app.covered(2), 3)

    def test_swallowed_only_checks_int(self):
        self.assertIsInstance(app.swallowed(2), int)

    def test_oneliner(self):
        self.assertEqual(app.oneliner(5), 15)

if __name__ == "__main__":
    unittest.main()
''',
            encoding="utf-8",
        )
        return tmp

    def test_distinguishes_detected_swallowed_not_reached_and_import_guard(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._make_sample_repo(Path(td))
            cmd = f'"{sys.executable}" -m unittest test_app.py'
            code, out, _ = run_cli(["--repo", str(repo), "--files", "app.py", "--cmd", cmd, "--json"])
            self.assertEqual(code, 1)
            data = json.loads(out)
            self.assertEqual(data["status"], "FLAG")
            by_name = {r["qualname"]: r["status"] for r in data["results"]}
            self.assertEqual(by_name["covered"], "DETECTED")
            self.assertEqual(by_name["oneliner"], "DETECTED")
            self.assertEqual(by_name["_inner_swallowed"], "SWALLOWED")
            self.assertEqual(by_name["untouched"], "NOT_REACHED")
            # _build_table is only called during module import; import-guard prevents fake DETECTED.
            self.assertEqual(by_name["_build_table"], "NOT_REACHED")

    def test_control_failure_returns_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._make_sample_repo(Path(td))
            (repo / "test_app.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_fail(self): self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            cmd = f'"{sys.executable}" -m unittest test_app.py'
            code, out, _ = run_cli(["--repo", str(repo), "--files", "app.py", "--cmd", cmd, "--json"])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(out)["status"], "CONTROL_FAILED")

    def test_diff_file_targets_only_changed_function_and_passes(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._make_sample_repo(Path(td))
            diff_file = repo / "sample.diff"
            diff_file.write_text(
                """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -6,3 +6,3 @@ TABLE = _build_table()
 def covered(x):
     \"\"\"Add one.\"\"\"
-    return x
+    return x + 1
""",
                encoding="utf-8",
            )
            cmd = f'"{sys.executable}" -m unittest test_app.py'
            code, out, _ = run_cli(["--repo", str(repo), "--diff-file", str(diff_file), "--cmd", cmd, "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["status"], "PASS")
            self.assertEqual(len(data["results"]), 1)
            self.assertEqual(data["results"][0]["qualname"], "covered")
            self.assertEqual(data["results"][0]["status"], "DETECTED")

    def test_working_tree_is_never_modified(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._make_sample_repo(Path(td))
            before = (repo / "app.py").read_text(encoding="utf-8")
            cmd = f'"{sys.executable}" -m unittest test_app.py'
            run_cli(["--repo", str(repo), "--files", "app.py", "--cmd", cmd, "--warn-only"])
            after = (repo / "app.py").read_text(encoding="utf-8")
            self.assertEqual(before, after)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_esm_knockout_detects_swallowed_not_reached_and_import_guard(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "calc.mjs").write_text(
                '''function initTable() {
  return { a: 1 };
}
export const TABLE = initTable();

export function add(a, b) {
  return a + b;
}

export const double = (x) => x * 2;

function innerSwallowed(x) {
  return x + 100;
}

export function safeCall(x) {
  try {
    return innerSwallowed(x);
  } catch (_) {
    return -1;
  }
}

export function unused(x) {
  return x - 1;
}
''',
                encoding="utf-8",
            )
            (repo / "calc.test.mjs").write_text(
                '''import test from "node:test";
import assert from "node:assert/strict";
import { add, double, safeCall, TABLE } from "./calc.mjs";

test("add and double", () => {
  assert.equal(TABLE.a, 1);
  assert.equal(add(2, 3), 5);
  assert.equal(double(4), 8);
});

test("safeCall swallows error", () => {
  assert.equal(typeof safeCall(1), "number");
});
''',
                encoding="utf-8",
            )
            code, out, _ = run_cli(
                ["--repo", str(repo), "--files", "calc.mjs", "--cmd", "node --test calc.test.mjs", "--json"]
            )
            self.assertEqual(code, 1)
            data = json.loads(out)
            by_name = {r["qualname"]: r["status"] for r in data["results"]}
            self.assertEqual(by_name["add"], "DETECTED")
            self.assertEqual(by_name["double"], "DETECTED")
            self.assertEqual(by_name["innerSwallowed"], "SWALLOWED")
            self.assertEqual(by_name["unused"], "NOT_REACHED")
            self.assertEqual(by_name["initTable"], "NOT_REACHED")

    def test_nonpositive_limit_never_passes(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._make_sample_repo(Path(td))
            for limit in ("0", "-1"):
                code, out, _ = run_cli(["--repo", str(repo), "--files", "app.py", "--cmd",
                                        f'"{sys.executable}" -V', "--max-functions", limit, "--json"])
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(out)["status"], "ERROR")

    def test_staged_rejects_mixed_tree(self):
        import subprocess

        if not shutil.which("git"):
            self.skipTest("git required")
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            source = repo / "app.py"
            source.write_text("def f(): return 1")
            subprocess.run(["git", "add", "app.py"], cwd=repo, check=True)
            args = ["--repo", td, "--staged", "--cmd", f'"{sys.executable}" -V', "--json"]
            self.assertEqual(run_cli(args)[0], 1)
            source.write_text("x = 0")
            self.assertEqual(run_cli(args)[0], 2)
            source.write_text("def f(): return 1")
            (repo / "test_new.py").write_text("assert True")
            self.assertEqual(run_cli(args)[0], 2)


if __name__ == "__main__":
    unittest.main()
