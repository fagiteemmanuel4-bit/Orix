from click.testing import CliRunner

from orix.core.cli import cli


def test_task_cli_lists_builtin_agent_registry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["task", "agents"])
    assert result.exit_code == 0
    assert "Registered Orix Agents" in result.output
    assert "codex" in result.output
    assert "claude" in result.output
    assert "gemini" in result.output


def test_task_cli_lists_empty_queue(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["task", "list"])
    assert result.exit_code == 0
    assert "Orix Task Queue" in result.output


def test_task_submit_requires_json_input(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ["task", "submit", "missing-agent", "--input", "{bad"])
    assert result.exit_code != 0
    assert "Invalid JSON input" in result.output
