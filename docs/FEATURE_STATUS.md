# Orix Feature Status

This page distinguishes established CLI foundations from features that are still experimental. “Stable foundation” means the behavior is covered by repository tests and is suitable for evaluation; it is not a security certification or a guarantee of production readiness.

## Feature matrix

| Feature | Status | Primary implementation | Scope and caveat |
| --- | --- | --- | --- |
| Project scaffolding | Stable foundation | `orix/core/scaffolding.py` | Deterministic Django, FastAPI, React/Vite, Next.js, and Flutter starter generation; generated projects still need application-specific security and deployment work. |
| Plugin loading and discovery | Stable foundation | `orix/core/plugin_manager.py` | Local Python plugin discovery and loading. Only install plugins from sources you trust. |
| Architecture, diagnostics, explain | Stable foundation | `architect.py`, `doctor.py`, `explain.py` | Local project planning and inspection utilities; outputs are analysis aids, not formal proofs. |
| Persistent task control plane | Stable foundation | `orix/core/task_engine.py` | SQLite-backed task lifecycle, adapter registry, checkpoints, events, and explicit permission checks. Permissions are application-level, not OS isolation. |
| Independent verification | Stable foundation, Python-first | `orix/core/verification.py` | Python syntax, tests, optional quality/security tools, OpenAPI checks, diff review, and JSON evidence reports. No broad multi-language verification claim. |
| Agent evaluation benchmark | Stable foundation | `orix/core/eval.py` | Five task-based benchmark scenarios with deterministic validators. It is not a general repository verifier. |
| Local coding-agent coordinator | Experimental | `orix/core/agent_coordinator.py` | Adapters for locally installed Codex CLI, Claude Code, and Gemini CLI. Vendor CLI behavior can change independently. |
| Governed workflows | Experimental | `orix/core/workflows.py` | Dependency-ordered stages, approval gates, local persistence, Git awareness, and optional explicit PR creation. Approver labels are not authenticated identities. |
| Autonomous model-driven agent session | Experimental | `orix/core/agent.py` | Model-driven observe/plan/act loop. Review its actions and permission requirements carefully. |
| Project indexing and dependents | Experimental | `orix/core/indexer.py` | Local source indexing and dependency relationships; language coverage is limited. |

## Release validation

`orix self-test` performs offline smoke checks for core imports, CLI loading, configuration, workspace toolbox, permissions, plugin discovery, indexing, memory, diagnostics, Forge, the agent loop, task execution, governed workflow execution, and independent verification.

The automated test suite is the broader regression gate. CI currently tests Python 3.10, 3.11, and 3.12 on Ubuntu and builds/smoke-tests package distributions. Consult [Beta Readiness](BETA_READINESS.md) for the exact release checklist and platform caveats.

## Security and assurance

- A successful task or workflow means the configured stages returned successfully; it does not prove the code is correct.
- Include the built-in `orix.verify` stage or run `orix verify` separately when independent verification is required.
- Local agents, tests, plugins, and verification tools execute with the current user's OS privileges. Orix is not an OS sandbox.
- Workflow approval labels are not authenticated identities; SQLite history is not a cryptographically tamper-proof audit ledger.
- Read the [Security Model](SECURITY.md) before running untrusted code or agent instructions.
