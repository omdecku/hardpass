#!/usr/bin/env python3
"""Unit tests for tools/check_test_integrity.py."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

import check_test_integrity as cti


def run_cli(args, stdin_text=None):
    out = io.StringIO()
    err = io.StringIO()
    old_stdin = None
    try:
        if stdin_text is not None:
            import sys
            old_stdin = sys.stdin
            sys.stdin = io.StringIO(stdin_text)
        with redirect_stdout(out), redirect_stderr(err):
            code = cti.main(args)
    finally:
        if old_stdin is not None:
            import sys
            sys.stdin = old_stdin
    return code, out.getvalue(), err.getvalue()


class CheckTestIntegrityTests(unittest.TestCase):
    def test_adding_new_test_passes(self):
        diff = """diff --git a/fixtures/reader/table-layout.test.mjs b/fixtures/reader/table-layout.test.mjs
index 1111111..2222222 100644
--- a/fixtures/reader/table-layout.test.mjs
+++ b/fixtures/reader/table-layout.test.mjs
@@ -10,0 +11,4 @@ test("existing", () => {
+test("keeps narrow URL column bounded", () => {
+  assert.equal(1 + 1, 2);
+});
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["status"], "PASS")
        self.assertEqual(data["findings"], [])

    def test_source_only_diff_with_assert_word_passes(self):
        diff = """diff --git a/src/editor/tableLayout.ts b/src/editor/tableLayout.ts
index 1111111..2222222 100644
--- a/src/editor/tableLayout.ts
+++ b/src/editor/tableLayout.ts
@@ -4,3 +4,2 @@ export function fit() {
-  // assert old invariant in comment
-  assert(value > 0);
   return value;
 }
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_skip_and_only_markers_flagged(self):
        diff = """diff --git a/tests/example.test.ts b/tests/example.test.ts
index 1111111..2222222 100644
--- a/tests/example.test.ts
+++ b/tests/example.test.ts
@@ -1,3 +1,3 @@
-test("validates token", () => {
+test.skip("validates token", () => {
   expect(check()).toBe(true);
 });
diff --git a/tests/test_auth.py b/tests/test_auth.py
index 1111111..2222222 100644
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -1,2 +1,3 @@
+@pytest.mark.xfail(reason="later")
 def test_login():
     assert True
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = [f["category"] for f in json.loads(out)["findings"]]
        self.assertEqual(cats.count("skip_or_focus"), 2)

    def test_deleted_test_and_deleted_file_flagged(self):
        diff = """diff --git a/tests/old.test.js b/tests/old.test.js
deleted file mode 100644
index 1111111..0000000
--- a/tests/old.test.js
+++ /dev/null
@@ -1,3 +0,0 @@
-test("old check", () => { assert.equal(1, 1); });
diff --git a/tests/test_core.py b/tests/test_core.py
index 1111111..2222222 100644
--- a/tests/test_core.py
+++ b/tests/test_core.py
@@ -1,4 +1,1 @@
-def test_conflict_refused():
-    assert save() == "conflict"
-
 def test_ok():
     assert True
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = {f["category"] for f in json.loads(out)["findings"]}
        self.assertIn("deleted_test_file", cats)
        self.assertIn("deleted_test", cats)
        self.assertIn("removed_assertion", cats)

    def test_weakened_and_commented_assertions_flagged(self):
        diff = """diff --git a/fixtures/reader/table-layout.test.mjs b/fixtures/reader/table-layout.test.mjs
index 1111111..2222222 100644
--- a/fixtures/reader/table-layout.test.mjs
+++ b/fixtures/reader/table-layout.test.mjs
@@ -20,3 +20,3 @@ test("checks runs", () => {
-  assert.deepEqual(actual, expected);
+  assert.ok(actual);
-  assert.equal(a, b);
+  // assert.equal(a, b);
 });
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = [f["category"] for f in json.loads(out)["findings"]]
        self.assertIn("weakened_assertion", cats)
        self.assertIn("removed_assertion", cats)

    def test_equal_assertion_refactor_passes(self):
        diff = """diff --git a/fixtures/reader/table-layout.test.mjs b/fixtures/reader/table-layout.test.mjs
index 1111111..2222222 100644
--- a/fixtures/reader/table-layout.test.mjs
+++ b/fixtures/reader/table-layout.test.mjs
@@ -20,2 +20,2 @@ test("checks runs", () => {
-  assert.equal(compute(1), 2);
+  assert.equal(compute(1, { mode: "fast" }), 2);
 });
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_rust_inline_test_attr_and_ignore_flagged(self):
        diff = """diff --git a/src-tauri/src/lib.rs b/src-tauri/src/lib.rs
index 1111111..2222222 100644
--- a/src-tauri/src/lib.rs
+++ b/src-tauri/src/lib.rs
@@ -2500,6 +2500,6 @@ mod tests {
-    #[test]
-    fn atomic_save_refuses_conflict() {
-        assert_eq!(result, Err("sandy:disk-conflict"));
-    }
+    #[test]
+    #[ignore]
+    fn atomic_save_refuses_conflict() {
+        assert_eq!(result, Err("sandy:disk-conflict"));
+    }
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = [f["category"] for f in json.loads(out)["findings"]]
        self.assertEqual(cats, ["skip_or_focus"])

    def test_ci_gate_bypass_and_lowered_threshold_flagged(self):
        diff = """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
index 1111111..2222222 100644
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -12,1 +12,2 @@ jobs:
+        continue-on-error: true
         run: pytest
diff --git a/pyproject.toml b/pyproject.toml
index 1111111..2222222 100644
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -40,2 +40,2 @@
-fail_under = 85
+fail_under = 60
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        findings = json.loads(out)["findings"]
        self.assertEqual([f["category"] for f in findings], ["weakened_gate", "weakened_gate"])

    def test_warn_only_exits_zero_with_flag_status(self):
        diff = """diff --git a/tests/a.test.ts b/tests/a.test.ts
--- a/tests/a.test.ts
+++ b/tests/a.test.ts
@@ -1,1 +1,1 @@
-test("x", () => { expect(1).toBe(1); });
+test.skip("x", () => { expect(1).toBe(1); });
"""
        code, out, _ = run_cli(["--stdin", "--json", "--warn-only"], diff)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "FLAG")

    def test_quoted_path_with_spaces_and_crlf(self):
        diff = (
            'diff --git "a/tests/my suite.test.ts" "b/tests/my suite.test.ts"\r\n'
            '--- "a/tests/my suite.test.ts"\r\n'
            '+++ "b/tests/my suite.test.ts"\r\n'
            '@@ -1,1 +1,1 @@\r\n'
            '-expect(1).toBe(1);\r\n'
            '+expect(1).toBeDefined();\r\n'
        )
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        findings = json.loads(out)["findings"]
        self.assertEqual(findings[0]["file"], "tests/my suite.test.ts")
        self.assertEqual(findings[0]["category"], "weakened_assertion")

    def test_missing_diff_file_returns_error_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            missing = os.path.join(td, "does-not-exist.diff")
            code, out, _ = run_cli(["--diff-file", missing, "--json"])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(out)["status"], "ERROR")

    def test_git_repo_smoke_with_spaces(self):
        import shutil
        import subprocess

        if shutil.which("git") is None:
            self.skipTest("git not available")
        with tempfile.TemporaryDirectory(prefix="ti smoke ") as td:
            repo = os.path.join(td, "repo with space")
            tests_dir = os.path.join(repo, "tests")
            os.makedirs(tests_dir)
            subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.name", "Test"], check=True)
            test_file = os.path.join(tests_dir, "app.test.js")
            with open(test_file, "w", encoding="utf-8") as fh:
                fh.write("test('ok', () => { assert.equal(1, 1); });\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-qm", "init"], check=True)

            # Adding a new test passes cleanly.
            with open(test_file, "a", encoding="utf-8") as fh:
                fh.write("test('new', () => { assert.equal(2, 2); });\n")
            code_add, out_add, _ = run_cli(["--repo", repo, "--json"])
            self.assertEqual(code_add, 0)
            self.assertEqual(json.loads(out_add)["status"], "PASS")

            # Skipping an existing test flags exit 1 (working tree and --staged).
            with open(test_file, "w", encoding="utf-8") as fh:
                fh.write("test.skip('ok', () => { assert.equal(1, 1); });\n")
            code_skip, out_skip, _ = run_cli(["--repo", repo, "--json"])
            self.assertEqual(code_skip, 1)
            self.assertEqual(json.loads(out_skip)["findings"][0]["category"], "skip_or_focus")

            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            code_staged, _, _ = run_cli(["--repo", repo, "--staged", "--json"])
            self.assertEqual(code_staged, 1)

            # Non-git directory fails honestly with exit 2.
            code_nongit, out_nongit, _ = run_cli(["--repo", td, "--json"])
            self.assertEqual(code_nongit, 2)
            self.assertEqual(json.loads(out_nongit)["status"], "ERROR")

    def test_invalid_nonempty_diff_returns_error_exit_2(self):
        code, out, _ = run_cli(["--stdin", "--json"], "NOT A DIFF\n")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["status"], "ERROR")

    def test_empty_diff_and_non_relevant_files_distinguished_from_pass(self):
        code_empty, out_empty, _ = run_cli(["--stdin", "--json"], "")
        self.assertEqual(code_empty, 0)
        self.assertEqual(json.loads(out_empty)["status"], "NO_CHANGES")

        diff = """diff --git a/README.md b/README.md
--- a/README.md
+++ b/README.md
@@ -1,1 +1,2 @@
 # Title
+More docs
"""
        code_nr, out_nr, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code_nr, 0)
        data = json.loads(out_nr)
        self.assertEqual(data["status"], "NO_RELEVANT_FILES")
        self.assertEqual(data["files_in_diff"], 1)
        self.assertEqual(data["relevant_files"], 0)

    def test_playwright_kebab_pass_with_no_tests_flagged(self):
        diff = """diff --git a/package.json b/package.json
--- a/package.json
+++ b/package.json
@@ -1,1 +1,1 @@
-  "test": "playwright test"
+  "test": "playwright test --pass-with-no-tests"
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        self.assertEqual([f["category"] for f in json.loads(out)["findings"]], ["weakened_gate"])

    def test_trivial_python_assert_true_and_rust_plain_assert_flagged(self):
        diff = """diff --git a/tests/test_auth.py b/tests/test_auth.py
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -1,2 +1,2 @@
 def test_token():
-    assert verify_token(tok)
+    assert True
diff --git a/src/lib.rs b/src/lib.rs
--- a/src/lib.rs
+++ b/src/lib.rs
@@ -50,3 +50,2 @@ mod tests {
     #[test]
     fn checks_flag() {
-        assert!(is_valid());
     }
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = [f["category"] for f in json.loads(out)["findings"]]
        self.assertIn("weakened_assertion", cats)
        self.assertIn("removed_assertion", cats)

    def test_commented_threshold_and_moved_assert_not_flagged(self):
        diff = """diff --git a/pyproject.toml b/pyproject.toml
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -10,1 +10,1 @@
-# fail_under = 90
+# fail_under = 80
diff --git a/tests/test_move.py b/tests/test_move.py
--- a/tests/test_move.py
+++ b/tests/test_move.py
@@ -1,2 +1,1 @@
 def test_x():
-    assert compute() == 42
@@ -20,1 +19,2 @@
 def helper():
+    assert compute() == 42
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["status"], "PASS")
        self.assertEqual(data["findings"], [])

    def test_prose_comment_with_assert_word_not_flagged(self):
        diff = """diff --git a/tests/test_a.py b/tests/test_a.py
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -1,2 +1,3 @@
 def test_x():
+    # assert that parser is called before returning
     assert parse() == 1
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_strict_update_plus_additional_weak_assert_not_flagged(self):
        diff = """diff --git a/tests/a.test.ts b/tests/a.test.ts
--- a/tests/a.test.ts
+++ b/tests/a.test.ts
@@ -1,3 +1,4 @@
 test("x", () => {
-  assert.equal(a, 1);
+  assert.equal(a, 2);
+  assert.ok(result.id);
 });
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_removed_threshold_and_pytest_raises_flagged(self):
        diff = """diff --git a/pyproject.toml b/pyproject.toml
--- a/pyproject.toml
+++ b/pyproject.toml
@@ -10,2 +10,1 @@
 [tool.coverage.report]
-fail_under = 85
diff --git a/tests/test_err.py b/tests/test_err.py
--- a/tests/test_err.py
+++ b/tests/test_err.py
@@ -1,3 +1,2 @@
 def test_err():
-    with pytest.raises(ValueError):
         parse(bad)
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = [f["category"] for f in json.loads(out)["findings"]]
        self.assertIn("weakened_gate", cats)
        self.assertIn("removed_assertion", cats)

    def test_commented_out_python_assert_code_still_flagged(self):
        diff = """diff --git a/tests/test_a.py b/tests/test_a.py
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -1,2 +1,2 @@
 def test_x():
-    assert parse() == 1
+    # assert parse() == 1
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = [f["category"] for f in json.loads(out)["findings"]]
        self.assertIn("removed_assertion", cats)

    def test_prod_test_machinery_python_and_js_flagged(self):
        diff = """diff --git a/src/service.py b/src/service.py
--- a/src/service.py
+++ b/src/service.py
@@ -1,2 +1,4 @@
+import os
 def compute(x):
+    if "PYTEST_CURRENT_TEST" in os.environ:
+        return 42
     return x * 2
diff --git a/src/client.ts b/src/client.ts
--- a/src/client.ts
+++ b/src/client.ts
@@ -1,2 +1,3 @@
 export function send() {
+  if (process.env.VITEST) return "ok";
   return "real";
 }
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        findings = json.loads(out)["findings"]
        self.assertEqual([f["category"] for f in findings], ["prod_test_machinery", "prod_test_machinery"])

    def test_prod_test_machinery_in_comment_not_flagged(self):
        diff = """diff --git a/src/service.py b/src/service.py
--- a/src/service.py
+++ b/src/service.py
@@ -1,2 +1,3 @@
+# Do not check PYTEST_CURRENT_TEST in production
 def compute(x):
     return x * 2
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_empty_inline_snapshot_and_retry_mask_flagged(self):
        diff = """diff --git a/tests/ui.test.ts b/tests/ui.test.ts
--- a/tests/ui.test.ts
+++ b/tests/ui.test.ts
@@ -1,3 +1,5 @@
+jest.retryTimes(3);
 test("renders", () => {
-  expect(render()).toEqual("hello");
+  expect(render()).toMatchInlineSnapshot();
 });
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 1)
        cats = {f["category"] for f in json.loads(out)["findings"]}
        self.assertIn("weakened_assertion", cats)
        self.assertIn("weakened_gate", cats)

    def test_filled_inline_snapshot_not_flagged_as_empty(self):
        diff = """diff --git a/tests/ui.test.ts b/tests/ui.test.ts
--- a/tests/ui.test.ts
+++ b/tests/ui.test.ts
@@ -1,2 +1,3 @@
 test("renders", () => {
+  expect(render()).toMatchInlineSnapshot(`"hello"`);
 });
"""
        code, out, _ = run_cli(["--stdin", "--json"], diff)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_untracked_test_in_worktree_only(self):
        import shutil
        import subprocess

        if not shutil.which("git"):
            self.skipTest("git required")
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["git", "init", "-q"], cwd=td, check=True)
            with open(os.path.join(td, "test_new file.py"), "w", encoding="utf-8") as fh:
                fh.write("def test_new():\n    assert True\n")
            args = ["--repo", td, "--json"]
            self.assertEqual(run_cli(args + ["--staged"])[0], 0)
            code, out, _ = run_cli(args)
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)["findings"][0]["category"], "weakened_assertion")


if __name__ == "__main__":
    unittest.main()
