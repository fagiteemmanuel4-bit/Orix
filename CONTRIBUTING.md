# Contributing to Orix

Thanks for helping improve Orix. Orix is a CLI-first engineering control plane for coordinating coding agents and independently verifying software changes.

## Before opening an issue

- Search existing issues and pull requests for duplicates.
- Include the Orix version, Python version, operating system, exact command, and a minimal reproduction.
- Remove credentials, access tokens, personal paths, private source code, and customer data from logs.
- Report security vulnerabilities privately; see [SECURITY.md](SECURITY.md).

## Development setup

Orix supports Python 3.10 and newer. The current CI matrix tests Python 3.10, 3.11, and 3.12 on Ubuntu.

```bash
git clone https://github.com/fagiteemmanuel4-bit/Orix.git
cd Orix
python -m venv .venv
# Activate the environment for your shell.
python -m pip install --upgrade pip
pip install -e ".[verify,release]"
```

## Before submitting a pull request

Run the test suite and package checks:

```bash
pytest
orix self-test
python -m build
twine check dist/*
```

For changes to verification, workflow governance, task execution, or agent adapters, add focused tests for success paths, failures, permission boundaries, and resume behavior. Update the relevant documentation and clearly state any limitation that remains.

## Pull request expectations

- Create a focused branch from `main`.
- Keep changes scoped to the issue and avoid unrelated refactors.
- Preserve provider-neutral agent integration; do not require an Orix model API key unless the feature explicitly changes that product decision.
- Do not claim a feature is secure, sandboxed, or independently verified unless the implementation and tests prove that exact claim.
- Include test evidence and disclose checks you could not run.
- Do not merge or publish a release without maintainer approval.

## Project architecture

- `orix/core/task_engine.py`: persistent tasks, lifecycle, events, permissions, and agent adapters.
- `orix/core/agent_coordinator.py`: local coding-agent CLI integrations.
- `orix/core/workflows.py`: durable multi-stage workflows and approval gates.
- `orix/core/verification.py`: independent repository verification and evidence reports.
- `orix/core/cli.py`: user-facing CLI commands.

See [Beta Readiness](docs/BETA_READINESS.md) for supported scope and known limitations.
