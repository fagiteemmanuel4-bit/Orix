# Orix Local Coding-Agent Coordinator

Orix coordinates coding agents through the persistent task engine. The first-party adapters invoke locally installed command-line agents; Orix does not call model APIs directly, request model API keys, or store agent credentials.

## Supported local agents

| Orix adapter | Local executable | Execution mode |
| --- | --- | --- |
| `codex` | Codex CLI (`codex`) | `codex exec --json`, workspace-write sandbox |
| `claude` | Claude Code CLI (`claude`) | `claude -p`, stream-json output |
| `gemini` | Gemini CLI (`gemini`) | `gemini --prompt`, stream-json output and sandbox |

Official CLI references:
- Codex CLI: https://developers.openai.com/codex/cli/
- Claude Code: https://code.claude.com/docs/en/headless
- Gemini CLI: https://github.com/google-gemini/gemini-cli/blob/main/docs/cli/cli-reference.md

Agent vendors may change command-line flags between releases. Orix detects the executable and reports its version, but the agent's own CLI remains the authority for installation, authentication, model access, subscription limits, and updates.

## No Orix API-key setup

Users install and sign in to whichever coding agent they already use, using that agent's official CLI. Examples:

```bash
codex login
claude
gemini
```

The sign-in flow and credential storage belong to those tools. Orix does not ask users to paste OpenAI, Anthropic, or Google model API keys into Orix configuration. If a local agent is not installed or is not authenticated, its own CLI reports the problem when invoked.

## Discover agents

```bash
orix agents list
```

This checks whether each supported executable is available on `PATH` and reports its version where possible. It does not attempt to read or expose local credentials.

## Run a coding task

From the root of the Git repository you want the agent to work on:

```bash
orix agents run --agent codex --allow-write --allow-shell "Inspect the project and fix the failing tests"
```

Other providers:

```bash
orix agents run --agent claude --allow-write --allow-shell "Implement the requested feature"
orix agents run --agent gemini --allow-write --allow-shell "Review and improve the error handling"
```

The two approval flags are deliberate:
- `--allow-write` grants the task permission to modify workspace files.
- `--allow-shell` grants the task permission to execute shell commands.

Without both grants, `orix run` refuses to start. The default task timeout is one hour; `--timeout` can be set from 1 to 14,400 seconds.

## Use the persistent task interface

The same adapters are registered with the existing task engine:

```bash
orix task agents
orix task submit codex --input '{"prompt":"Inspect the API and propose a safe fix"}' --permission workspace.write --permission shell.execute
orix task dispatch
orix task show <task-id>
orix task events <task-id>
```

The task engine records task inputs, outputs, provider events, process status, and provider session identifiers when the CLI emits them. If an interrupted run has a saved provider session identifier, explicit task resume asks the same provider CLI to continue that session. If the provider did not emit a resumable session identifier before interruption, the adapter cannot promise an exact conversation resume.

Third-party agents can still be integrated as Python packages exposing the `orix.agents` entry-point group. They receive the same `TaskContext`, task lifecycle, permission grants, checkpoints, event journal, and bounded scheduler.

## Security and operational boundaries

- Codex runs with its `workspace-write` sandbox and `never` approval policy. Actions outside its sandbox are not approved by Orix.
- Gemini is launched with its CLI sandbox and `yolo` approval mode. The sandbox is provided by Gemini CLI and must be supported by that installation.
- Claude Code uses `acceptEdits`; Bash is explicitly allowed only when the task also has the `shell.execute` grant. Claude Code's local sandbox behavior depends on its own configuration and operating system.
- These are not equivalent security guarantees. The Orix permission grants gate whether an adapter starts; they do not independently sandbox third-party agent code.
- Coding agents run with the local user's operating-system privileges, and may access files and tools available to that user. Use a disposable worktree or a separate restricted environment for untrusted tasks.
- The coordinator does not automatically commit, push, merge, deploy, or approve pull requests.
- Network access and provider-side usage limits are governed by each agent CLI's own settings and account.
- Orix does not store raw agent credentials. Task prompts and outputs are persisted in the local Orix task database, so avoid putting secrets in prompts.

## Current milestone scope

This milestone provides first-party local adapters, common discovery and invocation, persistent task integration, structured process events, and provider-session checkpointing. It does not yet provide distributed/remote agent workers, cross-machine orchestration, a central credential broker, automatic installation of agents, or independent verification of agent changes. Independent verification remains a separate Orix engine responsibility.
