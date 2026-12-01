"""Independent verification of repository changes.

This module runs deterministic checks and reports evidence. Agent output is never
accepted as proof. Subprocess timeouts are reliability controls, not isolation.
"""
from __future__ import annotations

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


IGNORED_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "__pycache__",
    "node_modules", "dist", "build", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox",
}
MAX_SOURCE_FILES = 10_000
MAX_OUTPUT_CHARS = 8_000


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


def _run(
    command: list[str],
    root: Path,
    timeout: int,
) -> tuple[int, str]:
    completed = subprocess.run(
        command,
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
        shell=False,
    )
    output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
    return completed.returncode, _bounded(output)


def _python_files(root: Path) -> tuple[list[Path], bool]:
    files: list[Path] = []
    truncated = False
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS)
        for name in sorted(names):
            if name.endswith(".py"):
                files.append(Path(current) / name)
                if len(files) >= MAX_SOURCE_FILES:
                    truncated = True
                    return files, truncated
    return files, truncated


def _test_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS)
        for name in names:
            if name.startswith("test_") and name.endswith(".py") or name.endswith("_test.py"):
                found.append(Path(current) / name)
    return found


def _check(
    name: str,
    status: str,
    required: bool,
    started: float,
    summary: str,
    **kwargs: Any,
) -> CheckResult:
    return CheckResult(
        name=name,
        status=status,
        required=required,
        duration_seconds=round(time.monotonic() - started, 3),
        summary=summary,
        **kwargs,
    )


class VerificationEngine:
    """Run independent static, test, lint, type, security, and diff checks."""

    def verify(
        self,
        project: str | Path = ".",
        *,
        base_ref: Optional[str] = None,
        timeout_seconds: int = 600,
    ) -> VerificationReport:
        root = Path(project).expanduser().resolve()
        if not root.is_dir():
            raise VerificationError(f"Project directory does not exist: {root}")
        if isinstance(timeout_seconds, bool) or not 1 <= timeout_seconds <= 14_400:
            raise VerificationError("timeout_seconds must be between 1 and 14400.")

        started_at = datetime.now(timezone.utc).isoformat()
        overall_started = time.monotonic()
        checks: list[CheckResult] = []
        warnings = [
            "Commands and project tests execute with the current user's OS privileges.",
            "Timeouts limit duration; they do not provide a security sandbox or resource isolation.",
        ]

        # 1. Parse every Python source file without importing or executing it.
        check_started = time.monotonic()
        files, truncated = _python_files(root)
        syntax_errors: list[str] = []
        for path in files:
            try:
                source = path.read_text(encoding="utf-8")
                compile(source, str(path), "exec")
            except (OSError, UnicodeDecodeError, SyntaxError) as exc:
                syntax_errors.append(f"{path.relative_to(root)}: {exc}")
        if syntax_errors:
            checks.append(_check(
                "python_syntax", "failed", True, check_started,
                f"{len(syntax_errors)} Python source file(s) failed to parse.",
                output=_bounded("\n".join(syntax_errors)),
            ))
        else:
            summary = f"Parsed {len(files)} Python source file(s) without executing them."
            if truncated:
                summary += f" Scan stopped at the {MAX_SOURCE_FILES}-file safety limit."
                checks.append(_check("python_syntax", "review_required", True, check_started, summary))
            else:
                checks.append(_check("python_syntax", "passed", True, check_started, summary))
        if truncated:
            warnings.append(f"Python source scan capped at {MAX_SOURCE_FILES} files.")

        # 2. Execute the repository's test suite when tests are present.
        check_started = time.monotonic()
        tests = _test_files(root)
        if not tests:
            checks.append(_check(
                "tests", "skipped", True, check_started,
                "No Python test files were discovered; behavioral correctness remains unverified.",
            ))
        elif importlib.util.find_spec("pytest") is None:
            checks.append(_check(
                "tests", "skipped", True, check_started,
                "pytest is not installed. Install the 'verify' extra to run the test suite.",
            ))
        else:
            try:
                code, output = _run([sys.executable, "-m", "pytest", "-q"], root, timeout_seconds)
                checks.append(_check(
                    "tests", "passed" if code == 0 else "failed", True, check_started,
                    "pytest completed successfully." if code == 0 else "pytest reported failures.",
                    command=[sys.executable, "-m", "pytest", "-q"],
                    exit_code=code,
                    output=output,
                ))
            except subprocess.TimeoutExpired:
                checks.append(_check(
                    "tests", "error", True, check_started,
                    f"pytest exceeded the {timeout_seconds}-second timeout.",
                    command=[sys.executable, "-m", "pytest", "-q"],
                ))
            except OSError as exc:
                checks.append(_check("tests", "error", True, check_started, f"Could not start pytest: {exc}"))

        # 3-5. Run optional independent quality tools when installed.
        tools = [
            ("lint", "ruff", [sys.executable, "-m", "ruff", "check", "."], "ruff"),
            ("types", "mypy", [sys.executable, "-m", "mypy", "."], "mypy"),
            ("security", "bandit", [sys.executable, "-m", "bandit", "-q", "-r", "."], "bandit"),
        ]
        for check_name, module_name, command, executable in tools:
            check_started = time.monotonic()
            if importlib.util.find_spec(module_name) is None:
                checks.append(_check(
                    check_name, "skipped", True, check_started,
                    f"{module_name} is not installed; install the 'verify' extra for this check.",
                ))
                continue
            try:
                code, output = _run(command, root, timeout_seconds)
                checks.append(_check(
                    check_name, "passed" if code == 0 else "failed", True, check_started,
                    f"{executable} completed successfully." if code == 0 else f"{executable} reported issues.",
                    command=command,
                    exit_code=code,
                    output=output,
                ))
            except subprocess.TimeoutExpired:
                checks.append(_check(
                    check_name, "error", True, check_started,
                    f"{executable} exceeded the {timeout_seconds}-second timeout.",
                    command=command,
                ))
            except OSError as exc:
                checks.append(_check(check_name, "error", True, check_started, f"Could not start {executable}: {exc}"))

        # 6. Inspect the Git diff and whitespace errors without invoking a shell.
        check_started = time.monotonic()
        changed_files: list[str] = []
        git = shutil.which("git")
        if not git:
            checks.append(_check(
                "diff_impact", "skipped", True, check_started,
                "Git is unavailable; changed-file impact could not be inspected.",
            ))
        else:
            try:
                root_code, root_output = _run([git, "rev-parse", "--show-toplevel"], root, 10)
                if root_code != 0:
                    checks.append(_check(
                        "diff_impact", "skipped", True, check_started,
                        "Project is not inside a Git repository; diff impact could not be inspected.",
                        output=root_output,
                    ))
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
                    checks.append(_check(
                        "diff_impact", "passed" if code == 0 else "failed", True, check_started,
                        f"Inspected {len(changed_files)} changed path(s); whitespace check passed." if code == 0
                        else "Git reported whitespace or patch errors.",
                        command=diff_command,
                        exit_code=code,
                        output=output,
                    ))
            except (OSError, subprocess.TimeoutExpired, VerificationError) as exc:
                checks.append(_check("diff_impact", "error", True, check_started, f"Git diff inspection failed: {exc}"))

        # A source change without corresponding tests is a review signal, not an
        # automatic failure: existing tests may cover it, but a human must confirm.
        source_changes = [p for p in changed_files if p.endswith(".py") and not Path(p).name.startswith("test_") and not Path(p).name.endswith("_test.py")]
        test_changes = [p for p in changed_files if Path(p).name.startswith("test_") or Path(p).name.endswith("_test.py")]
        if source_changes and not test_changes:
            warnings.append("Python source changed without a test file in the diff; review test coverage and regression risk.")

        blocking = [item for item in checks if item.required and item.status in {"failed", "error"}]
        incomplete = [item for item in checks if item.required and item.status == "skipped"]
        review_signals = bool(truncated or (source_changes and not test_changes))
        status = "failed" if blocking else "review_required" if incomplete or review_signals else "verified"

        return VerificationReport(
            schema_version=1,
            project=str(root),
            started_at=started_at,
            duration_seconds=round(time.monotonic() - overall_started, 3),
            status=status,
            checks=checks,
            changed_files=changed_files,
            warnings=warnings,
        )


def write_report(report: VerificationReport, destination: str | Path) -> Path:
    target = Path(destination).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target
