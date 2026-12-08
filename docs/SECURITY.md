# Orix Security Model

This document describes the security boundaries Orix actually provides. Orix is a local engineering CLI, not a security product, container runtime, or hardened operating-system sandbox.

## Threat model

Orix may coordinate local coding agents, run repository tests and analysis tools, read or write workspace files, and persist task/workflow data. Treat repository content, agent output, generated commands, third-party plugins, and test code as untrusted unless reviewed.

The operator is responsible for choosing the workspace, granting permissions, installing trusted agent CLIs, and isolating untrusted execution.

## Application-level controls

- **Workspace path checks:** Workspace toolbox operations resolve paths and reject paths that escape the configured workspace root. This boundary applies to operations routed through the toolbox; it does not constrain arbitrary code executed by a local agent or subprocess.
- **Explicit task permissions:** Task adapters receive explicit permission grants and can call `TaskContext.require()` before using a capability. These are application-level checks, not OS access controls.
- **Workflow approval gates:** Workflow stages requesting configured sensitive permissions pause for an operator approval. The approver string is an audit label, not an authenticated identity or cryptographic signature.
- **Subprocess invocation:** Verification commands are invoked with argument arrays and `shell=False`, bounded output, and timeouts. This reduces shell-injection risk and runaway duration, but does not sandbox the process.
- **Local persistence:** Task and workflow state is stored in a local SQLite database under `.orix/`. The event journal is an application audit log, not a tamper-proof ledger. The database is not encrypted by Orix.
- **Credential handling:** Orix's local coding-agent adapters use the agent CLI's own sign-in and do not ask users to paste provider API keys into Orix. Users remain responsible for protecting the agent CLI's credential store and environment variables.

## Important limitations

1. **No OS sandbox:** Agent CLIs, test suites, plugins, and verification subprocesses execute with the privileges of the Orix process. A permission grant or timeout does not prevent filesystem, network, or process access outside the project.
2. **Untrusted tests can be dangerous:** Running `orix verify` may execute project tests and tools. Do not verify an untrusted repository on a host with sensitive credentials.
3. **No authenticated approval identity:** A workflow approval records the supplied operator label and timestamp. Orix does not authenticate the person entering that label.
4. **No encrypted audit store:** Local SQLite task/workflow records are not encrypted and can be modified by a user with filesystem access.
5. **No distributed trust boundary:** Workflow coordination and persistence are local to the workspace. There is no remote worker isolation, centralized identity provider, or multi-party approval service.
6. **Agent vendors control their CLIs:** Their command-line flags, authentication, sandbox modes, and behavior may change independently of Orix.
7. **Verification scope is Python-first:** Syntax checks do not execute Python modules; pytest, linters, type checkers, Bandit, and OpenAPI validators do execute as subprocesses. Orix does not claim equivalent independent verification for every programming language.

## Recommended operating practices

- Use a disposable VM or container with restricted credentials and network access for untrusted repositories or agent tasks.
- Keep production credentials, SSH keys, cloud credentials, and personal data out of the environment used for untrusted code.
- Review requested permissions before approving workflow stages.
- Review Git diffs and verification reports before accepting generated changes.
- Keep Orix, Python, and locally installed coding-agent CLIs updated.
- Redact tokens, passwords, private source code, and personal paths from bug reports and logs.

## Reporting

See the repository [Security Policy](../SECURITY.md) for private vulnerability-reporting instructions.
