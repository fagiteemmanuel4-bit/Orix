from __future__ import annotations

import subprocess

import pytest

from orix.core.task_engine import AgentRegistry, CallableAgentAdapter, TaskEngine
from orix.core.workflows import WorkflowEngine, WorkflowError


def make_engines(tmp_path, handler=None, **kwargs):
    registry = AgentRegistry()
    registry.register(CallableAgentAdapter("worker", handler or (lambda ctx, value: {"received": value})))
    tasks = TaskEngine(tmp_path, registry=registry)
    workflows = WorkflowEngine(tmp_path, task_engine=tasks, **kwargs)
    return tasks, workflows


def init_git(path):
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Orix Test"], check=True)
    (path / "README.md").write_text("initial\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "initial"], check=True, capture_output=True)


def definition(stages=None):
    return {
        "name": "release preparation",
        "stages": stages or [
            {"key": "inspect", "agent": "worker", "input": {"goal": "inspect"}},
            {"key": "implement", "agent": "worker", "input": {"goal": "implement"}, "depends_on": ["inspect"]},
            {"key": "verify", "agent": "worker", "input": {"goal": "verify"}, "depends_on": ["implement"]},
        ],
    }


def test_workflow_runs_ordered_stages_and_persists_outputs(tmp_path):
    calls = []

    def handler(ctx, value):
        calls.append(value["workflow"]["stage"])
        return {"stage": value["workflow"]["stage"], "prior": value["workflow"]["outputs"]}

    tasks, workflows = make_engines(tmp_path, handler)
    workflow = workflows.create(definition())
    result = workflows.run(workflow.id)
    assert result.status == "completed"
    assert calls == ["inspect", "implement", "verify"]
    stages = workflows.stages(workflow.id)
    assert [stage.status for stage in stages] == ["completed", "completed", "completed"]
    assert stages[1].output["prior"]["inspect"]["stage"] == "inspect"
    assert all(stage.task_id for stage in stages)
    assert tasks.list_tasks()


def test_sensitive_permissions_require_human_approval_before_execution(tmp_path):
    calls = []
    tasks, workflows = make_engines(tmp_path, lambda ctx, value: calls.append(value) or {"ok": True})
    spec = definition([{
        "key": "modify", "agent": "worker", "input": {"prompt": "change files"},
        "permissions": ["workspace.write"],
    }])
    workflow = workflows.create(spec)
    waiting = workflows.run(workflow.id)
    assert waiting.status == "awaiting_approval"
    assert calls == []
    stage = workflows.approve(workflow.id, "modify", "emmanuel")
    assert stage.approved_by == "emmanuel"
    completed = workflows.run(workflow.id)
    assert completed.status == "completed"
    assert len(calls) == 1
    assert any(event.event_type == "workflow.stage_approved" for event in workflows.events(workflow.id))


def test_explicit_approval_required_even_without_sensitive_permission(tmp_path):
    _, workflows = make_engines(tmp_path)
    workflow = workflows.create(definition([{
        "key": "review", "agent": "worker", "approval_required": True,
    }]))
    assert workflows.run(workflow.id).status == "awaiting_approval"


def test_workflow_rejects_dependency_cycles_and_missing_dependencies(tmp_path):
    _, workflows = make_engines(tmp_path)
    with pytest.raises(WorkflowError, match="cycle"):
        workflows.create(definition([
            {"key": "a", "agent": "worker", "depends_on": ["b"]},
            {"key": "b", "agent": "worker", "depends_on": ["a"]},
        ]))
    with pytest.raises(WorkflowError, match="unknown stage"):
        workflows.create(definition([{"key": "a", "agent": "worker", "depends_on": ["missing"]}]))


def test_workflow_rejects_unknown_agents_and_policy_disallowed_agents(tmp_path):
    tasks, workflows = make_engines(tmp_path)
    with pytest.raises(Exception):
        workflows.create(definition([{"key": "a", "agent": "missing"}]))
    policy = tmp_path / "policy.toml"
    policy.write_text('[workflow]\nallowed_agents = ["other"]\n', encoding="utf-8")
    with pytest.raises(WorkflowError, match="does not allow"):
        WorkflowEngine(tmp_path, task_engine=tasks, policy_file=policy).create(
            definition([{"key": "a", "agent": "worker"}])
        )


def test_git_branch_and_commit_are_recorded_and_branch_switch_requires_review(tmp_path):
    init_git(tmp_path)
    _, workflows = make_engines(tmp_path)
    workflow = workflows.create(definition([{"key": "inspect", "agent": "worker"}]))
    assert workflow.git_start["is_repository"] is True
    assert workflow.git_start["branch"]
    subprocess.run(["git", "-C", str(tmp_path), "checkout", "-b", "unexpected"], check=True, capture_output=True)
    result = workflows.run(workflow.id)
    assert result.status == "review_required"
    assert "branch changed" in result.error


def test_workflow_events_are_append_only_audit_history(tmp_path):
    _, workflows = make_engines(tmp_path)
    workflow = workflows.create(definition([{"key": "inspect", "agent": "worker"}]))
    workflows.run(workflow.id)
    events = workflows.events(workflow.id)
    kinds = [event.event_type for event in events]
    assert kinds[0] == "workflow.created"
    assert "workflow.started" in kinds
    assert "workflow.stage_started" in kinds
    assert "workflow.stage_completed" in kinds
    assert kinds[-1] == "workflow.completed"
    assert [event.id for event in events] == sorted(event.id for event in events)


def test_workflow_definition_survives_engine_recreation(tmp_path):
    tasks, workflows = make_engines(tmp_path)
    workflow = workflows.create(definition([{"key": "inspect", "agent": "worker"}]))
    restored = WorkflowEngine(tmp_path, task_engine=tasks).get(workflow.id)
    assert restored.id == workflow.id
    assert restored.definition["name"] == "release preparation"
    assert len(WorkflowEngine(tmp_path, task_engine=tasks).stages(workflow.id)) == 1


def test_stage_max_attempts_is_passed_to_task_engine(tmp_path):
    _, workflows = make_engines(tmp_path)
    workflow = workflows.create(definition([{
        "key": "inspect", "agent": "worker", "max_attempts": 5,
    }]))
    workflows.run(workflow.id)
    stage = workflows.stages(workflow.id)[0]
    assert stage.task_id
    assert workflows.task_engine.get(stage.task_id).max_attempts == 5


def test_pull_request_creation_requires_completed_workflow_and_explicit_permission(tmp_path):
    _, workflows = make_engines(tmp_path)
    workflow = workflows.create(definition([{"key": "inspect", "agent": "worker"}]))
    with pytest.raises(WorkflowError, match="completed workflow"):
        workflows.create_pull_request(workflow.id, title="Change", body="Details")
    completed = workflows.run(workflow.id)
    assert completed.status == "completed"
    with pytest.raises(WorkflowError, match="did not grant"):
        workflows.create_pull_request(workflow.id, title="Change", body="Details")


def test_interrupted_workflow_resumes_from_existing_task_checkpoint(tmp_path):
    attempts = []

    def handler(ctx, value):
        attempts.append(value["workflow"]["stage"])
        ctx.checkpoint({"safe_step": 1}, label="before-retry")
        if len(attempts) == 1:
            raise KeyboardInterrupt()
        return {"resumed": ctx.resume_state}

    tasks, workflows = make_engines(tmp_path, handler)
    workflow = workflows.create(definition([{"key": "implement", "agent": "worker"}]))
    with pytest.raises(KeyboardInterrupt):
        workflows.run(workflow.id)
    interrupted_task = workflows.stages(workflow.id)[0].task_id
    assert tasks.get(interrupted_task).status == "interrupted"
    workflows = WorkflowEngine(tmp_path, task_engine=tasks)
    assert workflows.get(workflow.id).status == "interrupted"
    completed = workflows.run(workflow.id)
    assert completed.status == "completed"
    assert attempts == ["implement", "implement"]
    assert workflows.stages(workflow.id)[0].output["resumed"] == {"safe_step": 1}


def test_project_policy_can_require_git_and_a_clean_worktree(tmp_path):
    init_git(tmp_path)
    tasks, _ = make_engines(tmp_path)
    policy = tmp_path / "strict-workflow.toml"
    policy.write_text(
        '[workflow]\nrequire_git = true\nrequire_clean_worktree = true\n',
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("uncommitted change\n", encoding="utf-8")
    strict = WorkflowEngine(tmp_path, task_engine=tasks, policy_file=policy)
    with pytest.raises(WorkflowError, match="clean Git working tree"):
        strict.create(definition([{"key": "inspect", "agent": "worker"}]))


def test_workflow_can_run_native_independent_verification_stage(tmp_path):
    _, workflows = make_engines(tmp_path)
    policy = tmp_path / "verify-policy.toml"
    policy.write_text(
        "[verification]\nrequire_tests = false\nrequire_lint = false\n"
        "require_types = false\nrequire_security = false\nrequire_diff_impact = false\n",
        encoding="utf-8",
    )
    workflow = workflows.create(definition([
        {"key": "verify", "agent": "orix.verify", "input": {"policy_file": str(policy)}},
    ]))
    completed = workflows.run(workflow.id)
    assert completed.status == "completed"
    stage = workflows.stages(workflow.id)[0]
    assert stage.status == "completed"
    assert stage.task_id is None
    assert stage.output["status"] == "verified"
    assert any(event.event_type == "workflow.verification_completed" for event in workflows.events(workflow.id))
