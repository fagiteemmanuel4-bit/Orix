# 🌌 Orix

```
   ____         _       
  / __ \_______(_)  __  
 / / / / __/ __/ / |/_/  
/ /_/ / / / / / />  <    
\____/_/ /_/ /_/_/|_|    

⚡ UNIVERSAL DEVELOPER OS CLI PLATFORM ⚡
       Version 3.1.0
```

**Orix** is an extensible developer environment CLI and model-agnostic AI-native engineering assistant. It decouples app scaffolding, local workspace diagnostics, system blueprinting, and multi-stage generation from underlying model instances.

Orix is built for engineers and AI agents. It integrates interactive prompting, automated testing, structural verification, and explicit permission boundaries.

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
- **Local Coding-Agent Coordinator (`orix agents`, `orix run`)**: One CLI interface for installed Codex, Claude Code, and Gemini CLI tools, reusing their existing local login without Orix model API keys. See [Agent Integration documentation](docs/AGENT_INTEGRATIONS.md).
- **Behavior-Verified Agent Evaluation (`orix eval`)**: Five task-based benchmarks with independent validators, truthful pass/fail/error outcomes, and JSON scorecards. See [Evaluation documentation](docs/EVAL.md).
- **Release Validation Gate (`orix self-test`)**: Click-driven validation checking 100% of the active Orix sub-systems.

### 🧪 Experimental (Subject to change)
- **Autonomous Coding Agent Session (`orix agent`)**: Active model-driven loop matching `OBSERVE -> PLAN -> REQUEST PERMISSION -> ACT -> TEST -> OBSERVE RESULT -> FIX -> VERIFY`.
- **Project Indexing & Dependents Tracking**: Parses imports and cross-module dependents using local AST logic.

---

## 🛠️ Architecture

```
orix/
├── core/
│   ├── cli.py             # Click-based CLI commands and entry points
│   ├── task_engine.py     # Persistent task lifecycle, scheduler, events, and agent registry
│   ├── architect.py       # Heuristic and structural system blueprinting
│   ├── forge.py           # Multi-stage resumable project scaffolding workflow
│   ├── ai_providers.py    # Model-agnostic AI provider abstractions
│   ├── doctor.py          # Evidence-driven workspace diagnostics
│   ├── explain.py         # Static code structure and execution flow analyst
│   ├── eval.py            # Agent performance sandboxed scorecard evaluation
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
pip install -e .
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

# Run behavior-verified agent evaluation scorecard
orix eval

# List local Ollama and configured cloud model statuses
orix ai models

# Discover local coding agents and run a task through the coordinator
orix agents list
orix agents doctor
orix agents run "Inspect this repository and identify high-risk defects"
orix agents run "Implement the missing validation" --agent codex --edit --allow-shell

# Queue and dispatch work through a registered agent adapter
orix task agents
orix task submit my-agent --input '{"prompt":"Inspect the API"}' --permission workspace.read
orix task dispatch
orix task list

# Run full sub-system diagnostics release gate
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

## 🧪 Development & Testing

Orix prioritizes rigorous automated verification. Run the full test suite across the task engine, indexer, toolbox, doctor, agent, and security boundaries:

```bash
pytest
```

---

## 📄 License

Orix is open-source software licensed under the **MIT License**.
