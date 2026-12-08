# Orix Beta Readiness

Orix is preparing for its first public beta. This document is the operational contract for beta testers and release maintainers. A successful CI run is necessary, but it does not mean every feature is production-grade.

## Product scope

Orix is a CLI-first engineering control plane. It coordinates locally installed coding agents, persists engineering tasks and workflow history, and independently checks repository changes. It does not provide a hosted coding model, visual IDE, remote worker fleet, or managed agent credentials.

## Install from source

The project does not yet advertise a published PyPI release. Install the current repository checkout:

```bash
git clone https://github.com/fagiteemmanuel4-bit/Orix.git
cd Orix
python -m venv .venv
```

Activate the environment:

```bash
# macOS / Linux
source .venv/bin/activate

# Windows PowerShell
.venv\Scripts\Activate.ps1
```

Install the verification toolchain and run the release smoke checks:

```bash
python -m pip install --upgrade pip
pip install -e ".[verify]"
orix --version
orix --help
orix self-test
pytest
```

Python 3.10, 3.11, and 3.12 are the CI-tested interpreter versions. The current automated CI environment is Ubuntu; Windows and macOS behavior still needs dedicated CI validation before claiming full cross-platform support.

## Optional coding-agent setup

The coordinator invokes local agent command-line tools. Install and authenticate each agent using its own official instructions. Orix does not require an Orix model API key and does not manage the vendor's subscription, login, or credentials.

```bash
orix agents list
```

A missing agent is an optional integration issue, not a blocker for using the task engine, verification engine, or built-in project scaffolding.

## First verification run

From the repository you want to inspect:

```bash
orix verify . --json
orix verify . --output .orix/reports/verification.json
```

The verification engine is Python-first. It can parse Python syntax without importing project files and can run tests, Ruff, mypy, Bandit, and OpenAPI validation when configured and installed. It does not independently prove correctness for JavaScript, TypeScript, Rust, Go, or other languages. A missing required tool or a heuristic warning can produce `review_required`, which is intentionally not a passing result.

## First governed workflow

Create a workflow JSON file in the target repository. A workflow may use a local agent such as `codex`, then include the built-in `orix.verify` stage to require independent verification before the run completes. See [WORKFLOWS.md](WORKFLOWS.md) for the full schema and examples.

```bash
orix workflow start --file .orix/workflow.json
orix workflow show <workflow-id>
orix workflow events <workflow-id>
```

A workflow without an `orix.verify` stage does not independently verify the code. Approval names are audit labels entered by the local operator, not authenticated identities. GitHub PR creation is an explicit action and does not merge or deploy.

## Security model and limitations

- Agent processes and verification subprocesses execute with the current user's OS privileges. Permission grants and timeouts are not an OS sandbox.
- Do not run untrusted agent instructions or verification suites on a machine holding sensitive credentials. Prefer disposable, restricted environments with limited network access.
- Workflow state and task history are stored in a local SQLite database. The event history is an application audit log, not a cryptographically tamper-proof ledger; the database is not encrypted.
- Workflow runs are local to a workspace. Distributed workers, remote approvals, and multi-user identity management are not included.
- The local agent adapters depend on third-party CLI interfaces, which can change independently of Orix.
- Independent verification is currently Python-first. Multi-language verification is a post-beta engineering requirement, not a capability to assume today.
- A green CI matrix validates the repository test suite on the configured environment; it does not certify every supported operating system, coding agent version, or downstream project.

## Beta issue reports

When reporting a defect, include:
- Orix version and Python version (`orix --version`, `python --version`)
- Operating system and shell
- The exact command and a minimal reproduction
- Relevant output with secrets, tokens, personal paths, and private source code removed
- Whether the issue reproduces with third-party coding agents disabled

Never attach raw API keys, agent session tokens, credentials, or unredacted private repository content.

## Release checklist

A beta release is not ready until the maintainer has checked all applicable items:

- [ ] Full test suite passes on Python 3.10, 3.11, and 3.12.
- [ ] Source distribution and wheel build successfully; package metadata passes `twine check`.
- [ ] A clean environment can install the wheel and run `orix --version`, `orix --help`, and core command help.
- [ ] `orix self-test` passes, including workflow and independent verification smoke checks.
- [ ] Installation and migration instructions are reviewed against a clean machine.
- [ ] Security limitations and supported language/OS scope are accurately documented.
- [ ] Release notes list behavior changes, known issues, and breaking changes.
- [ ] Maintainer has reviewed the exact tag and built artifacts before publishing.

Do not create a release tag or publish a package solely because a pull request has merged. The release owner must explicitly approve the version, notes, artifacts, and publication.
