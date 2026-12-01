from click.testing import CliRunner

from orix.core.cli import cli


def test_agents_list_reports_local_cli_availability(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: None)
    result = CliRunner().invoke(cli, ["agents", "list"])
    assert result.exit_code == 0
    assert "Local Coding Agents" in result.output
    assert "codex" in result.output
    assert "claude" in result.output
    assert "gemini" in result.output
    assert "does not ask for or store model API keys" in result.output


def test_run_requires_explicit_write_and_shell_approval():
    result = CliRunner().invoke(
        cli, ["agents", "run", "--agent", "codex", "Fix a bug"]
    )
    assert result.exit_code != 0
    assert "--allow-write" in result.output
    assert "--allow-shell" in result.output
