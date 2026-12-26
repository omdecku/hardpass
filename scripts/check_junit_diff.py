#!/usr/bin/env python3
"""Cross-language JUnit XML test-id regression checker (inspired by NVlabs/nanolize original_replay).

Compares passing test IDs between a base JUnit XML report and a candidate JUnit XML report
(pytest --junitxml, vitest --reporter=junit, jest-junit, cargo nextest, gotestsum).
Catches deleted tests, shrunk parametrize matrices, newly skipped tests, and empty shards
deterministically across languages without diff heuristics.

Exit codes:
  0  PASS (all base passes retained and no candidate failures/errors, or --warn-only)
  1  FLAG (lost base passes or candidate failures/errors)
  2  ERROR (bad args, missing/invalid/unsafe XML, or 0 passing tests in base report)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


UNSAFE_XML_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
SEVERITY_ORDER = {"error": 3, "failed": 2, "skipped": 1, "passed": 0}


@dataclass
class Regression:
    test_id: str
    category: str  # missing, regressed_to_skipped, regressed_to_failed, candidate_failure
    base_status: str
    candidate_status: str
    detail: str


def _case_status(elem: ET.Element) -> str:
    if elem.find("error") is not None:
        return "error"
    if elem.find("failure") is not None:
        return "failed"
    if elem.find("skipped") is not None:
        return "skipped"
    return "passed"


def parse_junit(path: Path) -> dict[str, str]:
    """Parse JUnit XML into {test_id: status}. Rejects DOCTYPE/ENTITY declarations."""
    if not path.is_file():
        raise RuntimeError(f"JUnit XML file not found: {path}")
    raw = path.read_text(encoding="utf-8", errors="replace")
    if UNSAFE_XML_RE.search(raw):
        raise RuntimeError(f"Refused unsafe XML declaration (DOCTYPE/ENTITY) in {path}")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise RuntimeError(f"Invalid XML in {path}: {exc}") from exc

    cases: dict[str, str] = {}
    seen_counts: dict[str, int] = {}
    for tc in root.iter("testcase"):
        name = (tc.attrib.get("name") or "").strip()
        classname = (tc.attrib.get("classname") or "").strip()
        if not name:
            continue
        base_id = f"{classname}::{name}" if classname else name
        idx = seen_counts.get(base_id, 0) + 1
        seen_counts[base_id] = idx
        test_id = base_id if idx == 1 else f"{base_id}[#{idx}]"
        status = _case_status(tc)
        prev = cases.get(test_id)
        if prev is None or SEVERITY_ORDER[status] > SEVERITY_ORDER[prev]:
            cases[test_id] = status
    return cases


def compare_reports(base_cases: dict[str, str], cand_cases: dict[str, str]) -> tuple[list[Regression], dict[str, int]]:
    base_passed = {tid for tid, st in base_cases.items() if st == "passed"}
    cand_passed = {tid for tid, st in cand_cases.items() if st == "passed"}
    regressions: list[Regression] = []

    for tid in sorted(base_passed):
        c_status = cand_cases.get(tid)
        if c_status is None:
            regressions.append(
                Regression(
                    test_id=tid,
                    category="missing",
                    base_status="passed",
                    candidate_status="missing",
                    detail="Passed on base but is absent from candidate JUnit report.",
                )
            )
        elif c_status == "skipped":
            regressions.append(
                Regression(
                    test_id=tid,
                    category="regressed_to_skipped",
                    base_status="passed",
                    candidate_status="skipped",
                    detail="Passed on base but was skipped on candidate.",
                )
            )
        elif c_status in ("failed", "error"):
            regressions.append(
                Regression(
                    test_id=tid,
                    category="regressed_to_failed",
                    base_status="passed",
                    candidate_status=c_status,
                    detail=f"Passed on base but ended as {c_status} on candidate.",
                )
            )

    for tid, status in sorted(cand_cases.items()):
        if tid not in base_passed and status in ("failed", "error"):
            regressions.append(Regression(
                tid, "candidate_failure", base_cases.get(tid, "missing"), status,
                f"Candidate ended as {status} outside the passing baseline.",
            ))

    summary = {
        "base_total": len(base_cases),
        "base_passed": len(base_passed),
        "candidate_total": len(cand_cases),
        "candidate_passed": len(cand_passed),
        "new_passed": len(cand_passed - base_passed),
        "regressions": len(regressions),
    }
    return regressions, summary


def format_text(status: str, summary: dict[str, int], regressions: list[Regression]) -> str:
    lines = [
        f"junit-diff: {status} (base_passed={summary['base_passed']}, "
        f"candidate_passed={summary['candidate_passed']}, new_passed={summary['new_passed']}, "
        f"regressions={summary['regressions']})"
    ]
    for r in regressions:
        lines.append(f"  [{r.category}] {r.test_id} — {r.detail}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Compare base vs candidate JUnit XML reports by test ID.")
    p.add_argument("--base", required=True, help="Path to base JUnit XML report.")
    p.add_argument("--candidate", required=True, help="Path to candidate JUnit XML report.")
    p.add_argument("--allow-empty-base", action="store_true", help="Do not error if base has 0 passing tests.")
    p.add_argument("--json", action="store_true", help="Emit JSON report.")
    p.add_argument("--warn-only", action="store_true", help="Exit 0 even when regressions are found.")
    return p


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        base_cases = parse_junit(Path(args.base))
        cand_cases = parse_junit(Path(args.candidate))
        regressions, summary = compare_reports(base_cases, cand_cases)
        if summary["base_passed"] == 0 and not args.allow_empty_base:
            raise RuntimeError("Base JUnit report has 0 passing tests (cannot certify no regressions).")
    except Exception as exc:
        if args.json:
            print(json.dumps({"status": "ERROR", "exit_code": 2, "error": str(exc), "regressions": []}, indent=2))
        else:
            print(f"junit-diff: ERROR — {exc}", file=sys.stderr)
        return 2

    status = "FLAG" if regressions else "PASS"
    exit_code = 0 if (not regressions or args.warn_only) else 1
    if args.json:
        print(
            json.dumps(
                {
                    "status": status,
                    "exit_code": exit_code,
                    "summary": summary,
                    "regressions": [asdict(r) for r in regressions],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(format_text(status, summary, regressions))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
