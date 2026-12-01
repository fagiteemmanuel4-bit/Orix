# Orix Task Execution Engine

The Orix control plane provides a persistent, provider-neutral execution layer for engineering tasks. It is exposed as `orix.core.task_engine` and the `orix task` CLI group. Multi-stage governance is layered on top by [Governed Workflows](WORKFLOWS.md).

## Agent adapter contract

An adapter implements a unique `name` and `execute(context, task_input)` method:

```python
class MyAgent:
    name = "my-agent"

    def execute(self, context, task_input):
        context.require("workspace.read")
        context.raise_if_cancelled()
        context.emit("agent.progress", {"phase": "analysis"})
        context.checkpoint({"phase": "analysis-complete"}, label="analysis")
        return {"summary": "completed work", "evidence": []}
```

Orix registers local Codex CLI, Claude Code, and Gemini CLI adapters automatically. Third-party adapters can be installed through the `orix.agents` Python entry-point group. Adapters share the same task lifecycle, permissions, event journal, checkpoint API, and bounded scheduler.

## Lifecycle and persistence

Tasks are persisted in `.orix/control_plane.sqlite3` using SQLite WAL mode. Inputs, outputs, errors, permissions, checkpoints, attempts, timestamps, concurrency keys, worker metadata, and structured events are recorded.

Supported states:

- `queued`: accepted and waiting for dispatch
- `running`: claimed by a worker
- `completed`: adapter returned successfully with a JSON-serializable result
- `failed`: adapter raised an exception or returned an unserializable result
- `cancelled`: cancelled before execution or cooperatively cancelled by the adapter
- `interrupted`: worker process ended during execution; explicit resume is required

A running task discovered after its owning local process exits is marked `interrupted`, never `completed`. Resume is explicit and respects the configured maximum attempt count.

## Checkpoints and resume

Adapters checkpoint only state that is safe to persist and continue from. On resume, the adapter receives the original input and can read the last checkpoint through `context.resume_state`. Orix does not automatically replay a partially executed external side effect. Adapters must make side effects idempotent or check their checkpoint before repeating them.

## Permissions and execution boundary

Permissions are explicit grants. An adapter calls `context.require("permission.name")` before using a capability. The special `admin` grant satisfies all `require` checks. A configurable submission policy can reject a task before it enters the queue. No write, shell, or network permission is implicitly granted.

These grants are application-level controls, not an operating-system sandbox. Adapter code runs with the privileges of the Orix process. Use a restricted worker or disposable environment for untrusted agents.

## Concurrency

`TaskEngine(max_concurrency=N)` dispatches work through a bounded thread pool. A `concurrency_key` serializes tasks that must not overlap, such as mutations to the same workspace. SQLite write transactions make local task claims safe against competing dispatchers. Distributed workers and cross-machine leases are not provided.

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

Set `ORIX_TASK_CONCURRENCY` to change the default worker count (2). Task data is local to the current workspace's `.orix` directory. Orix applies owner-only directory/file permissions where supported. SQLite data is not encrypted; do not put raw credentials or secrets in task inputs, outputs, or checkpoints.

## Workflow orchestration

For dependency graphs, stage-by-stage execution, sensitive-operation approvals, project policies, workflow run history, Git branch/commit awareness, and optional GitHub pull request creation, use:

```bash
orix workflow start --file .orix/workflow.json
orix workflow show <workflow-id>
orix workflow approve <workflow-id> --stage <stage-key> --by <approver>
orix workflow resume <workflow-id>
orix workflow events <workflow-id>
orix workflow pr <workflow-id> --title "..." --body "..." --base main
```

See [WORKFLOWS.md](WORKFLOWS.md) for the definition format, policy configuration, approval semantics, audit guarantees, Git safeguards, and limitations.
