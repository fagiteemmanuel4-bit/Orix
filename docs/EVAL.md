# Orix Agent Evaluation Benchmark

For general repository verification, use [the independent verification engine](VERIFICATION.md) with `orix verify`. `orix eval` remains a five-scenario benchmark for Orix agent task performance; it is not a substitute for verifying arbitrary project changes. Benchmark\n\nFor general repository verification, use [the independent verification engine](VERIFICATION.md) with `orix verify`. `orix eval` remains a five-scenario benchmark for Orix agent task performance; it is not a substitute for verifying arbitrary project changes.

`orix eval` runs a small task-based benchmark against the currently configured Orix agent.

## What it measures

The suite creates five independent temporary workspaces and asks the agent to:

1. Repair invalid Python syntax.
2. Implement and register a `/health` handler.
3. Repair a failing pytest test.
4. Write a concise architecture explanation from a small repository.
5. Refactor duplicated functions to use a shared helper.

Each task has an independent validator. Syntax is checked with Python's AST parser; endpoint and refactor requirements are checked both structurally and by executing the generated code in a short-lived Python subprocess; the test task runs pytest with a 30-second timeout; and the documentation task checks for required repository-specific content. A task is not marked passed because the agent says it succeeded, changes a file, or consumes tokens.

## Installation prerequisite

The EVAL-03 test-repair benchmark requires pytest. Install Orix with the evaluation extra from a repository checkout:

```bash
pip install -e ".[eval]"
```

If pytest is unavailable, Orix reports a dependency error for that task instead of misclassifying the environment problem as an agent failure.

## Usage

```bash
orix eval
orix eval --json
orix eval --output eval-report.json
orix eval --json --output eval-report.json
```

The JSON report includes a schema version, summary, per-task status, notes, approximate token count, iteration count, and elapsed time. Approximate token count is the agent's own reported counter; it is not a provider-billed token measurement.

The command exits with status 1 when any task fails, errors, or is missing. It exits with status 130 when interrupted.

## Important safety and interpretation notes

- Each task uses a temporary directory, and that directory is removed after the task.
- A temporary directory is **not** an operating-system security sandbox. The current agent is invoked in force mode for non-interactive benchmarking. Run evaluations only in an environment where you trust the configured agent, its provider, and the code execution permissions it has.
- Endpoint and refactor runtime checks execute generated code in child processes with 10-second timeouts. The pytest benchmark also executes generated code in a child process with a 30-second timeout. These timeouts are reliability limits, not security boundaries.
- EVAL-03 requires pytest to be installed in the environment running Orix. If it is unavailable, that task is reported as an evaluation error with an installation hint; it is not reported as an agent failure.
- The suite currently evaluates Orix's built-in agent session, not third-party coding-agent integrations.
- Results are a small regression signal, not a statistically robust model ranking or proof of production readiness.
- If no usable model/provider is configured, the tasks should fail or error rather than being counted as successful based on fallback text or agent claims.

## Extension rules

New tasks should provide a fixture setup function and a validator that checks the requested outcome. Use static checks for structural requirements and bounded runtime checks for behavior where appropriate. Document every executed-code path and timeout. A temporary directory and subprocess timeout are not secure isolation; never describe them as a sandbox unless an actual OS-level isolation mechanism is implemented.
