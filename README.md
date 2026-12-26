<h1 align="center">Hard Pass</h1>

<p align="center">
  A lean Agent Skill and zero-dependency diff checker that distinguishes a real <code>PASS</code> from a false green before you ship.
</p>

<p align="center">
  <a href="https://github.com/omdecku/hardpass/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/omdecku/hardpass/test.yml?style=flat-square&label=tests&color=2ea44f" alt="Tests status"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B%20stdlib-1f2937?style=flat-square" alt="Python 3.9+ stdlib">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-1f2937?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#everyday-routing-optional">Everyday Routing</a> ·
  <a href="#standalone-test-integrity-cli">Diff Checker</a> ·
  <a href="#license">License</a>
</p>

---

Hard Pass routes routine coding edits to your repository's own fast checks without adding always-on bloat, and loads a strict 5-step pre-release gate only when you explicitly ask for it. It pairs an on-demand cold adversarial review (plus a blind independent gap-reviewer pass) with a deterministic Python 3 stdlib script that flags weakened, skipped, or deleted tests directly in your `git diff`.

- **Lean engineering & verification router (`SKILL.md`).** Guides smallest-complete design, flat architecture, blast-radius navigation, and exact trust boundaries on the first pass; routes edits to `Fast` or `Full` project-owned checks and refuses to call a zero-test `exit 0` a `PASS`.
- **On-demand 5-step release gate (`references/final-check.md`).** Freeze the candidate, then review it in order. Developer traces real usage, Adversarial challenges assumptions, Simplify proposes reductions, Security checks trust boundaries, and Final Check verifies release readiness.
- **Zero-dependency test-integrity checker (`scripts/check_test_integrity.py`).** Python 3 stdlib CLI that flags deleted tests, `.skip`/`.only`/`@pytest.mark.xfail`, empty inline snapshots, retry masks, weakened or commented-out assertions, loosened CI thresholds, and production code referencing test-runner machinery (`pytest`, `PYTEST_CURRENT_TEST`, `process.env.VITEST`, etc.).
- **Executable knockout checker (`scripts/check_changed_code_is_tested.py`).** Python 3 stdlib CLI for Python and JS/TS that breaks each changed function in an isolated temp copy (with import-time guard and call marker) to distinguish `DETECTED`, `SWALLOWED`, `NOT_REACHED`, and `IMPORT_OR_LOAD_ERROR` without touching your working tree. Use a positive function limit and a matching worktree for `--staged`.
- **Cross-language JUnit test-id diff (`scripts/check_junit_diff.py`).** Compares base vs candidate JUnit XML reports (`pytest --junitxml`, `vitest --reporter=junit`, `cargo nextest`, `gotestsum`) to flag lost passes and current failures or errors, including new tests. Use UTF-8 reports with unqualified XML tags and stable, unique class/name pairs across suites.
- **37-test self-verification suite (`scripts/test_check_*.py`).** Covers JS/TS, Python, Go, Rust, Playwright/Vitest/Jest configs, real git smoke tests, real Node.js ESM knockout, and XXE-safe JUnit parsing.

> [!IMPORTANT]
> `check_test_integrity.py` supports **no in-diff suppression comments** by design — an author or agent editing a diff cannot silence its own test-integrity gate. Findings are advisory signals (`exit 1`) for human review.

## Before / After

**Without Hard Pass:** an agent "fixes" a failing auth test by skipping it and loosening the assertion — CI exits `0` and reports a green build.

**With Hard Pass:** `scripts/check_test_integrity.py` flags the diff before review (0 LLM tokens, `exit 1`):

```text
test-integrity: FLAG (files_in_diff=1, relevant_files=1, findings=2)
  [high] skip_or_focus tests/auth.test.ts:12 (new) — Added test skip/xfail/ignore/only marker.
      test.skip("rejects expired token", () => {
  [high] weakened_assertion tests/auth.test.ts:13 (new) — Strict or meaningful assertion replaced with a weaker/trivial assertion in the same hunk.
      expect(verifyToken(expired)).toBeDefined();
```

Step 5 brings the evidence together, adds a blind independent review for non-trivial changes, and ends with a `Candidate | PASS | FAIL | NOT RUN | Blockers | Manual checks left` receipt.

## Who this is for

- Developers using AI coding agents (Claude Code, Codex, Antigravity, OpenCode, Cursor, Gemini CLI) who want reliable verification without burning context or quota on every edit.
- Solo builders and small teams shipping fast who want one repeatable pre-release gate instead of overlapping review packs.
- Engineers tired of green CI runs that silently skipped tests, weakened assertions, or missed recovery paths.

## Install

### Install with an AI agent

Paste this prompt into Claude Code, Codex, Antigravity, OpenCode, or any agent that supports `SKILL.md`:

```text
Install the Hard Pass skill from https://github.com/omdecku/hardpass.
Run `npx skills add omdecku/hardpass -g` (or if Node/npx is unavailable, clone https://github.com/omdecku/hardpass into my global agent skills folder as `hardpass`).
Verify the bundled Python checkers by running `python3 -B -m unittest discover -s <installed-skill-dir>/scripts -p "test_*.py"` (use `py -3 -B` on Windows) and confirm all tests pass.
Ask me if I also want to add the 1-line everyday-routing rule for `hardpass` to my global CLAUDE.md / AGENTS.md so Fast/Full checks trigger automatically on routine edits.
To update later, re-run `npx skills add omdecku/hardpass -g` or `git pull` in the cloned skill folder.
```

### By hand

1. Install globally for 70+ supported coding agents via [`skills`](https://github.com/vercel-labs/skills):

   ```bash
   npx skills add omdecku/hardpass -g
   ```

   *(Omit `-g` to install only into the current project.)*

2. **No-Node fallback** — clone directly into your agent's skills directory (for example `~/.agents/skills/hardpass` or `~/.claude/skills/hardpass`):

   ```bash
   git clone https://github.com/omdecku/hardpass.git ~/.agents/skills/hardpass
   ```

3. Verify the bundled Python diff checker (Python 3.9+, stdlib only, no `pip install`):

   ```bash
   python3 -B -m unittest discover -s ~/.agents/skills/hardpass/scripts -p "test_*.py"
   ```

   *(On Windows, replace `python3` with `py -3`.)*

## Usage

### Out of the box (on-demand gate)

Ask your agent to run `"final check"`, `"ship check"`, or `"hardpass"` on a completed feature or release candidate. The agent loads `references/final-check.md`, follows the five steps on one frozen candidate and reports findings once. After an approved fix, repeat affected checks and review steps.

### Everyday routing (optional)

Skills are loaded on demand by most agents, so routine edits may skip `Fast`/`Full` verification unless your global instructions point to `hardpass`. No client-specific hooks are required — add one line to your global `CLAUDE.md` or `AGENTS.md`:

```markdown
- For code, test, build/CI, or dependency edits, follow the `hardpass` skill (`Fast` for routine edits, `Full` for risky changes); run `final-check` only on explicit request.
```

### Standalone test-integrity CLI

Run `scripts/check_test_integrity.py` directly against any git repo (or wire it into CI / pre-push):

```bash
# 1. Diff-based test-integrity check (working tree vs main, including relevant untracked files)
python3 -B scripts/check_test_integrity.py --base main

# Staged changes or unstaged edits including relevant untracked files
python3 -B scripts/check_test_integrity.py --staged
python3 -B scripts/check_test_integrity.py --json

# 2. Executable knockout check on changed Python or JS/TS functions (temp copy only)
python3 -B scripts/check_changed_code_is_tested.py --base main --cmd "pytest -q"

# 3. Cross-language JUnit XML test-id regression diff
python3 -B scripts/check_junit_diff.py --base base.xml --candidate candidate.xml
```

Exit codes:
- `0` — `PASS`, `NO_CHANGES`, or `NO_RELEVANT_FILES` (or `--warn-only` with findings printed)
- `1` — `FLAG` (one or more test-integrity findings to inspect)
- `2` — `ERROR` (invalid args, missing file, or git command failed — never a silent pass)

<details>
<summary><b>Example GitHub Actions step (advisory PR check)</b></summary>

```yaml
- name: Check test integrity
  run: python3 -B scripts/check_test_integrity.py --base origin/${{ github.base_ref }} --warn-only
```

</details>

## Folder structure

```text
hardpass/
├── SKILL.md                                  # Lean engineering & verification router (entry point)
├── references/
│   └── final-check.md                        # On-demand 5-step feature/release gate
├── scripts/
│   ├── check_test_integrity.py               # Zero-dep diff checker (tests, CI gates, prod test-machinery)
│   ├── test_check_test_integrity.py          # Unit + git-smoke tests (26 tests)
│   ├── check_changed_code_is_tested.py       # Python + JS/TS knockout checker (temp copy only)
│   ├── test_check_changed_code_is_tested.py  # Knockout unit tests incl. Node ESM (7 tests)
│   ├── check_junit_diff.py                   # Cross-language JUnit XML test-id diff (XXE-safe)
│   └── test_check_junit_diff.py              # JUnit diff unit tests (4 tests)
├── .github/workflows/
│   └── test.yml                              # Runs the 37-test suite on push and PR
├── LICENSE                                   # MIT license
└── README.md
```

## Limits

- **Advisory, not a security sandbox:** `check_test_integrity.py` flags suspicious diff patterns for inspection; it does not execute untrusted code or replace OS/CI isolation.
- **Static review is not a runtime pass:** `final-check.md` separates `executed`, `code reviewed`, and `not verified` per path so static code reading is never reported as a live test pass.
- **Token cost of the blind second pass:** on non-trivial changes, spawning the independent gap-reviewer subagent adds ~1.8–2× review tokens during `final-check` (skipped automatically on small, single-component low-risk diffs; never loaded on routine edits).

## License

MIT — see [LICENSE](LICENSE).
