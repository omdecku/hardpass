---
name: hardpass
description: Lean engineering and verification discipline for code, test, build/CI, and dependency edits. Guides smallest-complete design, flat architecture, blast-radius navigation, Fast/Full verification, and explicit final feature/release checks ("final check" / "ship check" / "hardpass"); skip prose-only changes.
---

# Hard Pass

## 1. Map blast radius & route before editing

- **Map blast radius, skip the tour:** read the request, touched code, and callers. Stop exploring once every affected site (callers, sibling entry points, tests, fixtures, configs, exports) is named; batch independent reads/checks instead of touring unrelated directories.
- **Smallest COMPLETE change:** update every site the change must reach in one pass (no follow-up TODOs for sibling paths), and build *only* requested scope (no unrequested options, flags, shims, backfills, or speculative hooks).
- **Match mode to context:** on edits or bugfixes in an existing repo, keep its layers, interfaces, and conventions so diffs stay tight (grep callers first; fix root causes once at the real owner). On greenfield projects or scripts, design flat up front.
- **Reuse project toolchain:** use the nearest project instructions, manifests, lockfiles, task runner, and CI jobs (language follows the build graph, not file extension). Keep the working stack unless migration has measurable payoff and approval; separate dep upgrades from feature diffs. No new deps, global installs, or duplicate tools just to finish this workflow. If the repo has no known gates, use checks already supported by its toolchain or report what is missing.
- **Navigation routing:** config keys, strings, manifests, SQL, templates, local scopes → grep/read; resolved structure (same-name methods, implementations, callers, unused symbols) → an available LSP/Serena tool (one provider per question; on failure/timeout fall back once to grep/read and mark claims `text-matched`). Context7 only for unfamiliar, version-sensitive external APIs keyed to the resolved version (no private code/secrets).
- Docs-only or non-executable text: skip this skill. Behavior-defining configs, executable examples, tests, and fixtures follow the code path. Never claim verification from a no-op.

## 2. Write lean, exact, bug-free code on the first pass

- **Reuse ladder (take the first that works):** (1) omit unrequested scope → (2) reuse existing repo code → (3) stdlib or platform built-ins → (4) already-installed packages → (5) minimal direct code passing only non-default args.
- **Zero single-caller ceremony:** keep values in native shapes (dict, tuple, array, flat typed struct/dataclass). Skip single-caller classes, wrappers, factories, string registries, or DTO adapters until a second caller appears. Extract a helper only when `def + calls + imports < repeated code` (N ≥ 2–3).
- **Greenfield & data architecture:** flat topology (`depth <= 1`, 1–3 cohesive files split only at real state/storage/IO/CLI boundaries; `core <- leaves`, zero reverse imports). Drive workflows with one explicit top-to-bottom control spine (15–60 lines) over one shared data shape instead of Runner/Hook/Callback/Registry pyramids. For 3+ variants differing only in data, derive dispatch/validation/help from one greppable literal table; share common steps from the 2nd variant on. In hot inner loops, hoist invariant lookups/computations outside the loop and avoid per-iteration allocations.
- **Exact semantics & trust boundaries:** before calling any method, export, or config key on an existing module, read its real definition—never guess behind `?.()` or empty `catch`. Check `x is None` / `=== null`/`undefined` when `0`/`""`/`false`/`[]` are valid; fail loudly on unknown variants; turn malformed untrusted inputs (bad bytes, wrong shapes, `NaN`/`Inf`) into clean errors; escape structured outputs via standard writers/parameterized queries; update caches only after fallible calls succeed; replace stored files atomically (`os.replace`) after fallible steps succeed.
- **Clean craft & honest shortcuts:** keep static types, licenses, and public/runtime-read docstrings; never count deleting docs/comments/types as simplification. Limit comments to 1-line why/units/safety notes; if accepting a deliberate limit, leave `shortcut: <limit>, <when to revisit>`.

## 3. Verify the affected behavior

- **Exercise every new branch** with a small focused test or assert for non-trivial logic (branches, loops, parsers, boundaries, new apps); trivial edits need none. When fixing a confirmed bug, keep the smallest reproducer in the project suite. Verify it fails for that bug before the fix and passes afterward. Never weaken existing assertions or mask failures with retries/skips.
- **Fast** (default for narrow, low-risk changes): run the smallest relevant package checks (format/lint, typecheck/compile, affected tests or entry-point smoke). Combine checks when one command covers them. Skip Simplify, review subagents, and full-suite/release smoke on routine edits. Once green, stop without extra passes.
- **Full** (material changes: cross-package/public contracts, deps/build/CI, auth/security/data migration, concurrency, unsafe/FFI/platform, or release): run Fast, then the project's final gate for affected packages/dependents or the full suite, plus relevant integration/platform/security smoke. Review the final diff for correctness and needless code (every review finding must name a **realistic trigger**—an input real users/systems can produce; skip hypothetical review loops). Use an independent reviewer when risk warrants it; re-run affected checks after any fix. Keep review and behavioral verification distinct.
- Do not execute untrusted repo code, build hooks, or install scripts on the host; use an isolated environment or record the blocker.
- **Final check (on demand only):** on explicit "final check", "ship check", "hardpass", or pre-release acceptance, read `references/final-check.md` and run it once on the completed candidate. Never load it during routine coding.

## 4. Report proof

Record scope and lane, exact checks and result (`PASS`, `FAIL`, or `NOT RUN` with reason), plus any skipped scope or unverified items. A zero exit that ran no intended tests is not a pass. Label synthetic fixtures as such: fixture success does not establish real client, device, or production behavior. Respect any user instruction not to run checks and report the gap.
