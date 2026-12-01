import json

from click.testing import CliRunner

from orix.core.cli import cli
from orix.core.task_engine import AgentRegistry, CallableAgentAdapter, TaskEngine


def make_task_engine(path):
    registry = AgentRegistry()
    registry.register(CallableAgentAdapter("worker", lambda ctx, value: {"ok": True}))
    return TaskEngine(path, registry=registry)


def test_workflow_cli_start_show_list_and_events(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    engine = make_task_engine(tmp_path)
    monkeypatch.setattr("orix.core.cli._task_engine", lambda: engine)
    spec = tmp_path / "workflow.json"
    spec.write_text(json.dumps({
        "name": "cli workflow",
        "stages": [{"key": "inspect", "agent": "worker", "input": {"prompt": "inspect"}}],
    }), encoding="utf-8")
    runner = CliRunner()
    started = runner.invoke(cli, ["workflow", "start", "--file", str(spec)])
    assert started.exit_code == 0, started.output
    assert "Status: completed" in started.output
    workflow_id = started.output.split("Workflow: ", 1)[1].splitlines()[0]
    shown = runner.invoke(cli, ["workflow", "show", workflow_id])
    assert shown.exit_code == 0, shown.output
    assert "cli workflow" in shown.output
    listed = runner.invoke(cli, ["workflow", "list"])
    assert listed.exit_code == 0, listed.output
    events = runner.invoke(cli, ["workflow", "events", workflow_id])
    assert events.exit_code == 0, events.output
    assert "workflow.completed" in events.output


def test_workflow_cli_requires_named_approver(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    engine = make_task_engine(tmp_path)
    monkeypatch.setattr("orix.core.cli._task_engine", lambda: engine)
    runner = CliRunner()
    spec = tmp_path / "approval.json"
    spec.write_text(json.dumps({
        "name": "approval workflow",
        "stages": [{
            "key": "modify", "agent": "worker", "permissions": ["workspace.write"],
        }],
    }), encoding="utf-8")
    started = runner.invoke(cli, ["workflow", "start", "--file", str(spec)])
    workflow_id = started.output.split("Workflow: ", 1)[1].splitlines()[0]
    missing = runner.invoke(cli, ["workflow", "approve", workflow_id, "--stage", "modify"])
    assert missing.exit_code != 0
    approved = runner.invoke(cli, [
        "workflow", "approve", workflow_id, "--stage", "modify", "--by", "reviewer",
    ])
    assert approved.exit_code == 0, approved.output
    assert "Status: completed" in approved.output
