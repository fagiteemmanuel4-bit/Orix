import threading
import time

import pytest

from orix.core.task_engine import (
    AgentRegistry, CallableAgentAdapter, InvalidTaskTransition,
    PermissionDenied, TaskEngine, TaskError,
)


def make_engine(tmp_path, handler=None, **kwargs):
    registry = AgentRegistry()
    registry.register(CallableAgentAdapter("test-agent", handler or (lambda ctx, value: {"echo": value})))
    return TaskEngine(tmp_path, registry=registry, **kwargs)


def test_task_lifecycle_persists_input_output_and_events(tmp_path):
    engine = make_engine(tmp_path)
    task = engine.submit("test-agent", {"prompt": "hello"}, permissions=["workspace.read"])
    assert task.status == "queued"
    completed = engine.run_task(task.id)
    assert completed.status == "completed"
    assert completed.input == {"prompt": "hello"}
    assert completed.output == {"echo": {"prompt": "hello"}}
    kinds = [event.event_type for event in engine.events(task.id)]
    assert "task.queued" in kinds
    assert "task.started" in kinds
    assert "task.completed" in kinds


def test_adapter_can_checkpoint_and_read_resume_state(tmp_path):
    def handler(ctx, value):
        ctx.checkpoint({"step": 2, "safe_to_repeat": False}, label="after-step-2")
        return {"resumed_from": ctx.resume_state}
    engine = make_engine(tmp_path, handler)
    task = engine.submit("test-agent", {"work": "x"})
    result = engine.run_task(task.id)
    assert result.status == "completed"
    assert result.checkpoint == {"step": 2, "safe_to_repeat": False}
    assert any(e.event_type == "task.checkpoint" for e in engine.events(task.id))


def test_startup_marks_orphaned_running_task_interrupted(tmp_path):
    engine = make_engine(tmp_path)
    task = engine.submit("test-agent", "work")
    claimed = engine._claim(task.id)
    assert claimed.status == "running"
    restarted = make_engine(tmp_path)
    restarted._recover_orphaned_runs(force=True)  # Simulate the previous worker process exiting.
    interrupted = restarted.get(task.id)
    assert interrupted.status == "interrupted"
    assert interrupted.finished_at is None
    resumed = restarted.resume(task.id)
    assert resumed.status == "queued"
    assert restarted.run_task(task.id).status == "completed"


def test_task_permissions_are_explicit_and_enforced(tmp_path):
    def handler(ctx, value):
        ctx.require("workspace.write")
        return True
    engine = make_engine(tmp_path, handler)
    task = engine.submit("test-agent", "write")
    result = engine.run_task(task.id)
    assert result.status == "failed"
    assert "workspace.write" in result.error

    granted = engine.submit("test-agent", "write", permissions=["workspace.write"])
    assert engine.run_task(granted.id).status == "completed"


def test_permission_policy_can_reject_submission(tmp_path):
    registry = AgentRegistry()
    registry.register(CallableAgentAdapter("test-agent", lambda ctx, value: value))
    engine = TaskEngine(tmp_path, registry=registry, permission_policy=lambda agent, grants: False)
    with pytest.raises(PermissionDenied):
        engine.submit("test-agent", "work")


def test_agent_registry_is_shared_interface_and_rejects_duplicate_names(tmp_path):
    engine = make_engine(tmp_path)
    engine.registry.register(CallableAgentAdapter("second-agent", lambda ctx, value: value))
    assert engine.registry.names() == ["second-agent", "test-agent"]
    with pytest.raises(ValueError):
        engine.registry.register(CallableAgentAdapter("test-agent", lambda ctx, value: None))


def test_concurrency_runs_multiple_agents_and_respects_worker_limit(tmp_path):
    lock = threading.Lock()
    active = 0
    peak = 0
    def handler(ctx, value):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return value
    registry = AgentRegistry()
    registry.register(CallableAgentAdapter("one", handler))
    registry.register(CallableAgentAdapter("two", handler))
    engine = TaskEngine(tmp_path, registry=registry, max_concurrency=2)
    tasks = [engine.submit("one" if i % 2 == 0 else "two", i) for i in range(6)]
    results = engine.run_queued()
    assert len(results) == 6
    assert all(task.status == "completed" for task in results)
    assert 1 < peak <= 2


def test_concurrency_key_serializes_related_tasks(tmp_path):
    lock = threading.Lock()
    active = 0
    peak = 0
    def handler(ctx, value):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return value
    engine = make_engine(tmp_path, handler, max_concurrency=3)
    tasks = [engine.submit("test-agent", i, concurrency_key="same-project") for i in range(4)]
    engine.run_queued()
    assert peak == 1
    assert all(engine.get(task.id).status == "completed" for task in tasks)


def test_cancel_queued_task_and_reject_illegal_transition(tmp_path):
    engine = make_engine(tmp_path)
    task = engine.submit("test-agent", "work")
    assert engine.cancel(task.id).status == "cancelled"
    with pytest.raises(InvalidTaskTransition):
        engine.resume(task.id)


def test_failed_task_is_not_marked_completed(tmp_path):
    engine = make_engine(tmp_path, lambda ctx, value: (_ for _ in ()).throw(RuntimeError("boom")))
    task = engine.submit("test-agent", "work")
    failed = engine.run_task(task.id)
    assert failed.status == "failed"
    assert failed.output is None
    assert "boom" in failed.error


def test_resume_requires_interrupted_state_and_available_attempt(tmp_path):
    engine = make_engine(tmp_path)
    task = engine.submit("test-agent", "work", max_attempts=1)
    engine._claim(task.id)
    engine2 = make_engine(tmp_path)
    engine2._recover_orphaned_runs(force=True)
    with pytest.raises(TaskError):
        # Recovery has one attempt consumed; max_attempts=1 prohibits another attempt.
        engine2.resume(task.id)

def test_non_json_output_fails_instead_of_being_stringified(tmp_path):
    engine = make_engine(tmp_path, lambda ctx, value: object())
    task = engine.submit("test-agent", "work")
    result = engine.run_task(task.id)
    assert result.status == "failed"
    assert "not JSON serializable" in result.error

def test_worker_liveness_probe_recognizes_current_process():
    import os
    assert TaskEngine._process_is_alive(os.getpid())
