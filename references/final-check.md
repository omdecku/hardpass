# Final Check (Explicit Feature / Release Gate)

> Load only on explicit user request: "final check", "ship check", "hardpass", or pre-release. Never load or run on routine intermediate edits. No always-on hooks or extra aggregator packs.

**Before review**
- Record the exact candidate (`base..HEAD` + staged/unstaged/untracked, or a pre/post manifest outside git) and the user's acceptance criteria.
- Identify up to five shipped user paths with the highest cost of failure within the agreed review scope. Name the comparison base(s); for a whole-release audit, include in-scope paths even if unchanged in the latest diff. Assign each path to a reviewer or explicitly flag it as uncovered.
- Run in a fresh read-only context without implementation transcript or author conclusions. Pass user goal, diff/baseline, and concise check outputs; allow reading adjacent callers, configs, and tests.
- Follow steps 1–5 in order on one frozen candidate. Propose edits only. Reuse evidence across steps.

## 1. Developer — trace real usage

- Trace the highest-risk path end to end: entry, persistence where applicable, failure or cancellation, and read-back or recovery. For repeated work or growing data, state the typical workload and what gets recomputed or grows.
- For shared state or optional steps along that path, check three boundary questions: who else *writes* the shared state or *consumes* new kinds/statuses untouched (including secondary windows, jobs, or surfaces that do not render the feature); how *empty*, *still loading* (when UI/callers are already active), and *partial/read failure* (e.g., valid metadata with missing payload) diverge; and whether a failure in a new optional step breaks the existing core flow.
- On refactors or removals, check static loss across the boundary: silently dropped platform/OS/hardware branches, missing public exports, and broken imports in untouched consumers.
- For UI/visual QA, delegate to a dedicated visual/UI review workflow instead of duplicating it here.

## 2. Adversarial — challenge release assumptions

- **Stance:** default to skepticism and actively try to disprove the change. Treat happy-path-only behavior as a weakness; give no credit for good intent or partial fixes.
- Name one concrete failure case (or a cheap counterexample to a green test) and a check that distinguishes safe from unsafe behavior; for exporters, serializers, or public schemas, verify a round-trip value read-back rather than file existence or exit 0 alone. For the 1–2 riskiest assumptions (mode parity, pagination, cancellation, round-trip), run a safe check on real inputs. If coverage is missing, write and run a tiny temporary script asserting the expected result. Respect read-only scope. If blocked, give the exact command and reason. Label findings `executed` or `static`.
- **Priority failure classes:**
  - Data loss, corruption, duplication, or irreversible state changes.
  - Rollback safety, retries, partial failure, and idempotency gaps.
  - Race conditions, ordering assumptions, stale state, or re-entrancy.
  - Empty/null/timeout/degraded-dependency handling, schema drift, version skew, or compatibility regressions.
  - Silent failures, observability gaps, and weakened or synthetic-only tests.

## 3. Simplify — one bounded pass

- Inspect only the changed scope for concrete duplication, redundant implementations, wasted work, dead fields/args, or needless indirection; name the invariant/contract that must stay unchanged. Never count deleting docstrings, comments, or types as simplification.
- Apply Chesterton's Fence: check `git blame` or callers before removing an unusual guard or workaround. Do not delete symbols from grep alone when configs, IPC, plugins, or dynamic imports exist.
- Check existing helpers before proposing replacements. `NO CHANGE` is valid.

## 4. Security — trace trust boundaries

- Changed trust boundaries by surface: web/API (auth, permissions, tenant isolation); desktop/Tauri (capabilities, IPC, WebView, installer); bot/VPS (tokens, process rights, restart, duplicate events); CLI (spaces/Unicode, overwrite safety, exit codes).
- At external boundaries (paths, patterns, inputs, cancel signals, streams/chunks), check where guards run (before access vs only on output), how two ordinary rules/conditions combine across layers (compound allow/deny parity), whether truncation/clipping keeps the matched target inside the returned window, already-aborted/empty before start, and literal vs pattern/non-ASCII handling.
- Trace untrusted data and secrets to their use. Check changed dependencies and privileges.

## 5. Final Check — verify release readiness

- From the candidate repository, substitute the installed skill path for `<skill-dir>`. Use `py -3 -B` on Windows.
- Run or reuse these checks on this exact candidate. After any authorized fix, repeat affected review steps and checks before deciding.
- Run project build, lint, typecheck, tests, and configured secret/dependency scans on the frozen candidate.
- Verify tests actually executed (check executed/skipped counts; guard against empty shards, cached passes like `go test` without `-count=1`, or `pytest --lf` with zero prior failures). For JSON/SARIF scanners (e.g. `govulncheck`), inspect findings rather than trusting `exit 0`.
- Run `scripts/check_test_integrity.py` as an **advisory** diff signal against the actual candidate scope (checks test/config diffs and production test-machinery references; or mark `NOT RUN`):
  - Worktree (including untracked files) vs base: `python3 -B "<skill-dir>/scripts/check_test_integrity.py" --base <base>`
  - Use `--staged` for index only. Without either flag, check unstaged and untracked files.
- For non-trivial Python or JS/TS changes with a fast test command, optionally run `scripts/check_changed_code_is_tested.py` as **advisory** evidence for tested functions only (`DETECTED` vs `SWALLOWED` / `NOT_REACHED` / `IMPORT_OR_LOAD_ERROR`, temp copy, `--staged` requires a matching worktree, use `--files` for untracked code):
  - `python3 -B "<skill-dir>/scripts/check_changed_code_is_tested.py" --base <base> --cmd "<fast test command>"`
- When both base and candidate JUnit XML reports are available (any language: `pytest --junitxml`, `vitest --reporter=junit`, `cargo nextest`, `gotestsum`), optionally run `scripts/check_junit_diff.py` to flag lost passes and candidate failures/errors:
  - `python3 -B "<skill-dir>/scripts/check_junit_diff.py" --base <base.xml> --candidate <candidate.xml>`
- **Independent second pass (gap reviewer):** spawn **one** fresh read-only subagent (`standard` tier; `heavy` or a second model for high-risk boundaries like auth, money, data migration/loss, updater, crypto/VPN, or unresolved conflict) with the same user goal, diff/baseline, and check outputs — **never** the first pass's findings, verdict, or implementation transcript. Lock the first pass's list before reading the second. On whole-release audits, point the second pass at adjacent uncovered paths rather than repeating the same five. Reconcile both lists by root cause against actual code (merge duplicate symptoms, never auto-dismiss either pass, never promote unverified guesses). Skip the second pass and say so on small, single-component low-risk diffs; cap at one round (no third reviewer).
- For releases, verify the actual built/installed artifact from its real launch path (installed path / `app.asar` for desktop, clean venv outside checkout for Python wheel, isolated test env without prod tokens for services) without overwriting a personal working install or auto-publishing.
- **Grounding & calibration:** every finding must be grounded in actual code or tool output; label inferences explicitly. Report material findings once as `where → input/condition → wrong effect → how to verify`, numbered and written in plain language (concrete user impact, no unexplained jargon). Skip style nits; prefer 1 strong finding over 5 weak ones. Explicit `no material findings` and `not verified / out of scope` are valid outcomes.
- For each selected path, record `executed` (with the observed result), `code reviewed`, or `not verified`. Static review is not a test pass. Do not report an overall `PASS` if any in-scope path identified as risking irreversible data loss has not been at least reviewed in code.
- End with a compact receipt: `Candidate | PASS | FAIL | NOT RUN | Blockers | Manual checks left`.
