# Orix Local Coding-Agent Integrations

Orix connects to installed coding-agent command-line tools through one provider-neutral coordinator. The agents do the coding; Orix owns task submission, workspace selection, permission grants, execution records, event history, cancellation, and the common result format.

## Supported agents

| Orix adapter | Local executable | Non-interactive interface |
|---|---|---|
| `codex` | `codex` | `codex exec --json ... -` (prompt via stdin) |
| `claude-code` | `claude` | `claude -p --output-format stream-json` (prompt via stdin) |
| `gemini-cli` | `gemini` | `gemini --output-format stream-json` (headless stdin) |

Orix detects these executables on the current machine's `PATH`. It does not install, download, or silently update third-party coding agents.

## No Orix model API keys

Orix does not ask for, store, or manage OpenAI, Anthropic, or Google model API keys for these integrations. Each adapter launches the local CLI and lets that tool use its own existing login/configuration.

The user may still need to sign in to the chosen agent once using that agent's normal login flow. Depending on the agent and account, the provider may require a subscription login, an API key, or cloud credentials. That authentication belongs to the agent itself, not Orix. Orix launches the CLI with the current process environment so an already-configured local agent can work; it never reads those environment values into task records. Orix does not create credentials or bypass provider billing and access requirements.

## Discover and diagnose

```bash
orix agents list
orix agents doctor
```

The doctor checks whether each executable is on `PATH` and reads its version. Claude Code and Codex are checked using their own non-secret login-status commands. Gemini authentication is reported as `not checked` because this integration does not rely on an undocumented auth probe. Orix never reads or prints credential files. If a local CLI is not signed in, its own error is returned as a failed task.

## Run work through one interface

```bash
# Automatic selection prefers authenticated agents: Codex, Claude Code, then Gemini CLI
orix agents run "Inspect this repository and identify the highest-risk defects"

# Explicit agent
orix agents run "Review the authentication flow" --agent claude-code

# Permit workspace edits
orix agents run "Implement the missing validation" --agent codex --edit --allow-shell

# Structured task record
orix agents run "Summarize the architecture" --json-output
```

The default is read-only. `--edit` grants workspace write access. `--allow-shell` additionally grants shell execution and requires `--edit`. Use these flags only when the task needs those capabilities.

Codex's `workspace-write` sandbox allows edits inside the workspace. Orix disables Codex's `shell_tool` by default, including in writable mode, and only enables it when the task explicitly grants both `workspace.write` and `shell.execute`. Claude Code receives an explicit tool allowlist and its non-interactive permission prompt mode. Gemini CLI uses its `auto_edit` approval mode for edits; Orix does not enable Gemini's `--yolo` mode.

## Shared task engine

All built-in agents are registered in the same `AgentRegistry` and run through `TaskEngine`. Every invocation receives:
- the same resolved workspace and task input contract
- explicit task capability grants
- a bounded execution timeout
- the common queued/running/completed/failed/cancelled/interrupted lifecycle
- persisted task input, output, errors, and structured event history

The result shape is normalized to include adapter name, final response, process exit code, duration, and agent session/thread metadata when supplied by the CLI.

## Extending Orix

Third-party adapters can still be registered with the existing `orix.agents` Python entry-point group. Built-in local adapters and external adapter packages share the same registry and task contract.

## Security and operational limits

- Commands are started with argument arrays and `shell=False`; Orix does not interpolate prompts into a shell command.
- Child processes run with the current user's OS permissions and inherit the environment needed by the local agent. Orix does not copy environment variables into task records or event payloads.
- Agent output may contain project data. It is persisted in the local Orix task database; avoid sending secrets in prompts and do not treat the local database as encrypted storage.
- Claude Code shell access is enabled only with the explicit `--allow-shell` grant. That tool is not protected by a separate Orix OS sandbox. Use a disposable or otherwise restricted workspace for untrusted code.
- Codex uses its `read-only` sandbox by default and `workspace-write` when write access is granted. Its shell tool stays disabled unless shell access is separately granted. Never use a full-access mode for routine Orix tasks.
- Gemini CLI's shell execution is not enabled by this adapter. File editing is supported through its `auto_edit` approval mode.
- Agent CLI versions and authentication flows change independently of Orix. A failed or incompatible CLI invocation is recorded as a failed task, not a successful result.
- Prompts are sent through standard input rather than embedded in child-process arguments. The adapter currently captures the CLI's completed output before normalizing its event stream; it does not yet provide live token-by-token terminal streaming.
- A successful agent process means only that the agent CLI exited successfully. It is not independent proof that generated code is correct. Orix Eval and the independent verification milestone remain responsible for that verdict.


## Official CLI references

- Claude Code CLI reference: https://code.claude.com/docs/en/cli-reference
- Codex CLI non-interactive mode: https://developers.openai.com/codex/cli
- Gemini CLI headless mode: https://geminicli.com/docs/cli/headless/
- Gemini CLI authentication: https://geminicli.com/docs/get-started/authentication/
