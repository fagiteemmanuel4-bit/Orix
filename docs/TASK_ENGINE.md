# Orix Task Execution Engine

The Orix control plane provides a persistent, provider-neutral execution layer for engineering tasks. It is exposed as `orix.core.task_engine` and the `orix task` CLI group.

## Core contract

An agent adapter implements:

```python
class MyAgent:
    name = "my-agent"

    def execute(self, context, task_input):
        context.require("workspace.read")
        # Use context.resume_state to continue from a saved safe checkpoint.
        context.raise_if_cancelled()
        context.emit("agent.progress", {"phase": "analysis"})
        context.checkpoint({"phase": "analysis-complete"}, label="analysis")
        return {"summary": "completed work", "evidence": []}
```

Orix now registers first-party local adapters for Codex CLI, Claude Code, and Gemini CLI automatically; see [Local Coding-Agent Coordinator](AGENT_COORDINATOR.md). Third-party adapters are registered in the `orix.agents` Python entry-point group. The entry point may resolve to an adapter instance or a zero-argument adapter class. Each adapter must expose a unique `name` and `execute(context, task_input)` method. This lets Claude Code, Codex, and other integrations share the same task lifecycle without coupling the scheduler to a specific provider.

Example package metadata:

```toml
[project.entry-points."orix.agents"]
my-agent = "my_package.adapter:MyAgent"
```

Install the adapter package in the same Python environment as Orix, then run `orix task agents`.

## Lifecycle and persistence

Tasks are persisted in `.orix/control_plane.sqlite3` using SQLite WAL mode. Inputs, outputs, errors, permissions, checkpoints, attempts, timestamps, concurrency keys, and structured events are recorded.

Supported states:

- `queued`: accepted and waiting for dispatch
- `running`: claimed by a worker
- `completed`: adapter returned successfully
- `failed`: adapter raised an exception or returned an unserializable result
- `cancelled`: cancelled before execution or cooperatively cancelled by the adapter
- `interrupted`: worker process ended during execution; explicit resume is required

A running task discovered after its owning local process has exited is marked `interrupted`, never `completed`. A live worker process is not marked interrupted when another Orix process opens the same database.

## Resumability contract

Adapters must checkpoint only state that is safe to persist and safe to continue from. A checkpoint is stored transactionally with a structured event. When resumed, the adapter receives the same original input and can read the last checkpoint through `context.resume_state`.

Orix does not automatically replay a partially executed tool call. Adapters are responsible for making side effects idempotent or checking their checkpoint before repeating them. Resume is explicit and respects the task's configured maximum attempt count (default: 3 total attempts).

## Permissions

Task permissions are explicit grants. An adapter must call `context.require("permission.name")` before an operation that needs that capability. The special `admin` grant satisfies all `require` checks. A configurable submission policy can reject a task before it enters the queue. No write, shell, or network permission is implicitly granted by the task engine.

This is a task-level capability boundary, not an operating-system sandbox. Adapter code runs with the privileges of the Orix process. Use a separate restricted worker/container for untrusted agents; OS-level isolation is a later security milestone.

## Concurrency and coordination

`TaskEngine(max_concurrency=N)` dispatches work through a bounded thread pool. A `concurrency_key` serializes tasks that must not overlap (for example, mutations to the same workspace). SQLite write transactions make task claims safe against competing local dispatchers. Different registered adapters use the same task context, persistence model, permissions, event journal, and dispatch interface.

The initial engine coordinates adapter invocations; it does not yet implement dependency graphs, distributed workers, cross-machine leases, or a hosted orchestration service.

## CLI

```bash
orix task agents
orix task submit my-agent --input '{"prompt":"Inspect the API"}' --permission workspace.read
orix task dispatch
orix task list
orix task show <task-id>
orix task events <task-id>
orix task resume <task-id>
orix task cancel <task-id>
```

Set `ORIX_TASK_CONCURRENCY` to change the default worker count (2). Task data is local to the current workspace's `.orix` directory. Orix applies owner-only directory/file permissions where the operating system supports them; SQLite data is not encrypted, so do not put raw credentials or secrets in task inputs, outputs, or checkpoints.

## Guarantees and limitations

- Task state transitions are validated; terminal tasks cannot be silently reopened.
- Task inputs and outputs are persisted separately from event history.
- A task is not marked completed unless the adapter returns without raising.
- Cancellation is cooperative while a task is running; adapters should call `context.raise_if_cancelled()` at safe boundaries.
- A checkpoint does not guarantee that an external side effect did not occur immediately before a crash.
- SQLite storage is local and single-host. Networked/distributed execution, leases, worker heartbeats, OS sandboxing, and independent verification of agent output are outside this milestone.
- The task engine does not yet ship built-in Claude Code or Codex adapters. Those integrations can be added as packages using the shared adapter contract.
