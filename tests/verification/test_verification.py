from __future__ import annotations

import json
from pathlib import Path

import pytest

from orix.core.verification import VerificationEngine, VerificationError, write_report


def _install_fake_tool(monkeypatch, module_name):
    monkeypatch.setattr(
        "orix.core.verification.importlib.util.find_spec",
        lambda name: object() if name == module_name else None,
    )


def test_verification_parses_python_without_executing_it(tmp_path, monkeypatch):
    marker = tmp_path / "executed.txt"
    (tmp_path / "unsafe.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('bad')\n",
        encoding="utf-8",
    )
    report = VerificationEngine().verify(tmp_path)
    syntax = next(item for item in report.checks if item.name == "python_syntax")
    assert syntax.status == "passed"
    assert not marker.exists()


def test_syntax_error_is_a_failure(tmp_path):
    (tmp_path / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    report = VerificationEngine().verify(tmp_path)
    assert report.status == "failed"
    assert next(item for item in report.checks if item.name == "python_syntax").status == "failed"


def test_missing_tests_and_tools_require_review(tmp_path, monkeypatch):
    monkeypatch.setattr("orix.core.verification.importlib.util.find_spec", lambda _: None)
    monkeypatch.setattr("orix.core.verification.shutil.which", lambda _: None)
    report = VerificationEngine().verify(tmp_path)
    assert report.status == "review_required"
    assert next(item for item in report.checks if item.name == "tests").status == "skipped"


def test_pytest_is_executed_as_argument_array(tmp_path, monkeypatch):
    (tmp_path / "test_sample.py").write_text("def test_ok():\n    assert 2 + 2 == 4\n", encoding="utf-8")
    _install_fake_tool(monkeypatch, "pytest")
    commands = []

    def fake_run(command, root, timeout):
        commands.append(command)
        return 0, "1 passed"

    monkeypatch.setattr("orix.core.verification._run", fake_run)
    monkeypatch.setattr("orix.core.verification.shutil.which", lambda _: None)
    report = VerificationEngine().verify(tmp_path)
    assert any(item.name == "tests" and item.status == "passed" for item in report.checks)
    assert commands and all(isinstance(command, list) for command in commands)


def test_lint_type_security_checks_run_when_installed(tmp_path, monkeypatch):
    for name in ("ruff", "mypy", "bandit"):
        _install_fake_tool(monkeypatch, name)
    monkeypatch.setattr("orix.core.verification.shutil.which", lambda _: "/usr/bin/git")
    calls = []

    def fake_run(command, root, timeout):
        calls.append(command)
        if command[1:3] == ["rev-parse", "--show-toplevel"]:
            return 1, "not a repository"
        return 0, ""

    monkeypatch.setattr("orix.core.verification._run", fake_run)
    report = VerificationEngine().verify(tmp_path)
    assert {"ruff", "mypy", "bandit"}.issubset({command[2] for command in calls if len(command) > 2})
    assert all(next(item for item in report.checks if item.name == name).status == "passed"
               for name in ("lint", "types", "security"))


def test_test_failure_fails_verification(tmp_path, monkeypatch):
    (tmp_path / "test_sample.py").write_text("def test_bad():\n    assert False\n", encoding="utf-8")
    _install_fake_tool(monkeypatch, "pytest")
    monkeypatch.setattr("orix.core.verification._run", lambda *args: (1, "assertion failed"))
    monkeypatch.setattr("orix.core.verification.shutil.which", lambda _: None)
    report = VerificationEngine().verify(tmp_path)
    assert report.status == "failed"


def test_timeout_is_reported_as_error(tmp_path, monkeypatch):
    (tmp_path / "test_sample.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    _install_fake_tool(monkeypatch, "pytest")

    def timeout(*args):
        import subprocess
        raise subprocess.TimeoutExpired(["pytest"], 1)

    monkeypatch.setattr("orix.core.verification._run", timeout)
    monkeypatch.setattr("orix.core.verification.shutil.which", lambda _: None)
    report = VerificationEngine().verify(tmp_path)
    assert report.status == "failed"
    assert next(item for item in report.checks if item.name == "tests").status == "error"


def test_report_is_json_serializable_and_written_atomically(tmp_path, monkeypatch):
    monkeypatch.setattr("orix.core.verification.importlib.util.find_spec", lambda _: None)
    monkeypatch.setattr("orix.core.verification.shutil.which", lambda _: None)
    report = VerificationEngine().verify(tmp_path)
    destination = write_report(report, tmp_path / "reports" / "verify.json")
    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["status"] == "review_required"
    assert not destination.with_suffix(".json.tmp").exists()


def test_invalid_project_and_timeout_are_rejected(tmp_path):
    with pytest.raises(VerificationError):
        VerificationEngine().verify(tmp_path / "missing")
    with pytest.raises(VerificationError):
        VerificationEngine().verify(tmp_path, timeout_seconds=0)
