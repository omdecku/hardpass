# Hard Pass

> A lean Agent Skill and zero-dependency diff checker that distinguishes a real `PASS` from a false green before you ship.

Hard Pass routes routine coding edits to your repository's own fast checks without adding always-on bloat, and loads a strict 4-step pre-release gate only when you explicitly ask for it. It pairs an on-demand cold adversarial review (plus a blind independent gap-reviewer pass) with a deterministic Python 3 stdlib script that flags weakened, skipped, or deleted tests directly in your `git diff`.

## Who this is for

- Developers using AI coding agents (Claude Code, Codex, Antigravity, OpenCode, Cursor, Gemini CLI) who want reliable verification without burning context or quota on every edit.
- Solo builders and small teams shipping fast who want one repeatable pre-release gate instead of a zoo of overlapping review packs.
- Engineers who have been burned by green CI runs that silently skipped tests, weakened assertions, or missed recovery paths.

## What you get

- **Lean always-on router (`SKILL.md`)** — routes code, test, build/CI, and dependency changes to `Fast` or `Full` project-owned checks and refuses to call a zero-test `exit 0` a `PASS`.
- **On-demand pre-release gate (`references/final-check.md`)** — loaded only on explicit request (`"final check"`, `"ship check"`, `"hardpass"`): freeze scope & deterministic gates → 1 bounded Simplify pass → cold read-only adversarial review (+ blind independent gap-reviewer subagent) → shipped-artifact smoke & receipt.
- **Deterministic test-integrity checker (`scripts/check_test_integrity.py`)** — zero-dependency Python 3 stdlib CLI that inspects unified git diffs for deleted tests, `.skip`/`.only`/`@pytest.mark.xfail`, weakened or commented-out assertions, and loosened CI thresholds — with no in-diff self-suppression comments by design.
- **21-test self-verification suite (`scripts/test_check_test_integrity.py`)** — covers JS/TS, Python, Go, Rust, Playwright/Vitest/Jest configs, and real git repo smoke tests.

## Install

### Install with an AI agent

Paste this prompt into Claude Code, Codex, Antigravity, OpenCode, or any agent that supports `SKILL.md`:

```text
Install the Hard Pass skill from https://github.com/omdecku/hardpass.
Run `npx skills add omdecku/hardpass -g` (or if Node/npx is unavailable, clone https://github.com/omdecku/hardpass into my global agent skills folder as `hardpass`).
Then verify the bundled Python diff checker by running `python3 -m unittest discover -s <installed-skill-dir>/scripts -p "test_*.py"` (use `py -3` on Windows) and confirm all tests pass.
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
   python3 -m unittest discover -s ~/.agents/skills/hardpass/scripts -p "test_*.py"
   ```

   *(On Windows, replace `python3` with `py -3`.)*

## Usage

### As an Agent Skill

- **Routine coding:** stays quiet and routes changes to your repo's own `Fast` or `Full` checks.
- **Pre-release gate:** ask your agent to run `"final check"`, `"ship check"`, or `"hardpass"` on a completed feature or release candidate. The agent loads `references/final-check.md`, runs deterministic gates + `check_test_integrity.py`, does one bounded simplification pass, runs a cold read-only adversarial review (plus a blind second pass on non-trivial changes), and outputs a `Candidate | PASS | FAIL | NOT RUN | Blockers | Manual checks left` receipt.

### Standalone test-integrity CLI

Run `scripts/check_test_integrity.py` directly against any git repo:

```bash
# Committed branch vs main
python3 -B scripts/check_test_integrity.py --base main

# Staged changes
python3 -B scripts/check_test_integrity.py --staged

# Unstaged working-tree edits (default)
python3 -B scripts/check_test_integrity.py

# Machine-readable JSON output
python3 -B scripts/check_test_integrity.py --base main --json
```

Exit codes:
- `0` — `PASS`, `NO_CHANGES`, or `NO_RELEVANT_FILES` (or `--warn-only` with findings printed)
- `1` — `FLAG` (one or more test-integrity findings to inspect)
- `2` — `ERROR` (invalid args, missing file, or git command failed — never a silent pass)

## Folder structure

```text
hardpass/
├── SKILL.md                             # Lean verification router (always-on entry point)
├── references/
│   └── final-check.md                   # On-demand 4-step feature/release gate
├── scripts/
│   ├── check_test_integrity.py          # Zero-dep Python 3 diff checker (advisory gate)
│   └── test_check_test_integrity.py     # Unit + git-smoke test suite (21 tests)
├── LICENSE                              # MIT license
└── README.md
```

## Contributing

Issues and focused PRs are welcome — especially false-positive/false-negative diff fixtures for `check_test_integrity.py`. Open an issue first before proposing new review stages or always-on rules; keeping the router lean is a core design goal.

## License

MIT — see [LICENSE](LICENSE).
