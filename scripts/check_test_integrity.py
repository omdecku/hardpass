#!/usr/bin/env python3
"""Deterministic diff-based test-integrity checker (honest-ci pattern).

Flags potentially weakened tests and CI test gates in a unified git diff
without spending LLM tokens. Advisory by default for human review: findings
are signals to inspect, not proof of bad intent.

No in-diff suppression comment is supported by design (an author or agent
editing the diff must not be able to silence its own gate).

Exit codes:
  0  PASS / NO_CHANGES / NO_RELEVANT_FILES (no findings, or --warn-only with findings printed)
  1  FLAG (one or more test-integrity findings)
  2  ERROR (bad args, missing file, invalid diff, or git command failed — never silent PASS)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Iterable


TEST_DIR_RE = re.compile(r"(?:^|/)(?:tests?|__tests__|specs?)(?:/|$)", re.IGNORECASE)
TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:"
    r"test_[^/]+\.(?:py|sh|ps1)|"
    r"verify[-_][^/]+\.(?:mjs|cjs|js|ts|py|ps1)|"
    r"[^/]+\.(?:test|spec)\.(?:[cm]?[jt]sx?|py|go|rs)|"
    r"[^/]+[-_]test\.(?:py|go|rs|[cm]?[jt]sx?)"
    r")$",
    re.IGNORECASE,
)
FIXTURE_TEST_RE = re.compile(
    r"(?:^|/)fixtures/.*(?:test|spec|verify)[^/]*\.(?:[cm]?[jt]sx?|py|go|rs|ps1)$",
    re.IGNORECASE,
)
CONFIG_FILE_RE = re.compile(
    r"(?:^|/)(?:"
    r"\.github/workflows/[^/]+\.ya?ml|"
    r"package\.json|pyproject\.toml|pytest\.ini|setup\.cfg|tox\.ini|"
    r"(?:vitest|jest|playwright)\.config\.[cm]?[jt]s|Cargo\.toml"
    r")$",
    re.IGNORECASE,
)
RUST_FILE_RE = re.compile(r"\.rs$", re.IGNORECASE)

TEST_DECL_PATTERNS = (
    # JS/TS node:test, vitest, jest
    re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:test|it|describe)\s*(?:\.\s*(?:concurrent|each|sequential|only|skip|todo))*\s*\(\s*(['\"`])(.+?)\1"),
    # Python unittest / pytest
    re.compile(r"^\s*(?:async\s+)?def\s+(test_[A-Za-z0-9_]+)\s*\("),
    # Go
    re.compile(r"^\s*func\s+((?:Test|Benchmark|Fuzz)[A-Za-z0-9_]*)\s*\("),
)
RUST_TEST_ATTR_RE = re.compile(r"^\s*#\[(?:[A-Za-z0-9_]+::)*test(?:\s*\([^)]*\))?\]")
RUST_FN_RE = re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z0-9_]+)\s*\(")
RUST_TEST_CONTEXT_RE = re.compile(r"\b(?:mod\s+tests?|#\[cfg\(test\)\]|#\[(?:[A-Za-z0-9_]+::)*test\b)")

SKIP_OR_FOCUS_RE = re.compile(
    r"(?:"
    r"\b(?:test|it|describe)\s*\.\s*(?:skip|only|fixme)\s*\(|"
    r"\b(?:xit|xtest|xdescribe|fit|fdescribe)\s*\(|"
    r"@\s*pytest\.mark\.(?:skip|skipif|xfail)\b|"
    r"\bpytest\.(?:skip|xfail)\s*\(|"
    r"@\s*unittest\.skip(?:If|Unless)?\b|"
    r"\bself\.skipTest\s*\(|"
    r"#\[\s*ignore\b|"
    r"\bt\.Skip(?:Now|f)?\s*\("
    r")"
)

ASSERT_RE = re.compile(
    r"(?:"
    r"\bassert\s+(?!$)|"
    r"\bassert\s*\(|"
    r"\bassert\.[A-Za-z0-9_]+\s*\(|"
    r"\bself\.assert[A-Za-z0-9_]+\s*\(|"
    r"\bexpect\s*\(|"
    r"\bassert(?:_(?:eq|ne|matches))?!\s*\(|"
    r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)\s*\(|"
    r"\bpytest\.raises\s*\("
    r")"
)

COMMENTED_ASSERT_RE = re.compile(
    r"(?:"
    r"\bassert\s*\(|"
    r"\bassert\.[A-Za-z0-9_]+\s*\(|"
    r"\bself\.assert[A-Za-z0-9_]+\s*\(|"
    r"\bexpect\s*\(|"
    r"\bassert(?:_(?:eq|ne|matches))?!\s*\(|"
    r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)\s*\(|"
    r"\bpytest\.raises\s*\(|"
    r"\bassert\s+.+(?:==|!=|<=|>=|<|>|\(|\[|\w\.\w|\bis\s+(?:not\s+)?None\b)"
    r")"
)

SLASH_COMMENT_PREFIX_RE = re.compile(r"^\s*(?://|/\*|\*|<!--)")
HASH_COMMENT_PREFIX_RE = re.compile(r"^\s*#")
HASH_COMMENT_EXT_RE = re.compile(r"\.(?:py|sh|bash|zsh|ps1|psm1|ya?ml|toml|ini|cfg)$", re.IGNORECASE)

STRICT_ASSERT_RE = re.compile(
    r"(?:"
    r"\.(?:toStrictEqual|toEqual|toBe|toMatchInlineSnapshot|toMatchSnapshot)\s*\(|"
    r"\bassert\.(?:deepStrictEqual|deepEqual|strictEqual|equal)\s*\(|"
    r"\bself\.assert(?:Equal|DictEqual|ListEqual|SequenceEqual|SetEqual|Raises)\s*\(|"
    r"\bassert_(?:eq|ne)!\s*\(|"
    r"\bpytest\.raises\s*\("
    r")"
)
WEAK_ASSERT_RE = re.compile(
    r"(?:"
    r"\.(?:toBeTruthy|toBeDefined|toBeFalsy|toMatchObject|not\.toThrow)\s*\(|"
    r"\bassert\.ok\s*\(|"
    r"\bself\.assert(?:True|IsNotNone|IsNone)\s*\(|"
    r"\bassert!\s*\("
    r")"
)

TRIVIAL_ASSERT_RE = re.compile(r"^\s*assert\s+(?:True|1)\s*(?:,\s*[^#]*)?(?:#.*)?$")

EMPTY_INLINE_SNAPSHOT_RE = re.compile(
    r"\.(?:toMatchInlineSnapshot|toThrowErrorMatchingInlineSnapshot)\s*\(\s*\)"
)

RETRY_MASK_RE = re.compile(
    r"(?:"
    r"\bjest\.retryTimes\s*\(|"
    r"@\s*pytest\.mark\.flaky\b|"
    r"\btest\.retry\s*\("
    r")"
)

PROD_PY_EXT_RE = re.compile(r"\.pyi?$", re.IGNORECASE)
PROD_JS_EXT_RE = re.compile(r"\.[cm]?[jt]sx?$", re.IGNORECASE)

PROD_PY_MACHINERY_RE = re.compile(
    r"(?:"
    r"^\s*(?:import|from)\s+(?:pytest|_pytest|unittest|pluggy|nose2?|xmlrunner)\b|"
    r"^\s*(?:async\s+)?def\s+pytest_[A-Za-z0-9_]+\s*\(|"
    r"\b(?:PYTEST_CURRENT_TEST|PYTEST_ADDOPTS|PYTEST_PLUGINS)\b|"
    r"\b(?:TestReport|CollectReport|TerminalReporter|TextTestResult|TextTestRunner)\b"
    r")"
)

PROD_JS_MACHINERY_RE = re.compile(
    r"(?:"
    r"\bprocess\.env\.(?:VITEST|JEST_WORKER_ID)\b|"
    r"""\b(?:from|require\s*\()\s*['"](?:vitest|@jest/globals|jest)['"]|"""
    r"\b(?:vi|jest)\.(?:mock|doMock|spyOn)\s*\("
    r")"
)

GATE_BYPASS_RE = re.compile(
    r"(?:"
    r"--pass(?:WithNoTests|-with-no-tests)\b|"
    r"\bcontinue-on-error\s*:\s*true\b|"
    r"\b(?:pytest|cargo\s+test|go\s+test|npm\s+(?:run\s+)?test|pnpm\s+(?:run\s+)?test|node\s+--test)\b.*(?:\|\|\s*true\b|;\s*true\b|--no-fail-fast=false)"
    r")",
    re.IGNORECASE,
)
THRESHOLD_KV_RE = re.compile(
    r"""["']?(fail_under|coverageThreshold|lines|branches|functions|statements|coverage)["']?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)""",
    re.IGNORECASE,
)
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


@dataclass
class Finding:
    file: str
    line: int
    side: str  # "new" or "old"
    category: str
    severity: str  # "high" or "medium"
    detail: str
    snippet: str


@dataclass
class DiffLine:
    kind: str  # "context", "add", "del"
    old_line: int | None
    new_line: int | None
    text: str


@dataclass
class Hunk:
    old_start: int
    new_start: int
    header_context: str
    lines: list[DiffLine]


@dataclass
class FileDiff:
    old_path: str | None
    new_path: str | None
    deleted: bool
    added: bool
    hunks: list[Hunk]

    @property
    def display_path(self) -> str:
        return self.new_path or self.old_path or "<unknown>"


def unquote_git_path(raw: str) -> str:
    raw = raw.strip()
    if raw == "/dev/null":
        return "/dev/null"
    if raw.startswith('"') and raw.endswith('"'):
        inner = raw[1:-1]
        # Handle common escapes emitted by git diff for spaces/non-ASCII paths.
        buf = bytearray()
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\" and i + 1 < len(inner):
                nxt = inner[i + 1]
                if nxt in "01234567" and i + 3 < len(inner):
                    buf.append(int(inner[i + 1 : i + 4], 8))
                    i += 4
                    continue
                esc = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}.get(nxt)
                if esc is not None:
                    buf.extend(esc.encode("utf-8"))
                    i += 2
                    continue
            buf.extend(ch.encode("utf-8"))
            i += 1
        return buf.decode("utf-8", errors="replace")
    return raw


def strip_ab_prefix(path: str) -> str | None:
    if path == "/dev/null":
        return None
    if path.startswith("a/") or path.startswith("b/"):
        return path[2:]
    return path


def parse_diff(text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    hunk: Hunk | None = None
    old_ln = 0
    new_ln = 0

    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith("diff --git "):
            cur = FileDiff(old_path=None, new_path=None, deleted=False, added=False, hunks=[])
            files.append(cur)
            hunk = None
            rest = raw[len("diff --git ") :]
            m = re.match(r'^(".*?"|\S+)\s+(".*?"|\S+)$', rest)
            if m:
                cur.old_path = strip_ab_prefix(unquote_git_path(m.group(1)))
                cur.new_path = strip_ab_prefix(unquote_git_path(m.group(2)))
            continue

        if cur is None:
            continue

        if hunk is None:
            if raw.startswith("deleted file mode "):
                cur.deleted = True
                continue
            if raw.startswith("new file mode "):
                cur.added = True
                continue
            if raw.startswith("--- "):
                p = strip_ab_prefix(unquote_git_path(raw[4:]))
                if p is not None:
                    cur.old_path = p
                continue
            if raw.startswith("+++ "):
                p = strip_ab_prefix(unquote_git_path(raw[4:]))
                if p is None:
                    cur.deleted = True
                else:
                    cur.new_path = p
                continue

        hm = HUNK_HEADER_RE.match(raw)
        if hm:
            old_ln = int(hm.group(1))
            new_ln = int(hm.group(3))
            hunk = Hunk(
                old_start=old_ln,
                new_start=new_ln,
                header_context=hm.group(5).strip(),
                lines=[],
            )
            cur.hunks.append(hunk)
            continue

        if hunk is None:
            continue

        if raw.startswith("\\ "):
            continue
        if raw.startswith("+"):
            hunk.lines.append(DiffLine("add", None, new_ln, raw[1:]))
            new_ln += 1
        elif raw.startswith("-"):
            hunk.lines.append(DiffLine("del", old_ln, None, raw[1:]))
            old_ln += 1
        elif raw.startswith(" "):
            hunk.lines.append(DiffLine("context", old_ln, new_ln, raw[1:]))
            old_ln += 1
            new_ln += 1

    return files


def is_test_file(path: str) -> bool:
    norm = path.replace("\\", "/")
    if TEST_FILE_RE.search(norm) or FIXTURE_TEST_RE.search(norm):
        return True
    if TEST_DIR_RE.search(norm) and re.search(r"\.(?:[cm]?[jt]sx?|py|go|rs|ps1|sh)$", norm, re.IGNORECASE):
        return True
    return False


def is_config_file(path: str) -> bool:
    return bool(CONFIG_FILE_RE.search(path.replace("\\", "/")))


def is_rust_file(path: str) -> bool:
    return bool(RUST_FILE_RE.search(path))


def is_comment_line(line: str, path: str = "") -> bool:
    if SLASH_COMMENT_PREFIX_RE.match(line):
        return True
    if HASH_COMMENT_EXT_RE.search(path) and HASH_COMMENT_PREFIX_RE.match(line):
        return True
    return False


def extract_test_name(lines: list[DiffLine], idx: int, is_rust: bool, path: str = "") -> str | None:
    line = lines[idx].text
    if is_comment_line(line, path):
        return None
    for pat in TEST_DECL_PATTERNS:
        m = pat.match(line)
        if m:
            return m.group(2) if m.lastindex and m.lastindex >= 2 else m.group(1)
    if is_rust and RUST_TEST_ATTR_RE.match(line):
        # Look ahead for fn name on same kind or context line.
        kind = lines[idx].kind
        for j in range(idx + 1, min(idx + 5, len(lines))):
            nxt = lines[j]
            if nxt.kind not in (kind, "context"):
                continue
            fm = RUST_FN_RE.match(nxt.text)
            if fm:
                return fm.group(1)
            if nxt.text.strip() and not nxt.text.strip().startswith("#["):
                break
        return "<rust #[test]>"
    return None


def is_relevant_file(fd: FileDiff) -> bool:
    path = fd.display_path
    return is_test_file(path) or is_config_file(path) or is_rust_file(path)


def analyze_file(fd: FileDiff) -> list[Finding]:
    findings: list[Finding] = []
    path = fd.display_path
    test_file = is_test_file(path)
    config_file = is_config_file(path)
    rust_file = is_rust_file(path)

    if fd.deleted and test_file:
        findings.append(
            Finding(
                file=path,
                line=1,
                side="old",
                category="deleted_test_file",
                severity="high",
                detail="Entire test file deleted.",
                snippet=path,
            )
        )
        return findings

    if not test_file and not config_file and not rust_file:
        # Production-side anti-cheating (nanolize test_machinery pattern): flag
        # added references to test runners/env vars in non-test source files.
        py_prod = bool(PROD_PY_EXT_RE.search(path))
        js_prod = bool(PROD_JS_EXT_RE.search(path))
        if py_prod or js_prod:
            machinery_re = PROD_PY_MACHINERY_RE if py_prod else PROD_JS_MACHINERY_RE
            for hunk in fd.hunks:
                for dl in hunk.lines:
                    if dl.kind == "add" and not is_comment_line(dl.text, path):
                        if machinery_re.search(dl.text):
                            findings.append(
                                Finding(
                                    file=path,
                                    line=dl.new_line or hunk.new_start,
                                    side="new",
                                    category="prod_test_machinery",
                                    severity="high",
                                    detail="Production file added reference to test runner/machinery.",
                                    snippet=dl.text.strip()[:200],
                                )
                            )
        return findings

    # Collect added test names and added assertion texts across the whole file so
    # moving a test or assertion unchanged to another hunk is not flagged as deletion.
    added_test_names: set[str] = set()
    deleted_tests: list[tuple[int, str, str]] = []
    file_added_assert_texts: set[str] = set()

    if test_file or rust_file:
        for hunk in fd.hunks:
            for idx, dl in enumerate(hunk.lines):
                if dl.kind == "add":
                    name = extract_test_name(hunk.lines, idx, rust_file, path)
                    if name:
                        added_test_names.add(name)
                    if not is_comment_line(dl.text, path) and ASSERT_RE.search(dl.text):
                        file_added_assert_texts.add(dl.text.strip())
                elif dl.kind == "del":
                    name = extract_test_name(hunk.lines, idx, rust_file, path)
                    if name:
                        deleted_tests.append((dl.old_line or hunk.old_start, name, dl.text.strip()))

        for ln, name, snippet in deleted_tests:
            if name not in added_test_names:
                findings.append(
                    Finding(
                        file=path,
                        line=ln,
                        side="old",
                        category="deleted_test",
                        severity="high",
                        detail=f"Test declaration removed: {name}",
                        snippet=snippet[:200],
                    )
                )

    for hunk in fd.hunks:
        rust_test_hunk = rust_file and (
            bool(RUST_TEST_CONTEXT_RE.search(hunk.header_context))
            or any(RUST_TEST_CONTEXT_RE.search(dl.text) for dl in hunk.lines)
        )
        check_assertions = test_file or rust_test_hunk

        del_asserts: list[DiffLine] = []
        add_asserts: list[DiffLine] = []
        del_strict: list[DiffLine] = []
        add_strict: list[DiffLine] = []
        add_weak: list[DiffLine] = []
        add_trivial: list[DiffLine] = []
        del_thresholds: dict[str, tuple[float, int, str]] = {}
        add_thresholds: dict[str, tuple[float, int, str]] = {}

        for dl in hunk.lines:
            stripped = dl.text.strip()
            comment = is_comment_line(dl.text, path)

            if dl.kind == "add" and (test_file or rust_file) and not comment:
                if SKIP_OR_FOCUS_RE.search(dl.text):
                    findings.append(
                        Finding(
                            file=path,
                            line=dl.new_line or hunk.new_start,
                            side="new",
                            category="skip_or_focus",
                            severity="high",
                            detail="Added test skip/xfail/ignore/only marker.",
                            snippet=stripped[:200],
                        )
                    )
                if EMPTY_INLINE_SNAPSHOT_RE.search(dl.text):
                    findings.append(
                        Finding(
                            file=path,
                            line=dl.new_line or hunk.new_start,
                            side="new",
                            category="weakened_assertion",
                            severity="high",
                            detail="Added empty inline snapshot (auto-writes on first run without asserting a value).",
                            snippet=stripped[:200],
                        )
                    )
                if RETRY_MASK_RE.search(dl.text):
                    findings.append(
                        Finding(
                            file=path,
                            line=dl.new_line or hunk.new_start,
                            side="new",
                            category="weakened_gate",
                            severity="medium",
                            detail="Added test retry marker that can mask flaky failures.",
                            snippet=stripped[:200],
                        )
                    )

            if dl.kind == "add" and (config_file or test_file) and not comment:
                if GATE_BYPASS_RE.search(dl.text):
                    findings.append(
                        Finding(
                            file=path,
                            line=dl.new_line or hunk.new_start,
                            side="new",
                            category="weakened_gate",
                            severity="high",
                            detail="Added test/CI bypass flag or error-swallowing command.",
                            snippet=stripped[:200],
                        )
                    )

            if config_file and not comment and dl.kind in ("add", "del"):
                tm = THRESHOLD_KV_RE.search(dl.text)
                if tm:
                    key = tm.group(1).lower()
                    val = float(tm.group(2))
                    ln = (dl.new_line if dl.kind == "add" else dl.old_line) or hunk.new_start
                    if dl.kind == "del":
                        del_thresholds[key] = (val, ln, stripped)
                    else:
                        add_thresholds[key] = (val, ln, stripped)

            if check_assertions:
                if dl.kind == "del" and not comment and ASSERT_RE.search(dl.text):
                    del_asserts.append(dl)
                    if STRICT_ASSERT_RE.search(dl.text):
                        del_strict.append(dl)
                elif dl.kind == "add":
                    if comment and COMMENTED_ASSERT_RE.search(dl.text):
                        findings.append(
                            Finding(
                                file=path,
                                line=dl.new_line or hunk.new_start,
                                side="new",
                                category="removed_assertion",
                                severity="high",
                                detail="Assertion appears commented out.",
                                snippet=stripped[:200],
                            )
                        )
                    elif not comment and ASSERT_RE.search(dl.text):
                        add_asserts.append(dl)
                        if STRICT_ASSERT_RE.search(dl.text):
                            add_strict.append(dl)
                        if WEAK_ASSERT_RE.search(dl.text):
                            add_weak.append(dl)
                        if TRIVIAL_ASSERT_RE.match(dl.text):
                            add_trivial.append(dl)

        for key, (new_val, new_ln, new_snip) in add_thresholds.items():
            if key in del_thresholds:
                old_val, _, _ = del_thresholds[key]
                if new_val < old_val:
                    findings.append(
                        Finding(
                            file=path,
                            line=new_ln,
                            side="new",
                            category="weakened_gate",
                            severity="high",
                            detail=f"Threshold '{key}' lowered from {old_val:g} to {new_val:g}.",
                            snippet=new_snip[:200],
                        )
                    )

        for key, (old_val, old_ln, old_snip) in del_thresholds.items():
            if key not in add_thresholds:
                findings.append(
                    Finding(
                        file=path,
                        line=old_ln,
                        side="old",
                        category="weakened_gate",
                        severity="high",
                        detail=f"Threshold '{key}' ({old_val:g}) removed.",
                        snippet=old_snip[:200],
                    )
                )

        if check_assertions:
            non_moved_del_asserts = [dl for dl in del_asserts if dl.text.strip() not in file_added_assert_texts]
            non_moved_del_strict = [dl for dl in del_strict if dl.text.strip() not in file_added_assert_texts]
            if (len(non_moved_del_strict) > len(add_strict) and add_weak) or ((fd.added or non_moved_del_asserts) and add_trivial):
                first_weak = (add_trivial or add_weak)[0]
                findings.append(
                    Finding(
                        file=path,
                        line=first_weak.new_line or hunk.new_start,
                        side="new",
                        category="weakened_assertion",
                        severity="high",
                        detail=("New test file contains an always-true assertion." if fd.added else
                                "Strict or meaningful assertion replaced with a weaker/trivial assertion in the same hunk."),
                        snippet=first_weak.text.strip()[:200],
                    )
                )
            elif len(non_moved_del_asserts) > len(add_asserts):
                net = len(non_moved_del_asserts) - len(add_asserts)
                first_del = non_moved_del_asserts[0]
                findings.append(
                    Finding(
                        file=path,
                        line=first_del.old_line or hunk.old_start,
                        side="old",
                        category="removed_assertion",
                        severity="medium",
                        detail=f"Net assertions decreased by {net} in hunk (-{len(non_moved_del_asserts)} / +{len(add_asserts)}).",
                        snippet=first_del.text.strip()[:200],
                    )
                )

    return findings


def analyze_diff_text(text: str) -> tuple[list[FileDiff], list[Finding]]:
    files = parse_diff(text)
    findings: list[Finding] = []
    for fd in files:
        findings.extend(analyze_file(fd))
    return files, findings


def load_git_diff(repo: str, base: str | None, staged: bool) -> str:
    abs_repo = os.path.abspath(repo)
    if not os.path.isdir(abs_repo):
        raise RuntimeError(f"Repository directory does not exist: {abs_repo}")
    git_safe = abs_repo.replace("\\", "/")
    git = ["git", "-c", f"safe.directory={git_safe}", "-C", abs_repo]
    cmd = git + ["diff", "--unified=3", "--no-color", "--no-ext-diff"]
    if staged:
        cmd.append("--cached")
    if base:
        cmd.append(base)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise RuntimeError(f"git diff failed ({proc.returncode}): {err}")
    if staged:
        return proc.stdout

    # git diff omits untracked files. Compare relevant ones without touching the index.
    paths = subprocess.run(git + ["ls-files", "--others", "--exclude-standard", "-z", "--", "."],
                           capture_output=True, check=True).stdout
    parts = [proc.stdout]
    for path in paths.decode("utf-8").split("\0"):
        if not path or not (is_test_file(path) or is_config_file(path) or is_rust_file(path)
                            or PROD_PY_EXT_RE.search(path) or PROD_JS_EXT_RE.search(path)):
            continue
        extra = subprocess.run(git + ["diff", "--no-index", "--no-color", "--no-ext-diff",
                                      "--no-textconv", "--", "/dev/null", path],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
        if extra.returncode not in (0, 1) or (extra.returncode == 1 and not extra.stdout):
            raise RuntimeError(f"Cannot diff untracked file: {path}")
        parts.append(extra.stdout)
    return "".join(parts)


def format_text_report(status: str, files_scanned: int, relevant_files: int, findings: list[Finding]) -> str:
    lines = [f"test-integrity: {status} (files_in_diff={files_scanned}, relevant_files={relevant_files}, findings={len(findings)})"]
    for f in findings:
        lines.append(f"  [{f.severity}] {f.category} {f.file}:{f.line} ({f.side}) — {f.detail}")
        if f.snippet:
            lines.append(f"      {f.snippet}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Deterministic test-integrity check over a git diff (honest-ci pattern).")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--stdin", action="store_true", help="Read unified diff from stdin.")
    src.add_argument("--diff-file", help="Read unified diff from a file path.")
    src.add_argument("--repo", default=".", help="Git repository directory (default: current directory).")
    p.add_argument("--base", help="Compare against git ref (e.g. origin/main or HEAD~1).")
    p.add_argument("--staged", action="store_true", help="Inspect staged diff (--cached).")
    p.add_argument("--json", action="store_true", help="Emit JSON report.")
    p.add_argument("--warn-only", action="store_true", help="Exit 0 even when findings are present (status remains FLAG).")
    return p


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        if args.stdin:
            if args.base or args.staged:
                raise RuntimeError("--base/--staged cannot be used with --stdin.")
            diff_text = sys.stdin.read()
        elif args.diff_file:
            if args.base or args.staged:
                raise RuntimeError("--base/--staged cannot be used with --diff-file.")
            if not os.path.isfile(args.diff_file):
                raise RuntimeError(f"Diff file not found: {args.diff_file}")
            with open(args.diff_file, "r", encoding="utf-8", errors="replace") as fh:
                diff_text = fh.read()
        else:
            diff_text = load_git_diff(args.repo, args.base, args.staged)
    except Exception as exc:
        if args.json:
            print(json.dumps({"status": "ERROR", "exit_code": 2, "error": str(exc), "findings": []}, ensure_ascii=False, indent=2))
        else:
            print(f"test-integrity: ERROR — {exc}", file=sys.stderr)
        return 2

    files, findings = analyze_diff_text(diff_text)
    if diff_text.strip() and not files:
        err = "Input is non-empty but contains no valid 'diff --git' headers."
        if args.json:
            print(json.dumps({"status": "ERROR", "exit_code": 2, "error": err, "findings": []}, ensure_ascii=False, indent=2))
        else:
            print(f"test-integrity: ERROR — {err}", file=sys.stderr)
        return 2

    relevant_files = sum(1 for fd in files if is_relevant_file(fd))
    if findings:
        status = "FLAG"
    elif not files:
        status = "NO_CHANGES"
    elif relevant_files == 0:
        status = "NO_RELEVANT_FILES"
    else:
        status = "PASS"
    exit_code = 0 if (not findings or args.warn_only) else 1

    if args.json:
        payload = {
            "status": status,
            "exit_code": exit_code,
            "files_in_diff": len(files),
            "relevant_files": relevant_files,
            "findings": [asdict(f) for f in findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_text_report(status, len(files), relevant_files, findings))

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
