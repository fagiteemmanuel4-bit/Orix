# Orix Independent Verification Engine

`orix verify` runs repository checks independently of the coding agent. Agent messages, successful process exits, and claimed completion are not evidence that code is correct.

## Checks

- **Python syntax:** parses discovered Python source files with `compile()`; it does not import or execute source files.
- **Tests and behavior:** runs the project's Python test suite with pytest when test files exist.
- **Lint:** runs Ruff when installed.
- **Types:** runs mypy when installed.
- **Security:** runs Bandit when installed.
- **API contracts:** validates discovered OpenAPI JSON/YAML files with `openapi-spec-validator` when available.
- **Diff impact:** inspects changed paths and Git whitespace errors; source changes without a test-file change produce a human-review warning.
- **Implementation completeness:** flags obvious Python function stubs in changed files (or the project tree when no Git diff is available) (`pass`, `...`, or `NotImplementedError`) for human review.
- **Regression comparison:** `--baseline` compares current check outcomes with a previous JSON report and flags checks that previously passed but now fail.

Each check records its status, duration, command (when applicable), exit code, summary, and bounded output. The JSON report has a versioned schema and an overall status:

- `verified`: all required checks were available and passed.
- `failed`: at least one required check failed or errored.
- `review_required`: required checks were skipped/unavailable or heuristic analysis found a condition needing human review.

## Install and use

Install the verification tools:

```bash
pip install -e ".[verify]"
```

Run verification from a project directory:

```bash
orix verify
orix verify ./path/to/project
orix verify . --base origin/main
orix verify . --json
orix verify . --output .orix/verification.json
orix verify . --timeout 900
orix verify . --baseline .orix/previous-report.json
orix verify . --policy orix-verify.toml
```

The command exits 0 only for `verified`, and non-zero for `failed` or `review_required`. JSON output is suitable for CI integration. Fetch the base branch before using `--base`, for example `git fetch origin main`.

Use `--baseline` with a previous report to detect checks that previously passed and now fail. Use `--policy` or the auto-discovered `.orix/verification.toml` / `orix-verify.toml` to control which checks are required.

Example policy:

```toml
[verification]
require_tests = true
require_lint = true
require_types = true
require_security = true
require_diff_impact = true
require_api_contracts = false
require_test_changes_for_source_changes = true
```

OpenAPI files named `openapi.json`, `openapi.yaml`, or `openapi.yml` are validated when `openapi-spec-validator` is installed. Test suites provide runtime/API behavior evidence; a schema file alone does not prove runtime behavior.

## Safety boundary

Tests, linters, type checkers, and security tools are subprocesses launched with argument arrays and `shell=False`. They still execute with the current user's operating-system privileges. A timeout is not a sandbox and does not prevent filesystem, network, or process access. Do not run verification on untrusted repositories unless the host environment provides appropriate isolation (for example, a disposable VM/container with restricted credentials and network access).

The engine currently provides first-class Python checks. It does not claim to verify arbitrary JavaScript, TypeScript, Rust, Go, or mobile projects yet. Missing required checks are reported as `review_required`, never silently treated as passing.
