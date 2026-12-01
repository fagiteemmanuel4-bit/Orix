# Orix Governed Workflows

Orix workflows compose existing agent adapters and the persistent task engine into a durable, auditable sequence. The workflow engine does not replace agents, task execution, or independent verification: it coordinates them and records the evidence returned by each stage.

## Create a workflow

Save a definition such as `.orix/release-workflow.json`:

```json
{
  "name": "Release readiness",
  "stages": [
    {
      "key": "inspect",
      "agent": "codex",
      "input": {"prompt": "Inspect the repository and report risks"},
      "permissions": ["workspace.read"]
    },
    {
      "key": "implement",
      "agent": "codex",
      "depends_on": ["inspect"],
      "input": {"prompt": "Implement the approved changes"},
      "permissions": ["workspace.write", "shell.execute"],
      "max_attempts": 3
    },
    {
      "key": "verify",
      "agent": "codex",
      "depends_on": ["implement"],
      "input": {"prompt": "Review the implementation and summarize remaining concerns"},
      "permissions": ["workspace.read"]
    }
  ]
}
```

Run it:

```bash
orix workflow start --file .orix/release-workflow.json
orix workflow list
orix workflow show <workflow-id>
orix workflow events <workflow-id>
```

Stages run in dependency order. Each agent receives its own `input` plus a `workflow` context containing the workflow ID, stage key, and outputs from completed dependencies. Stage outputs are stored separately from the task engine's event journal.

## Approval gates

A stage can request approval explicitly with `"approval_required": true`. By default, stages requesting sensitive permissions also pause before execution. The default sensitive permission list is:

- `workspace.write`
- `shell.execute`
- `git.push`
- `github.pull_request.create`
- `deploy.production`
- `admin` (the task engine’s elevated grant)

When a run pauses, inspect it and approve the exact stage:

```bash
orix workflow show <workflow-id>
orix workflow approve <workflow-id> --stage implement --by "reviewer-id"
```

The approver value is an audit label supplied by the local operator; Orix does not authenticate that identity or provide remote multi-party approval. Approval is recorded with a timestamp and stage key. Orix never silently approves a gated stage.

## Project policy

Create `.orix/workflow.toml` or `orix-workflow.toml`:

```toml
[workflow]
allowed_agents = ["codex", "claude"]
require_git = true
require_clean_worktree = false
approval_permissions = [
  "workspace.write",
  "shell.execute",
  "git.push",
  "github.pull_request.create",
  "deploy.production"
]
max_stages = 20
```

- `allowed_agents`: optional allow-list; an empty array permits any installed adapter.
- `require_git`: reject workflow creation outside a Git repository.
- `require_clean_worktree`: reject workflow creation when the working tree has changes.
- `approval_permissions`: permissions that require a human approval checkpoint before their stage runs.
- `max_stages`: maximum stages accepted by the local policy (1–100).

Policy is loaded when the workflow engine starts. A workflow stores its validated definition and the Git baseline captured at creation.

## Resume and history

Workflow definitions, stage states, task IDs, outputs, approvals, Git snapshots, and workflow events are stored in the local `.orix/control_plane.sqlite3` database. If the process stops during a task, the task engine recovers it as `interrupted`. Continue the workflow with:

```bash
orix workflow resume <workflow-id>
```

The existing agent adapter receives its saved task checkpoint on resume. Orix does not replay a partially completed external side effect automatically; adapters must make their own operations idempotent and checkpoint only safe continuation state.

The workflow event journal records creation, start, approval requests and decisions, stage start/completion/failure, Git snapshots, and final status. It is an append-only application log, not a cryptographically tamper-proof audit ledger. The SQLite database is local and is not encrypted.

## Git awareness

When a Git repository is available, Orix records the initial branch and commit and captures branch, commit, dirty state, and changed paths around each stage. A branch switch during a workflow pauses it as `review_required`; restore the expected branch and inspect the run before continuing. Commit changes are recorded as stage evidence, not automatically created by Orix.

Set `require_git = true` to require repository context. Set `require_clean_worktree = true` if workflows must start from a clean checkout.

## Optional GitHub pull requests

A workflow may create a pull request only after it is completed and at least one stage explicitly granted `github.pull_request.create`. The local operator then invokes:

```bash
orix workflow pr <workflow-id> --title "Add release changes" --body "Summary and verification notes" --base main
```

This integration uses the locally installed GitHub CLI (`gh`) and its existing sign-in. Git and `gh` must be available, the branch must already exist on `origin`, and the working tree must be clean. Orix does not automatically push, merge, deploy, or approve a pull request. PR creation is an explicit command, not an automatic workflow stage.

## Security and limits

- Workflow permissions are explicit task grants and approval gates; they are not an OS sandbox.
- Agent processes run with the local user's OS privileges and may have access beyond the workspace depending on their own configuration.
- Do not put raw credentials or secrets in workflow definitions, task inputs, outputs, or checkpoints.
- Independent verification remains a separate step: use `orix verify` after agent work. A successful workflow means its stages returned successfully, not that the code is correct.
- Workflows and SQLite history are single-machine/local. Distributed workers, remote approvals, cryptographic audit proofs, automatic Git pushes, and automatic merges are not provided.
