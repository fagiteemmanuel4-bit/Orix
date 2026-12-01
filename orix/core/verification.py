"""Independent verification of repository changes.

This module runs deterministic checks and reports evidence. Agent output is never
accepted as proof. Subprocess timeouts are reliability controls, not isolation.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


IGNORED_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "__pycache__",
    "node_modules", "dist", "build", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox",
}
MAX_SOURCE_FILES = 10_000
MAX_OUTPUT_CHARS = 8_000


@dataclass(frozen=True)
class VerificationPolicy:
    require_tests: bool = True
    require_lint: bool = True
    require_types: bool = True
    require_security: bool = True
    require_diff_impact: bool = True
    require_api_contracts: bool = False
    require_test_changes_for_source_changes: bool = False


@dataclass
class CheckResult:
    name: str
    status: str
    required: bool
    duration_seconds: float
    summary: str
    command: Optional[list[str]] = None
    exit_code: Optional[int] = None
    output: Optional[str] = None


@dataclass
class VerificationReport:
    schema_version: int
    project: str
    started_at: str
    duration_seconds: float
    status: str
    checks: list[CheckResult]
    changed_files: list[str]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "project": self.project,
            "started_at": self.started_at,
            "duration_seconds": self.duration_seconds,
            "status": self.status,
            "checks": [asdict(item) for item in self.checks],
            "changed_files": self.changed_files,
            "warnings": self.warnings,
        }


class VerificationError(RuntimeError):
    """Raised when verification cannot be started safely."""


def _bounded(value: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    value = value.strip()
    if len(value) <= limit:
        return value
    return value[:limit] + "\n... output truncated ..."


def _run(command: list[str], root: Path, timeout: int) -> tuple[int, str]:
    completed = subprocess.run(
        command, cwd=str(root), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
        check=False, shell=False,
    )
    output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
    return completed.returncode, _bounded(output)


def _python_files(root: Path) -> tuple[list[Path], bool]:
    files: list[Path] = []
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS)
        for name in sorted(names):
            if name.endswith(".py"):
                files.append(Path(current) / name)
                if len(files) >= MAX_SOURCE_FILES:
                    return files, True
    return files, False


def _test_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS)
        for name in names:
            if (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py"):
                found.append(Path(current) / name)
    return found


def _openapi_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS)
        for name in names:
            lower = name.lower()
            if lower in {"openapi.json", "openapi.yaml", "openapi.yml"} or lower.startswith("openapi.") and lower.endswith((".json", ".yaml", ".yml")):
                found.append(Path(current) / name)
    return found


def _load_policy(root: Path, policy_file: Optional[str | Path]) -> VerificationPolicy:
    candidates = [Path(policy_file).expanduser()] if policy_file else [
        root / ".orix" / "verification.toml",
        root / "orix-verify.toml",
    ]
    selected = next((item.resolve() for item in candidates if item.is_file()), None)
    if selected is None:
        return VerificationPolicy()
    try:
        data = tomllib.loads(selected.read_text(encoding="utf-8"))
        section = data.get("verification", {})
        if not isinstance(section, dict):
            raise ValueError("[verification] must be a TOML table.")
        allowed = set(VerificationPolicy.__dataclass_fields__)
        unknown = set(section) - allowed
        if unknown:
            raise ValueError("Unknown verification policy key(s): " + ", ".join(sorted(unknown)))
        values = {}
        for key, value in section.items():
            if not isinstance(value, bool):
                raise ValueError(f"verification.{key} must be true or false.")
            values[key] = value
        return VerificationPolicy(**values)
    except (OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
        raise VerificationError(f"Could not load verification policy {selected}: {exc}") from exc


def _check(name: str, status: str, required: bool, started: float, summary: str, **kwargs: Any) -> CheckResult:
    return CheckResult(
        name=name, status=status, required=required,
        duration_seconds=round(time.monotonic() - started, 3),
        summary=summary, **kwargs,
    )


def _placeholder_findings(root: Path, changed_files: list[str]) -> list[str]:
    findings: list[str] = []
    for relative in changed_files:
        if not relative.endswith(".py"):
            continue
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = node.body
            stub = (
                len(body) == 1 and (
                    isinstance(body[0], ast.Pass)
                    or isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and body[0].value.value is Ellipsis
                    or isinstance(body[0], ast.Raise) and (
                        isinstance(body[0].exc, ast.Name) and body[0].exc.id == "NotImplementedError"
                        or isinstance(body[0].exc, ast.Call)
                        and isinstance(body[0].exc.func, ast.Name) and body[0].exc.func.id == "NotImplementedError"
                    )
                )
            )
            if stub:
                findings.append(f"{relative}:{node.lineno} {node.name} appears to be an unimplemented stub")
    return findings


class VerificationEngine:
    """Run independent static, behavioral, quality, security, and diff checks."""

    def verify(
        self,
        project: str | Path = ".",
        *,
        base_ref: Optional[str] = None,
        timeout_seconds: int = 600,
        policy_file: Optional[str | Path] = None,
        baseline_report: Optional[str | Path] = None,
    ) -> VerificationReport:
        root = Path(project).expanduser().resolve()
        if not root.is_dir():
            raise VerificationError(f"Project directory does not exist: {root}")
        if isinstance(timeout_seconds, bool) or not 1 <= timeout_seconds <= 14_400:
            raise VerificationError("timeout_seconds must be between 1 and 14400.")
        policy = _load_policy(root, policy_file)
        started_at = datetime.now(timezone.utc).isoformat()
        overall_started = time.monotonic()
        checks: list[CheckResult] = []
        warnings = [
            "Project tests and analysis tools execute with the current user's OS privileges.",
            "Timeouts limit duration; they do not provide a security sandbox or resource isolation.",
        ]

        # Static syntax analysis never imports or executes project source.
        check_started = time.monotonic()
        files, truncated = _python_files(root)
        syntax_errors: list[str] = []
        for path in files:
            try:
                compile(path.read_text(encoding="utf-8"), str(path), "exec")
            except (OSError, UnicodeDecodeError, SyntaxError) as exc:
                syntax_errors.append(f"{path.relative_to(root)}: {exc}")
        if syntax_errors:
            checks.append(_check("python_syntax", "failed", True, check_started,
                f"{len(syntax_errors)} Python source file(s) failed to parse.",
                output=_bounded("\n".join(syntax_errors))))
        else:
            summary = f"Parsed {len(files)} Python source file(s) without executing them."
            checks.append(_check("python_syntax", "review_required" if truncated else "passed",
                True, check_started, summary))
        if truncated:
            warnings.append(f"Python source scan capped at {MAX_SOURCE_FILES} files.")

        # Behavioral and regression tests are independent of agent claims.
        check_started = time.monotonic()
        tests = _test_files(root)
        if not tests:
            checks.append(_check("tests", "skipped", policy.require_tests, check_started,
                "No Python test files were discovered; behavioral correctness remains unverified."))
        elif importlib.util.find_spec("pytest") is None:
            checks.append(_check("tests", "skipped", policy.require_tests, check_started,
                "pytest is not installed. Install the 'verify' extra to run the test suite."))
        else:
            command = [sys.executable, "-m", "pytest", "-q"]
            try:
                code, output = _run(command, root, timeout_seconds)
                checks.append(_check("tests", "passed" if code == 0 else "failed",
                    policy.require_tests, check_started,
                    "pytest completed successfully." if code == 0 else "pytest reported failures.",
                    command=command, exit_code=code, output=output))
            except subprocess.TimeoutExpired:
                checks.append(_check("tests", "error", policy.require_tests, check_started,
                    f"pytest exceeded the {timeout_seconds}-second timeout.", command=command))
            except OSError as exc:
                checks.append(_check("tests", "error", policy.require_tests, check_started,
                    f"Could not start pytest: {exc}"))

        # Validate OpenAPI contracts when a spec is present. Runtime behavior is
        # exercised by the project's test suite above.
        check_started = time.monotonic()
        specs = _openapi_files(root)
        api_required = policy.require_api_contracts or bool(specs)
        if not specs:
            checks.append(_check("api_contracts", "skipped", api_required, check_started,
                "No OpenAPI contract file was discovered."))
        elif importlib.util.find_spec("openapi_spec_validator") is None:
            checks.append(_check("api_contracts", "skipped", True, check_started,
                "OpenAPI specs were found, but openapi-spec-validator is not installed."))
        else:
            try:
                import yaml
                from openapi_spec_validator import validate_spec
                problems = []
                for spec_path in specs:
                    try:
                        if spec_path.suffix.lower() == ".json":
                            spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
                        else:
                            spec_data = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
                        validate_spec(spec_data)
                    except Exception as exc:
                        problems.append(f"{spec_path.relative_to(root)}: {type(exc).__name__}: {exc}")
                checks.append(_check("api_contracts", "failed" if problems else "passed", True,
                    check_started, f"Validated {len(specs) - len(problems)} of {len(specs)} OpenAPI contract(s).",
                    output=_bounded("\n".join(problems)) if problems else None))
            except Exception as exc:
                checks.append(_check("api_contracts", "error", True, check_started,
                    f"OpenAPI validator could not run: {type(exc).__name__}: {exc}"))

        # Independent lint, type, and security tools.
        tools = [
            ("lint", "ruff", [sys.executable, "-m", "ruff", "check", "."], policy.require_lint),
            ("types", "mypy", [sys.executable, "-m", "mypy", "."], policy.require_types),
            ("security", "bandit", [sys.executable, "-m", "bandit", "-q", "-r", "."], policy.require_security),
        ]
        for name, module_name, command, required in tools:
            check_started = time.monotonic()
            if importlib.util.find_spec(module_name) is None:
                checks.append(_check(name, "skipped", required, check_started,
                    f"{module_name} is not installed; install the 'verify' extra for this check."))
                continue
            try:
                code, output = _run(command, root, timeout_seconds)
                checks.append(_check(name, "passed" if code == 0 else "failed", required,
                    check_started, f"{module_name} completed successfully." if code == 0 else f"{module_name} reported issues.",
                    command=command, exit_code=code, output=output))
            except subprocess.TimeoutExpired:
                checks.append(_check(name, "error", required, check_started,
                    f"{module_name} exceeded the {timeout_seconds}-second timeout.", command=command))
            except OSError as exc:
                checks.append(_check(name, "error", required, check_started,
                    f"Could not start {module_name}: {exc}"))

        # Inspect Git changes and whitespace errors.
        check_started = time.monotonic()
        changed_files: list[str] = []
        git = shutil.which("git")
        if not git:
            checks.append(_check("diff_impact", "skipped", policy.require_diff_impact, check_started,
                "Git is unavailable; changed-file impact could not be inspected."))
        else:
            try:
                root_code, root_output = _run([git, "rev-parse", "--show-toplevel"], root, 10)
                if root_code != 0:
                    checks.append(_check("diff_impact", "skipped", policy.require_diff_impact, check_started,
                        "Project is not inside a Git repository; diff impact could not be inspected.", output=root_output))
                else:
                    commands = [[git, "diff", "--name-only", "HEAD"], [git, "diff", "--cached", "--name-only"]]
                    if base_ref:
                        commands = [[git, "diff", "--name-only", f"{base_ref}...HEAD"]]
                    for command in commands:
                        code, output = _run(command, root, 30)
                        if code != 0:
                            raise VerificationError(output or "git diff failed.")
                        changed_files.extend(line.strip() for line in output.splitlines() if line.strip())
                    changed_files = sorted(set(changed_files))
                    diff_command = [git, "diff", "--check", "HEAD"] if not base_ref else [git, "diff", "--check", f"{base_ref}...HEAD"]
                    code, output = _run(diff_command, root, 30)
                    checks.append(_check("diff_impact", "passed" if code == 0 else "failed", policy.require_diff_impact,
                        check_started, f"Inspected {len(changed_files)} changed path(s); whitespace check passed." if code == 0
                        else "Git reported whitespace or patch errors.", command=diff_command,
                        exit_code=code, output=output))
            except (OSError, subprocess.TimeoutExpired, VerificationError) as exc:
                checks.append(_check("diff_impact", "error", policy.require_diff_impact, check_started,
                    f"Git diff inspection failed: {exc}"))

        # Heuristic placeholder detection is a review signal, never a false claim
        # that a stub is definitely a defect.
        check_started = time.monotonic()
        # In a non-Git directory there is no changed-file set, so inspect the
        # project source tree rather than silently skipping completeness hints.
        completeness_paths = changed_files
        if not completeness_paths:
            completeness_paths = [
                path.relative_to(root).as_posix()
                for path in files
            ]
        placeholders = _placeholder_findings(root, completeness_paths)
        checks.append(_check("implementation_completeness",
            "review_required" if placeholders else "passed",
            bool(source_changes := [p for p in changed_files if p.endswith(".py")]),
            check_started,
            f"Found {len(placeholders)} possible unimplemented stub(s)." if placeholders
            else "No obvious pass/ellipsis/NotImplementedError-only function stubs found in changed Python files.",
            output=_bounded("\n".join(placeholders)) if placeholders else None))

        source_changes = [p for p in changed_files if p.endswith(".py")
            and not Path(p).name.startswith("test_") and not Path(p).name.endswith("_test.py")]
        test_changes = [p for p in changed_files if Path(p).name.startswith("test_") or Path(p).name.endswith("_test.py")]
        if source_changes and not test_changes:
            warnings.append("Python source changed without a test file in the diff; review test coverage and regression risk.")
            if policy.require_test_changes_for_source_changes:
                checks.append(_check("test_impact", "review_required", True, time.monotonic(),
                    "Policy requires test changes when Python source changes, but no test file is in the diff."))

        # Optional baseline comparison catches checks that passed before and now fail.
        check_started = time.monotonic()
        if baseline_report:
            try:
                baseline = json.loads(Path(baseline_report).expanduser().read_text(encoding="utf-8"))
                old = {item["name"]: item["status"] for item in baseline.get("checks", [])}
                regressions = [
                    f"{item.name}: baseline passed, current status is {item.status}"
                    for item in checks if old.get(item.name) == "passed" and item.status in {"failed", "error"}
                ]
                checks.append(_check("regression", "failed" if regressions else "passed", True,
                    check_started, f"Detected {len(regressions)} verification regression(s).",
                    output=_bounded("\n".join(regressions)) if regressions else None))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
                checks.append(_check("regression", "error", True, check_started,
                    f"Could not compare baseline report: {exc}"))
        else:
            checks.append(_check("regression", "skipped", False, check_started,
                "No baseline report supplied; regression comparison was not requested."))

        blocking = [item for item in checks if item.required and item.status in {"failed", "error"}]
        incomplete = [item for item in checks if item.required and item.status == "skipped"]
        review_signals = any(item.required and item.status == "review_required" for item in checks)
        status = "failed" if blocking else "review_required" if incomplete or review_signals else "verified"

        return VerificationReport(
            schema_version=1, project=str(root), started_at=started_at,
            duration_seconds=round(time.monotonic() - overall_started, 3),
            status=status, checks=checks, changed_files=changed_files, warnings=warnings,
        )


def write_report(report: VerificationReport, destination: str | Path) -> Path:
    target = Path(destination).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target
