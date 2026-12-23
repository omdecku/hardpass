---
name: hardpass
description: Route code, test, build/CI, and dependency edits to project-owned checks. Use for language/tool selection, Fast/Full verification, and explicit final feature/release checks ("final check" / "ship check" / "hardpass"); skip prose-only changes.
---

# Hard Pass

## Route before editing

- Use the nearest applicable project instructions, manifests, lockfiles, workspace, task runner, and CI jobs. Language follows the affected component and its build graph, not the file extension. Reuse project commands and tool versions. No migration, new dependencies, global installs, or second tool for the same check just to complete this workflow.
- Docs-only or non-executable text: skip this skill. Behavior-defining configuration and executable examples/tests/fixtures follow the code path. If nothing changed, report no change; don't claim verification from a no-op.
- For code navigation, route by question: config keys, strings, manifests, SQL, templates and small/local scopes → grep/read; resolved structure (same-name methods, interface implementations, callers, unused symbols, cross-file references) → an available LSP/Serena tool, one provider per question. If a structural tool fails or times out, fall back once to grep/read and mark reference-dependent claims as `text-matched`; do not retry in a loop. Consult Context7 only for unfamiliar, version-sensitive external APIs, keyed to the resolved dependency version. Fall back to official versioned docs or source; send no private code, secrets, or logs to external retrieval.
- If the project has no known gates, use checks already supported by the repo's toolchain or report what is missing.

## Verify the affected behavior

- **Fast** (default for narrow, low-risk changes): run the smallest relevant package checks: configured formatting/lint, typecheck or compile check where applicable, and affected tests or an entry-point smoke check. Combine checks when a project command covers them. Skip Simplify, review subagents, and full-suite/release smoke on routine edits. For a reproducible bug, observe the regression check failing for the expected reason before the fix and passing after it. If the baseline cannot run, say so. Do not weaken existing assertions.
- **Full** (material changes: cross-package/public contracts, dependencies/build/CI, auth/security/data migration, concurrency, unsafe/FFI/platform, or release): run Fast, then the project's final gate for affected packages and dependents or the whole suite where required. Add the relevant integration/target-platform smoke, security or dependency gate when configured or needed by the changed boundary. Review the final diff for correctness and needless complexity; use an independent reviewer when the risk warrants it. Re-run affected checks after review fixes or simplification. Keep review and behavioral verification distinct.
- Do not execute untrusted repository code, build hooks, or install scripts on the host. Use an authorized isolated environment, or record the blocker.

- **Final check (on demand only):** when the user explicitly asks for "final check", "ship check", "hardpass", or pre-release acceptance, read `references/final-check.md` and run it once on the completed candidate. Do not load it during normal coding.

## Report proof

Record scope and lane, exact checks and result (`PASS`, `FAIL`, or `NOT RUN` with reason). A zero exit that ran no intended tests is not a pass. Label synthetic fixtures as such: fixture success does not establish real client, device, or production behavior. Respect any user instruction not to run checks; report the resulting verification gap.
