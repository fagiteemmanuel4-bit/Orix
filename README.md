# 🌌 Orix

```
   ____         _       
  / __ \_______(_)  __  
 / / / / __/ __/ / |/_/  
/ /_/ / / / / / />  <    
\____/_/ /_/ /_/_/|_|    

ENGINEERING CONTROL PLANE
       Version 3.1.0
```

**Orix** is a provider-neutral engineering control plane for coordinating coding agents and independently verifying the software they produce. It gives engineering teams a durable task layer, governed multi-stage workflows, local agent integrations, and evidence-backed repository verification — without requiring users to replace their preferred coding agent or supply an Orix model API key.

Orix is a CLI-first engineering tool, not another coding model or visual IDE. Agent execution and workflow governance are experimental in this beta; independent verification is Python-first, and local execution is not an OS security sandbox. Read the [beta readiness and limitations guide](docs/BETA_READINESS.md) before using Orix on important repositories.

---

## 📊 Feature Stability Classification

To make Orix trustworthy, all features are classified by their stability and readiness below:

### ✅ Stable (Actually Works)
- **Plugin Loading & Discovery**: Auto-discovery of custom plugins and frameworks at runtime.
- **System Architecture Specifier (`orix architect`)**: Designs system spec blueprints under `.orix/` (`architecture.yaml`, `plan.yaml`, and `decisions.md`).
- **Resumable Scaffold Workflow (`orix forge`)**: Coordinates a multi-stage project generation loop with resumption capabilities (`.orix/forge_checkpoint.json`).
- **Structured Workspace Toolbox**: Standardized schemas and boundary protection checks covering reads, searches, and file creations.
- **Evidence-Driven Diagnostics (`orix doctor`)**: Severity-categorized project health scorecard mapping issues to clear scores.
- **Code Explain Analyzer (`orix explain`)**: Statically parses directory layouts or source file components, imports, and risks.
- **Model-Agnostic Providers**: Pluggable support for OpenAI, Anthropic, Gemini, OpenRouter, and local Ollama interfaces.
- **Persistent Task Control Plane (`orix task`)**: SQLite-backed task lifecycle, durable inputs/outputs, structured events, explicit resume, task permissions, bounded concurrency, and a provider-neutral agent adapter contract. See [Task Engine documentation](docs/TASK_ENGINE.md).
- **Independent Verification Engine (`orix verify`)**: Runs syntax, tests, lint, type, security, and Git diff checks with evidence-backed reports. See [Verification documentation](docs/VERIFICATION.md).
- **Agent Evaluation Benchmark (`orix eval`)**: Five task-based benchmark scenarios with independent validators and JSON scorecards. See [Evaluation documentation](docs/EVAL.md).
- **Release Validation Gate (`orix self-test`)**: Runtime smoke checks for core subsystems, including the task engine, governed workflows, and independent verification.

### 🧪 Experimental (Subject to change)
- **Local Coding-Agent Coordinator**: One Orix interface for locally installed Codex CLI, Claude Code, and Gemini CLI, using each agent's own sign-in with no Orix model API-key setup. See [Agent Coordinator documentation](docs/AGENT_COORDINATOR.md).
- **Governed Workflows (`orix workflow`)**: Durable multi-stage agent workflows with dependency ordering, human approval gates, project policy, resumability, Git awareness, audit history, and optional GitHub PR creation. See [Workflow documentation](docs/WORKFLOWS.md).
- **Autonomous Coding Agent Session (`orix agent`)**: Active model-driven loop matching `OBSERVE -> PLAN -> REQUEST PERMISSION -> ACT -> TEST -> OBSERVE RESULT -> FIX -> VERIFY`.
- **Project Indexing & Dependents Tracking**: Parses imports and cross-module dependents using local AST logic.

---

## 🛠️ Architecture

```
orix/
├── core/
│   ├── cli.py             # Click-based CLI commands and entry points
│   ├── task_engine.py     # Persistent task lifecycle, scheduler, events, and agent registry
│   ├── workflows.py      # Governed multi-stage workflows and approval checkpoints
│   ├── architect.py       # Heuristic and structural system blueprinting
│   ├── forge.py           # Multi-stage resumable project scaffolding workflow
│   ├── ai_providers.py    # Model-agnostic AI provider abstractions
│   ├── doctor.py          # Evidence-driven workspace diagnostics
│   ├── explain.py         # Static code structure and execution flow analyst
│   ├── eval.py            # Agent performance benchmark scorecards
│   ├── verification.py    # Independent repository verification and evidence reports
│   ├── indexer.py         # AST syntax and module imports analyzer
│   ├── keyword_store.py   # Truthful local workspace keyword database (was SimpleVectorStore)
│   ├── orchestrator.py    # Wires plugins + renderer together, drives generation
│   ├── plugin_manager.py  # Discovers and loads plugins from orix/plugins/
│   ├── selftest.py        # Automated release gate validation suite
│   └── toolbox.py         # Schema-validated tools and workspace boundary protection
├── sdk/
│   └── base.py            # SDK Base classes
└── plugins/               # Framework plugins
```

---

## 📦 Installation

```bash
git clone https://github.com/fagiteemmanuel4-bit/Orix.git
cd Orix
pip install -e ".[verify]"
```

Requires Python 3.10+.

---

## 🚀 Usage

### Command Summary

```bash
# Generate architecture plan
orix architect "Build a FastAPI SaaS"

# Execute multi-stage resumable scaffolding
orix forge "Build an inventory app"

# Execute evidence-driven project diagnostics
orix doctor

# Graph file structure and explain flow
orix explain orix/core/cli.py

# Independently verify project changes
orix verify . --base origin/main

# Run behavior-verified agent evaluation benchmark
orix eval

# List local Ollama and configured cloud model statuses
orix ai models

# Queue and dispatch work through a registered agent adapter
orix task agents
orix task submit my-agent --input '{"prompt":"Inspect the API"}' --permission workspace.read
orix task dispatch
orix task list

# Discover locally installed coding agents
orix agents list

# Inspect governed workflow commands
orix workflow --help

# Run full subsystem diagnostics release gate
orix self-test
```

---

### Built-in project scaffolding

Orix includes a deterministic starter generator adapted from the strongest part of Orix X. It is independent of third-party framework plugins and supports:

- Django and FastAPI, with SQLite or PostgreSQL configuration.
- React (Vite), Next.js, and Flutter starters.
- Optional Dockerfiles; Compose configuration for Python services.
- Safe project-name validation and protection against overwriting an existing directory.

Examples:

```bash
orix scaffold inventory-api --framework fastapi --database postgres --docker
orix scaffold storefront --framework nextjs
orix scaffold mobile-client --framework flutter
```

The generated projects are starter foundations, not production-ready deployments. Authentication is intentionally not generated as a fake hard-coded login; configure a real identity provider and production secrets before shipping.

---

## Beta readiness\n\nOrix is preparing for a public beta. Review the [beta readiness guide](docs/BETA_READINESS.md) for supported environments, installation paths, security boundaries, known limitations, and the release checklist. Do not treat a successful workflow run as proof of code correctness; include an `orix.verify` stage or run `orix verify` separately.\n\n## 🧪 Development & Testing

Orix prioritizes rigorous automated verification. Run the full test suite across the task engine, indexer, toolbox, doctor, agent, and security boundaries:

```bash
pytest
```

---

## 📄 License

Orix is open-source software licensed under the **MIT License**.
