#!/usr/bin/env python3
"""Executable test-validity checker (knockout pattern inspired by NVlabs/nanolize).

Measures whether the test suite actually notices when each changed Python or
JS/TS function is broken in an isolated temporary copy of the candidate tree.
Never modifies the working tree; advisory by default; zero external deps.

Per-function outcomes:
  DETECTED             Test command failed AND the knocked-out function was reached.
  SWALLOWED            Function was reached and raised, yet tests stayed green.
  NOT_REACHED          Tests stayed green and never called the changed function.
  IMPORT_OR_LOAD_ERROR Tests failed without reaching the function (e.g. import/load error).
  TIMEOUT              Test command exceeded --timeout seconds.

Exit codes:
  0  PASS / NO_CHANGED_FUNCTIONS (all tested functions DETECTED, or --warn-only)
  1  FLAG (one or more functions NOT_REACHED, SWALLOWED, IMPORT_OR_LOAD_ERROR, or TIMEOUT)
  2  ERROR / CONTROL_FAILED (bad args, git failure, or pristine control run failed)
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "target", "dist",
    "build", ".tox", ".nox", ".eggs",
})

TEST_DIR_RE = re.compile(r"(?:^|/)(?:tests?|__tests__|specs?)(?:/|$)", re.IGNORECASE)
TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.py|verify[-_][^/]+\.[cm]?[jt]sx?|[^/]+\.(?:test|spec)\.[cm]?[jt]sx?)$",
    re.IGNORECASE,
)
JS_EXTS = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
JS_KEYWORDS = frozenset({
    "if", "for", "while", "switch", "catch", "with", "function", "class",
    "return", "else", "try", "finally", "do", "new", "typeof", "delete", "void",
})
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

JS_KNOCKOUT_HELPER = (
    "\n/* eslint-disable */\n"
    "function _cktKnockout() {\n"
    "  var g = Object(globalThis), p = g.process, env = p && p.env ? p.env : {};\n"
    "  if (env._CKT_IMPORT_GUARD === '1' && env._CKT_ROOT) {\n"
    "    var root = String(env._CKT_ROOT).split('\\\\').join('/').toLowerCase();\n"
    "    var lines = String(new Error().stack || '').split('\\n').slice(2);\n"
    "    for (var i = 0; i < lines.length; i++) {\n"
    "      var l = lines[i].trim(), low = l.split('\\\\').join('/').toLowerCase();\n"
    "      try { low = decodeURI(low); } catch (_) {}\n"
    "      var isTop = /^at\\s+(?:file:\\/\\/\\/|[a-z]:|\\/|object\\.<anonymous>)/i.test(l);\n"
    "      var isTest = /(?:\\.test\\.|\\.spec\\.|\\/tests?\\/|\\/__tests__\\/|verify-[^/]+\\.)/.test(low);\n"
    "      if (isTop && low.indexOf(root) !== -1 && !isTest) return;\n"
    "    }\n"
    "  }\n"
    "  if (env._CKT_MARKER_FILE) {\n"
    "    try {\n"
    "      var fs = (p && p.getBuiltinModule) ? p.getBuiltinModule('fs') : null;\n"
    "      if (!fs && typeof require === 'function') fs = require('fs');\n"
    "      if (fs) fs.appendFileSync(env._CKT_MARKER_FILE, '1');\n"
    "    } catch (_) {}\n"
    "  }\n"
    "  throw new Error('__CKT_KNOCKED_OUT__');\n"
    "}\n"
)

KNOCKOUT_RUNTIME = """import os as _os
import sys as _sys


def knockout():
    if _os.environ.get("_CKT_IMPORT_GUARD") == "1":
        _root = _os.path.realpath(_os.environ.get("_CKT_ROOT", "")).replace("\\\\", "/")
        _f = _sys._getframe(1)
        while _f is not None:
            if _f.f_code.co_name == "<module>":
                _fn = _os.path.realpath(_f.f_code.co_filename).replace("\\\\", "/")
                _base = _os.path.basename(_fn).lower()
                _is_test = (
                    _base.startswith("test_")
                    or _base.endswith("_test.py")
                    or "/tests/" in _fn.lower()
                    or "/test/" in _fn.lower()
                )
                if _root and _fn.startswith(_root) and not _is_test and _base != "__main__.py":
                    return
            _f = _f.f_back
    _marker = _os.environ.get("_CKT_MARKER_FILE")
    if _marker:
        try:
            with open(_marker, "a", encoding="utf-8") as _fh:
                _fh.write("1")
        except OSError:
            pass
    raise RuntimeError("__CKT_KNOCKED_OUT__")
"""


@dataclass
class TargetFunction:
    file: str
    qualname: str
    lineno: int
    end_lineno: int
    insert_lineno: int
    insert_col: int
    is_oneliner: bool
    lang: str = "python"
    body_offset: int = -1
    expr_end: int = -1


@dataclass
class KnockoutResult:
    file: str
    qualname: str
    lineno: int
    status: str  # DETECTED, SWALLOWED, NOT_REACHED, IMPORT_OR_LOAD_ERROR, TIMEOUT
    exit_code: int | None
    marker_hit: bool
    detail: str


def is_test_source(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    if norm.lower().endswith(".d.ts"):
        return True
    return bool(TEST_FILE_RE.search(norm) or TEST_DIR_RE.search(norm))


def source_language(rel_path: str) -> str | None:
    low = rel_path.lower()
    if low.endswith(".py"):
        return "python"
    if low.endswith(JS_EXTS) and not low.endswith(".d.ts"):
        return "js"
    return None


def parse_changed_lines(diff_text: str) -> dict[str, set[int]]:
    """Return {posix_rel_path: set of added/modified 1-indexed new line numbers}."""
    changed: dict[str, set[int]] = {}
    cur_path: str | None = None
    new_ln = 0
    in_hunk = False

    for raw in diff_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw.startswith("diff --git "):
            cur_path = None
            in_hunk = False
            continue
        if raw.startswith("+++ "):
            p = raw[4:].strip()
            if p == "/dev/null":
                cur_path = None
            else:
                if p.startswith('"') and p.endswith('"'):
                    p = p[1:-1]
                if p.startswith("b/"):
                    p = p[2:]
                cur_path = p.replace("\\", "/")
            continue
        hm = HUNK_RE.match(raw)
        if hm and cur_path is not None:
            new_ln = int(hm.group(1))
            in_hunk = True
            continue
        if not in_hunk or cur_path is None:
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            changed.setdefault(cur_path, set()).add(new_ln)
            new_ln += 1
        elif raw.startswith(" "):
            new_ln += 1
        # '-' lines do not advance new_ln

    return changed


def _is_stub_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in node.decorator_list:
        name = dec.id if isinstance(dec, ast.Name) else (dec.attr if isinstance(dec, ast.Attribute) else "")
        if name in ("overload", "abstractmethod"):
            return True
    body = list(node.body)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if not body:
        return True
    if len(body) == 1:
        stmt = body[0]
        if isinstance(stmt, ast.Pass):
            return True
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
            return True
    return False


def _first_exec_stmt(node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.stmt:
    if (
        len(node.body) > 1
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    ):
        return node.body[1]
    return node.body[0]


def find_target_functions(
    repo_root: Path,
    rel_path: str,
    changed_lines: set[int] | None,
) -> list[TargetFunction]:
    """Find changed (or all, if changed_lines is None) non-stub Python functions in rel_path."""
    full = repo_root / rel_path
    if not full.is_file() or full.is_symlink():
        return []
    try:
        source = full.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel_path)
    except (OSError, SyntaxError, ValueError):
        return []

    all_funcs: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []

    def walk(body: list[ast.stmt], prefix: str) -> None:
        for stmt in body:
            if isinstance(stmt, ast.ClassDef):
                nxt = f"{prefix}.{stmt.name}" if prefix else stmt.name
                walk(stmt.body, nxt)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qn = f"{prefix}.{stmt.name}" if prefix else stmt.name
                all_funcs.append((qn, stmt))
                walk(stmt.body, f"{qn}.<locals>")

    walk(tree.body, "")

    selected: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []
    if changed_lines is None:
        selected = [(qn, fn) for qn, fn in all_funcs if not _is_stub_function(fn)]
    else:
        chosen_ids: set[int] = set()
        for ln in sorted(changed_lines):
            enclosing = [
                (qn, fn)
                for qn, fn in all_funcs
                if fn.lineno <= ln <= (fn.end_lineno or fn.lineno) and not _is_stub_function(fn)
            ]
            if not enclosing:
                continue
            # Pick innermost function enclosing the changed line.
            innermost = min(enclosing, key=lambda pair: (pair[1].end_lineno or pair[1].lineno) - pair[1].lineno)
            if id(innermost[1]) not in chosen_ids:
                chosen_ids.add(id(innermost[1]))
                selected.append(innermost)

    targets: list[TargetFunction] = []
    for qn, fn in selected:
        stmt = _first_exec_stmt(fn)
        targets.append(
            TargetFunction(
                file=rel_path,
                qualname=qn,
                lineno=fn.lineno,
                end_lineno=fn.end_lineno or fn.lineno,
                insert_lineno=stmt.lineno,
                insert_col=stmt.col_offset,
                is_oneliner=(stmt.lineno == fn.lineno),
            )
        )
    return targets


def _mask_js_noncode(source: str) -> str:
    """Replace comments and string/template literals with spaces while preserving newlines."""
    out = list(source)
    n = len(source)
    i = 0
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            while i < n and source[i] != "\n":
                out[i] = " "
                i += 1
        elif ch == "/" and nxt == "*":
            out[i] = " "
            out[i + 1] = " "
            i += 2
            while i < n and not (source[i] == "*" and i + 1 < n and source[i + 1] == "/"):
                if source[i] != "\n":
                    out[i] = " "
                i += 1
            if i + 1 < n:
                out[i] = " "
                out[i + 1] = " "
                i += 2
        elif ch in ("'", '"', "`"):
            quote = ch
            out[i] = " "
            i += 1
            while i < n and source[i] != quote:
                if source[i] == "\\" and i + 1 < n:
                    if source[i] != "\n":
                        out[i] = " "
                    i += 1
                if i < n and source[i] != "\n":
                    out[i] = " "
                i += 1
            if i < n:
                out[i] = " "
                i += 1
        else:
            i += 1
    return "".join(out)


def _find_matching_brace(masked: str, open_pos: int) -> int:
    depth = 0
    for idx in range(open_pos, len(masked)):
        ch = masked[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return idx
    return -1


JS_FN_DECL_RE = re.compile(
    r"(?:^|[;\n}])\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\([^)]*\)\s*(?::[^{;]+)?\{",
    re.MULTILINE,
)
JS_ARROW_RE = re.compile(
    r"(?:^|[;\n}])\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)(?:\s*:[^=]+)?\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>\s*(\{|[^\n;]+)",
    re.MULTILINE,
)
JS_METHOD_RE = re.compile(
    r"^\s*(?:(?:public|private|protected|static|async|get|set)\s+)*([A-Za-z_$][\w$]*)\s*(?:<[^>]*>)?\s*\([^)]*\)\s*(?::[^{;]+)?\{",
    re.MULTILINE,
)
JS_SUPER_RE = re.compile(r"^\s*super\s*\([^)]*\)\s*;?")
JS_DIRECTIVE_RE = re.compile(r"""^\s*['"]use\s+[^'"]+['"]\s*;?""")


def find_js_target_functions(
    repo_root: Path,
    rel_path: str,
    changed_lines: set[int] | None,
) -> list[TargetFunction]:
    """Find changed (or all) non-empty JS/TS functions via comment/string-masked scan."""
    full = repo_root / rel_path
    if not full.is_file() or full.is_symlink():
        return []
    try:
        source = full.read_text(encoding="utf-8")
    except OSError:
        return []

    masked = _mask_js_noncode(source)
    candidates: list[TargetFunction] = []
    seen_spans: set[tuple[int, int]] = set()

    def line_of(pos: int) -> int:
        return source.count("\n", 0, pos) + 1

    def add_block(name: str, match_start: int, open_brace: int) -> None:
        close_brace = _find_matching_brace(masked, open_brace)
        if close_brace == -1:
            return
        if not masked[open_brace + 1 : close_brace].strip():
            return
        span = (open_brace, close_brace)
        if span in seen_spans:
            return
        seen_spans.add(span)
        body_pos = open_brace + 1
        inner = source[body_pos:close_brace]
        dm = JS_DIRECTIVE_RE.match(inner)
        if dm:
            body_pos += dm.end()
            inner = source[body_pos:close_brace]
        if name == "constructor":
            sm = JS_SUPER_RE.match(inner)
            if sm:
                body_pos += sm.end()
        candidates.append(
            TargetFunction(
                file=rel_path,
                qualname=name,
                lineno=line_of(match_start),
                end_lineno=line_of(close_brace),
                insert_lineno=line_of(body_pos),
                insert_col=0,
                is_oneliner=False,
                lang="js",
                body_offset=body_pos,
            )
        )

    for m in JS_FN_DECL_RE.finditer(masked):
        add_block(m.group(1), m.start(1), m.end() - 1)

    for m in JS_ARROW_RE.finditer(masked):
        name = m.group(1)
        body_tok = m.group(2)
        if body_tok == "{":
            add_block(name, m.start(1), m.end(2) - 1)
        else:
            expr_start, expr_end = m.start(2), m.end(2)
            while expr_end > expr_start and source[expr_end - 1].isspace():
                expr_end -= 1
            if expr_end > expr_start and (expr_start, expr_end) not in seen_spans:
                seen_spans.add((expr_start, expr_end))
                candidates.append(
                    TargetFunction(
                        file=rel_path,
                        qualname=name,
                        lineno=line_of(m.start(1)),
                        end_lineno=line_of(expr_end),
                        insert_lineno=line_of(expr_start),
                        insert_col=0,
                        is_oneliner=True,
                        lang="js",
                        body_offset=expr_start,
                        expr_end=expr_end,
                    )
                )

    for m in JS_METHOD_RE.finditer(masked):
        name = m.group(1)
        if name in JS_KEYWORDS:
            continue
        add_block(name, m.start(1), m.end() - 1)

    candidates.sort(key=lambda t: (t.lineno, t.body_offset))
    if changed_lines is None:
        return candidates

    selected: list[TargetFunction] = []
    chosen: set[tuple[int, int]] = set()
    for ln in sorted(changed_lines):
        enclosing = [t for t in candidates if t.lineno <= ln <= t.end_lineno]
        if not enclosing:
            continue
        innermost = min(enclosing, key=lambda t: t.end_lineno - t.lineno)
        key = (innermost.lineno, innermost.body_offset)
        if key not in chosen:
            chosen.add(key)
            selected.append(innermost)
    return selected


def inject_js_knockout(source: str, target: TargetFunction) -> str:
    """Inject _cktKnockout() into a JS/TS function without shifting earlier line numbers."""
    if target.expr_end != -1:
        expr = source[target.body_offset : target.expr_end]
        mutated = source[: target.body_offset] + f"(_cktKnockout(), ({expr}))" + source[target.expr_end :]
    else:
        mutated = source[: target.body_offset] + " _cktKnockout(); " + source[target.body_offset :]
    return mutated + JS_KNOCKOUT_HELPER


def inject_knockout(source: str, target: TargetFunction) -> str:
    """Inject knockout call into a Python or JS/TS function."""
    if target.lang == "js":
        return inject_js_knockout(source, target)
    lines = source.splitlines(keepends=True)
    idx = target.insert_lineno - 1
    if idx < 0 or idx >= len(lines):
        raise ValueError(f"Line {target.insert_lineno} out of range for {target.file}")

    call_stmt = "__import__('_ckt_rt').knockout()"
    if target.is_oneliner:
        raw = lines[idx]
        nl = "\r\n" if raw.endswith("\r\n") else ("\n" if raw.endswith("\n") else "")
        content = raw[: len(raw) - len(nl)] if nl else raw
        body_part = content[target.insert_col :]
        head_part = content[: target.insert_col]
        base_indent = len(content) - len(content.lstrip(" \t"))
        body_indent = " " * (base_indent + 4)
        lines[idx] = f"{head_part.rstrip()}{nl}{body_indent}{call_stmt}{nl}{body_indent}{body_part}{nl}"
    else:
        indent = " " * target.insert_col
        lines.insert(idx, f"{indent}{call_stmt}\n")

    return "".join(lines)


def copy_candidate_tree(src: Path, dst: Path) -> None:
    """Copy candidate files into temp dir, skipping heavy/private dirs and symlinks."""
    for root, dirs, files in os.walk(src, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not (Path(root) / d).is_symlink()]
        rel_root = Path(root).relative_to(src)
        target_dir = dst / rel_root
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in files:
            src_file = Path(root) / name
            if src_file.is_symlink():
                continue
            try:
                shutil.copy2(src_file, target_dir / name)
            except OSError:
                continue


def split_command(cmd: str) -> list[str]:
    if os.name == "nt":
        tokens = shlex.split(cmd, posix=False)
        return [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in ('"', "'") else t for t in tokens]
    return shlex.split(cmd, posix=True)


def run_test_cmd(argv: list[str], cwd: Path, timeout: int, env_extra: dict[str, str]) -> tuple[int | None, str]:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **env_extra}
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        out = (proc.stderr or proc.stdout or "").strip()
        return proc.returncode, out[:400]
    except subprocess.TimeoutExpired:
        return None, f"Timed out after {timeout}s"


def load_git_diff(repo: Path, base: str | None, staged: bool) -> str:
    abs_repo = str(repo.resolve())
    git_safe = abs_repo.replace("\\", "/")
    git = ["git", "-c", f"safe.directory={git_safe}", "-C", abs_repo]
    cmd = git + ["diff", "--unified=0", "--no-color", "--no-ext-diff"]
    if staged:
        # Trials copy the worktree, so refuse to certify a different index.
        for query in (["diff-files", "--name-only", "-z", "--", "."],
                      ["ls-files", "--others", "--exclude-standard", "-z", "--", "."]):
            if subprocess.run(git + query, capture_output=True, check=True).stdout:
                raise RuntimeError("--staged requires a matching worktree (unstaged or untracked files found).")
        cmd.append("--cached")
    if base:
        cmd.append(base)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise RuntimeError(f"git diff failed ({proc.returncode}): {err}")
    return proc.stdout


def evaluate_targets(
    repo: Path,
    targets: list[TargetFunction],
    cmd_argv: list[str],
    timeout: int,
    import_guard: bool,
) -> tuple[bool, str, list[KnockoutResult]]:
    """Run control + per-function knockouts in a single temp copy (restoring each file after its trial)."""
    with tempfile.TemporaryDirectory(prefix="ckt_") as tmp:
        work = Path(tmp) / "work"
        copy_candidate_tree(repo, work)

        ctrl_code, ctrl_out = run_test_cmd(cmd_argv, work, timeout, {})
        if ctrl_code != 0:
            reason = f"Control test run failed (exit={ctrl_code}): {ctrl_out}"
            return False, reason, []

        rt_dir = Path(tmp) / "rt"
        rt_dir.mkdir(parents=True, exist_ok=True)
        (rt_dir / "_ckt_rt.py").write_text(KNOCKOUT_RUNTIME, encoding="utf-8")
        existing_pp = os.environ.get("PYTHONPATH", "")
        rt_pp = os.pathsep.join([str(rt_dir), existing_pp]) if existing_pp else str(rt_dir)

        results: list[KnockoutResult] = []
        for idx, target in enumerate(targets):
            target_file = work / target.file
            original_text = target_file.read_text(encoding="utf-8")
            marker_path = Path(tmp) / f"marker_{idx}.txt"
            try:
                mutated = inject_knockout(original_text, target)
                target_file.write_text(mutated, encoding="utf-8")
                rc, snippet = run_test_cmd(
                    cmd_argv,
                    work,
                    timeout,
                    {
                        "PYTHONPATH": rt_pp,
                        "_CKT_MARKER_FILE": str(marker_path),
                        "_CKT_IMPORT_GUARD": "1" if import_guard else "0",
                        "_CKT_ROOT": str(work),
                    },
                )
            finally:
                target_file.write_text(original_text, encoding="utf-8")

            marker_hit = marker_path.exists() and marker_path.stat().st_size > 0
            if rc is None:
                status, detail = "TIMEOUT", snippet
            elif rc != 0 and marker_hit:
                status, detail = "DETECTED", f"Tests failed (exit={rc}) after function was reached."
            elif rc != 0 and not marker_hit:
                status, detail = "IMPORT_OR_LOAD_ERROR", f"Tests failed (exit={rc}) without reaching function."
            elif rc == 0 and marker_hit:
                status, detail = "SWALLOWED", "Function raised knockout error, but tests still exited 0."
            else:
                status, detail = "NOT_REACHED", "Tests exited 0 and never executed this function."

            results.append(
                KnockoutResult(
                    file=target.file,
                    qualname=target.qualname,
                    lineno=target.lineno,
                    status=status,
                    exit_code=rc,
                    marker_hit=marker_hit,
                    detail=detail,
                )
            )
        return True, "", results


def format_text(status: str, total_found: int, capped: bool, results: list[KnockoutResult]) -> str:
    note = f" (capped at {len(results)}/{total_found})" if capped else ""
    lines = [f"changed-code-tested: {status} (checked={len(results)}{note})"]
    for r in results:
        lines.append(f"  [{r.status}] {r.file}:{r.lineno} {r.qualname} — {r.detail}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Advisory knockout checker for changed Python functions.")
    p.add_argument("--repo", default=".", help="Repository directory (default: current directory).")
    p.add_argument("--base", help="Git ref to diff against (e.g. origin/main or HEAD~1).")
    p.add_argument("--staged", action="store_true", help="Inspect staged diff (--cached).")
    p.add_argument("--diff-file", help="Read unified diff from file instead of running git diff.")
    p.add_argument("--files", nargs="+", help="Explicit relative Python files to check (all non-stub functions).")
    p.add_argument("--cmd", required=True, help="Test command to run in the isolated temp copy.")
    p.add_argument("--max-functions", type=int, default=10, help="Max changed functions to test (default: 10).")
    p.add_argument("--timeout", type=int, default=30, help="Per-run timeout in seconds (default: 30).")
    p.add_argument("--no-import-guard", action="store_true", help="Disable module-load import-time guard.")
    p.add_argument("--json", action="store_true", help="Emit JSON report.")
    p.add_argument("--warn-only", action="store_true", help="Exit 0 even when unprotected functions are found.")
    return p


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    repo = Path(args.repo).resolve()
    try:
        if args.max_functions < 1:
            raise RuntimeError("--max-functions must be positive.")
        if args.staged and (args.files or args.diff_file):
            raise RuntimeError("--staged cannot be combined with --files or --diff-file.")
        if not repo.is_dir():
            raise RuntimeError(f"Repository directory does not exist: {repo}")
        cmd_argv = split_command(args.cmd)
        if not cmd_argv:
            raise RuntimeError("--cmd cannot be empty.")

        all_targets: list[TargetFunction] = []
        if args.files:
            for rel in args.files:
                norm = rel.replace("\\", "/")
                lang = source_language(norm)
                if lang == "python" and not is_test_source(norm):
                    all_targets.extend(find_target_functions(repo, norm, None))
                elif lang == "js" and not is_test_source(norm):
                    all_targets.extend(find_js_target_functions(repo, norm, None))
        else:
            if args.diff_file:
                if not os.path.isfile(args.diff_file):
                    raise RuntimeError(f"Diff file not found: {args.diff_file}")
                diff_text = Path(args.diff_file).read_text(encoding="utf-8", errors="replace")
            else:
                diff_text = load_git_diff(repo, args.base, args.staged)
            changed = parse_changed_lines(diff_text)
            for rel, lines in sorted(changed.items()):
                lang = source_language(rel)
                if lang == "python" and not is_test_source(rel):
                    all_targets.extend(find_target_functions(repo, rel, lines))
                elif lang == "js" and not is_test_source(rel):
                    all_targets.extend(find_js_target_functions(repo, rel, lines))
    except Exception as exc:
        if args.json:
            print(json.dumps({"status": "ERROR", "exit_code": 2, "error": str(exc), "results": []}, indent=2))
        else:
            print(f"changed-code-tested: ERROR — {exc}", file=sys.stderr)
        return 2

    if not all_targets:
        if args.json:
            print(json.dumps({"status": "NO_CHANGED_FUNCTIONS", "exit_code": 0, "total_found": 0, "results": []}, indent=2))
        else:
            print("changed-code-tested: NO_CHANGED_FUNCTIONS (checked=0)")
        return 0

    capped = len(all_targets) > args.max_functions
    selected = all_targets[: args.max_functions]
    ok, err, results = evaluate_targets(repo, selected, cmd_argv, args.timeout, not args.no_import_guard)
    if not ok:
        if args.json:
            print(json.dumps({"status": "CONTROL_FAILED", "exit_code": 2, "error": err, "results": []}, indent=2))
        else:
            print(f"changed-code-tested: CONTROL_FAILED — {err}", file=sys.stderr)
        return 2

    flagged = any(r.status != "DETECTED" for r in results)
    status = "FLAG" if flagged else "PASS"
    exit_code = 0 if (not flagged or args.warn_only) else 1

    if args.json:
        print(
            json.dumps(
                {
                    "status": status,
                    "exit_code": exit_code,
                    "total_found": len(all_targets),
                    "capped": capped,
                    "results": [asdict(r) for r in results],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(format_text(status, len(all_targets), capped, results))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
