# Orix Agent Evaluation

`orix eval` runs a small task-based benchmark against the currently configured Orix agent.

## What it measures

The suite creates five independent temporary workspaces and asks the agent to:

1. Repair invalid Python syntax.
2. Implement and register a `/health` handler.
3. Repair a failing pytest test.
4. Write a concise architecture explanation from a small repository.
5. Refactor duplicated functions to use a shared helper.

Each task has an independent validator. Syntax is checked with Python's AST parser; endpoint and refactor requirements are checked structurally; the test task runs pytest with a 30-second timeout; and the documentation task checks for required repository-specific content. A task is not marked passed because the agent says it succeeded, changes a file, or consumes tokens.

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
- The pytest benchmark executes code in a child process. It has a 30-second timeout, but that timeout is not a security boundary.
- The suite currently evaluates Orix's built-in agent session, not third-party coding-agent integrations.
- Results are a small regression signal, not a statistically robust model ranking or proof of production readiness.
- If no usable model/provider is configured, the tasks should fail or error rather than being counted as successful based on fallback text or agent claims.

## Extension rules

New tasks should provide a fixture setup function and a validator that checks the requested outcome. Validators should prefer static structural checks where practical. If runtime execution is necessary, it must be clearly documented, time-bounded, and must not be described as a secure sandbox unless an actual OS-level isolation mechanism is implemented.
