# Changelog

All notable changes to Orix will be documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Persistent provider-neutral task control plane with SQLite lifecycle, checkpoints, structured events, and local agent adapters.
- Independent Python-first repository verification with evidence reports, policy configuration, and regression comparison.
- Governed multi-stage workflows with dependency ordering, human approval gates, Git awareness, and optional explicit GitHub PR creation.
- First-class independent verification workflow stages and public package exports for workflow and verification APIs.
- Distribution build and installed-wheel smoke tests in CI, plus beta readiness and security documentation.

### Changed
- Repositioned Orix as a CLI-first engineering control plane for coding-agent coordination and independent verification.
- Centralized the package version and aligned project metadata, CLI output, and distribution versioning.
- Updated contributor guidance, feature status, and security policy to reflect actual implementation boundaries.

### Fixed
- Corrected package dependency and optional-extra metadata for reproducible builds.
- Corrected security documentation that previously overstated process isolation and sandbox guarantees.

---

## [2.0.0] - 2025-02-15

### Added
- **Plugin-based architecture** featuring a decoupled core engine.
- Dynamic auto-discovery of framework plugins in `orix/plugins/`.
- Dynamic template rendering recursively via Jinja2 engine, including path naming interpolation.
- Deterministic CLI option support matching interactive forms (`--framework`, `--docker`, `--auth`).
- Interactive TUI utilizing `rich` and `questionary`.
- Full pytest test suite covering core operations, rendering, and plugin loading.
- High-quality open-source governance guidelines, code of conduct, and templates.

### Removed
- Legacy manual virtual environment directories and zip artifacts from the root directory to optimize repo health.
- Duplicate or hardcoded template configurations.
