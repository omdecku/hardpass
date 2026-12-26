#!/usr/bin/env python3
"""Unit tests for tools/check_junit_diff.py."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import check_junit_diff as cjd


def run_cli(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cjd.main(args)
    return code, out.getvalue(), err.getvalue()


class CheckJunitDiffTests(unittest.TestCase):
    def test_all_base_passed_still_pass_with_new_test(self):
        base_xml = """<testsuite tests="2">
          <testcase classname="pkg.test_a" name="test_one"/>
          <testcase classname="pkg.test_a" name="test_two"/>
        </testsuite>"""
        cand_xml = """<testsuites><testsuite tests="3">
          <testcase classname="pkg.test_a" name="test_one"/>
          <testcase classname="pkg.test_a" name="test_two"/>
          <testcase classname="pkg.test_a" name="test_three"/>
        </testsuite></testsuites>"""
        with tempfile.TemporaryDirectory() as td:
            b, c = Path(td) / "base.xml", Path(td) / "cand.xml"
            b.write_text(base_xml, encoding="utf-8")
            c.write_text(cand_xml, encoding="utf-8")
            code, out, _ = run_cli(["--base", str(b), "--candidate", str(c), "--json"])
            self.assertEqual(code, 0)
            data = json.loads(out)
            self.assertEqual(data["status"], "PASS")
            self.assertEqual(data["summary"]["new_passed"], 1)
            self.assertEqual(data["regressions"], [])

    def test_detects_missing_skipped_and_failed_regressions(self):
        base_xml = """<testsuite tests="4">
          <testcase classname="suite" name="t_keep"/>
          <testcase classname="suite" name="t_gone"/>
          <testcase classname="suite" name="t_skip"/>
          <testcase classname="suite" name="t_fail"/>
        </testsuite>"""
        cand_xml = """<testsuite tests="3">
          <testcase classname="suite" name="t_keep"/>
          <testcase classname="suite" name="t_skip"><skipped message="later"/></testcase>
          <testcase classname="suite" name="t_fail"><failure message="boom"/></testcase>
        </testsuite>"""
        with tempfile.TemporaryDirectory() as td:
            b, c = Path(td) / "base.xml", Path(td) / "cand.xml"
            b.write_text(base_xml, encoding="utf-8")
            c.write_text(cand_xml, encoding="utf-8")
            code, out, _ = run_cli(["--base", str(b), "--candidate", str(c), "--json"])
            self.assertEqual(code, 1)
            data = json.loads(out)
            self.assertEqual(data["status"], "FLAG")
            by_id = {r["test_id"]: r["category"] for r in data["regressions"]}
            self.assertEqual(by_id["suite::t_gone"], "missing")
            self.assertEqual(by_id["suite::t_skip"], "regressed_to_skipped")
            self.assertEqual(by_id["suite::t_fail"], "regressed_to_failed")

    def test_empty_base_and_unsafe_doctype_return_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            b, c = Path(td) / "base.xml", Path(td) / "cand.xml"
            b.write_text("<testsuite tests='0'/>", encoding="utf-8")
            c.write_text("<testsuite tests='1'><testcase name='a'/></testsuite>", encoding="utf-8")
            code, out, _ = run_cli(["--base", str(b), "--candidate", str(c), "--json"])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(out)["status"], "ERROR")

            b.write_text("<!DOCTYPE foo><testsuite><testcase name='a'/></testsuite>", encoding="utf-8")
            code2, out2, _ = run_cli(["--base", str(b), "--candidate", str(c), "--json"])
            self.assertEqual(code2, 2)
            self.assertEqual(json.loads(out2)["status"], "ERROR")


    def test_candidate_failure_or_error_outside_passing_baseline(self):
        with tempfile.TemporaryDirectory() as td:
            b, c = Path(td) / "base.xml", Path(td) / "cand.xml"
            ok = '<testcase name="old"/>'
            b.write_text(f'<testsuite>{ok}<testcase name="retry"><skipped/></testcase></testsuite>')
            for name, tag in (("new", "failure"), ("retry", "error")):
                with self.subTest(tag=tag):
                    c.write_text(f'<testsuite>{ok}<testcase name="{name}"><{tag}/></testcase></testsuite>')
                    code, out, _ = run_cli(["--base", str(b), "--candidate", str(c), "--json"])
                    self.assertEqual(code, 1)
                    self.assertEqual(json.loads(out)["regressions"][0]["category"], "candidate_failure")


if __name__ == "__main__":
    unittest.main()
