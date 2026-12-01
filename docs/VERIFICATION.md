# Orix Independent Verification Engine

`orix verify` runs repository checks independently of the coding agent. Agent messages, successful process exits, and claimed completion are not evidence that code is correct.

## Checks

- **Python syntax:** parses discovered Python source files with `compile()`; it does not import or execute source files.
- **Tests:** runs the project's Python test suite with pytest when test files exist.
- **Lint:** runs Ruff when installed.
- **Types:** runs mypy when installed.
- **Security:** runs Bandit when installed.
- **Diff impact:** inspects changed paths and Git whitespace errors; source changes without a test-file change produce a human-review warning.

Each check records its status, duration, command (when applicable), exit code, summary, and bounded output. The JSON report has a versioned schema and an overall status:

- `verified`: all required checks were available and passed.
- `failed`: at least one required check failed or errored.
- `review_required`: checks were skipped/unavailable, the Python scan hit its safety cap, or source changes need test-coverage review.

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
```

The command exits 0 only for `verified`, and non-zero for `failed` or `review_required`. JSON output is suitable for CI integration.

## Safety boundary

Tests, linters, type checkers, and security tools are subprocesses launched with argument arrays and `shell=False`. They still execute with the current user's operating-system privileges. A timeout is not a sandbox and does not prevent filesystem, network, or process access. Do not run verification on untrusted repositories unless the host environment provides appropriate isolation (for example, a disposable VM/container with restricted credentials and network access).

The engine currently provides first-class Python checks. It does not claim to verify arbitrary JavaScript, TypeScript, Rust, Go, or mobile projects yet. Missing checks are reported as `review_required`, never silently treated as passing.
