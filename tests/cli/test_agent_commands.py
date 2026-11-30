from click.testing import CliRunner

from orix.core.cli import cli


def test_agents_list_reports_missing_local_agents(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: None)
    result = CliRunner().invoke(cli, ["agents", "list"])
    assert result.exit_code == 0
    assert "Claude Code" in result.output
    assert "Codex" in result.output
    assert "Gemini CLI" in result.output
    assert "Not found" in result.output


def test_agents_doctor_explains_local_authentication(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: None)
    result = CliRunner().invoke(cli, ["agents", "doctor"])
    assert result.exit_code == 0
    assert "Orix does not store API keys" in result.output


def test_run_without_installed_agent_fails_with_actionable_message(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: None)
    result = CliRunner().invoke(cli, ["agents", "run", "inspect this repository"])
    assert result.exit_code != 0
    assert "No supported coding-agent CLI was found" in result.output


def test_run_rejects_shell_without_edit_flag(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: "/usr/bin/codex")
    monkeypatch.setattr(
        "orix.core.agent_coordinator.subprocess.run",
        lambda *args, **kwargs: type("Result", (), {"stdout": "codex 1", "stderr": "", "returncode": 0})(),
    )
    result = CliRunner().invoke(cli, ["agents", "run", "--allow-shell", "run tests"])
    assert result.exit_code != 0
    assert "--allow-shell requires --edit" in result.output
