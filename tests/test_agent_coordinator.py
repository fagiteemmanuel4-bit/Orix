"""Tests for the provider-neutral local coding-agent coordinator."""
from pathlib import Path

import pytest

from orix.core.agent_coordinator import (
    AgentNotInstalled,
    ClaudeCodeAdapter,
    CodexAdapter,
    GeminiCLIAdapter,
    builtin_agent_adapters,
)


def test_builtin_adapters_cover_three_local_agent_clis():
    assert [adapter.name for adapter in builtin_agent_adapters()] == [
        "codex", "claude", "gemini"
    ]


def test_codex_uses_workspace_write_sandbox_and_noninteractive_approval():
    command = CodexAdapter().build_command(
        "/usr/bin/codex", "Fix the tests", Path("/workspace"),
        {"workspace.write", "shell.execute"}, None,
    )
    assert command[:3] == ["/usr/bin/codex", "exec", "--json"]
    assert ["--sandbox", "workspace-write"] == command[3:5]
    assert ["--ask-for-approval", "never"] == command[5:7]
    assert "--cd" in command
    assert command[-1] == "Fix the tests"


def test_codex_resumes_its_own_persisted_session():
    command = CodexAdapter().build_command(
        "codex", "Continue", Path("/workspace"),
        {"workspace.write", "shell.execute"},
        {"provider": "codex", "session_id": "thread-123"},
    )
    assert command[:4] == ["codex", "exec", "resume", "thread-123"]


def test_claude_uses_headless_mode_and_only_allows_shell_when_granted():
    adapter = ClaudeCodeAdapter()
    read_only_shell = adapter.build_command(
        "claude", "Inspect", Path("/workspace"), {"workspace.write"}, None
    )
    assert "-p" in read_only_shell
    assert "--output-format" in read_only_shell
    assert "--allowedTools" not in read_only_shell

    with_shell = adapter.build_command(
        "claude", "Fix", Path("/workspace"),
        {"workspace.write", "shell.execute"}, None
    )
    assert with_shell[-2:] == ["--allowedTools", "Bash"]


def test_gemini_uses_sandbox_and_noninteractive_mode():
    command = GeminiCLIAdapter().build_command(
        "gemini", "Fix", Path("/workspace"),
        {"workspace.write", "shell.execute"}, None
    )
    assert "--prompt" in command
    assert "--sandbox" in command
    assert ["--approval-mode", "yolo"] == command[command.index("--approval-mode"):command.index("--approval-mode") + 2]


def test_resume_state_is_not_sent_to_a_different_provider():
    command = GeminiCLIAdapter().build_command(
        "gemini", "Continue", Path("/workspace"),
        {"workspace.write", "shell.execute"},
        {"provider": "codex", "session_id": "thread-123"},
    )
    assert "--resume" not in command


def test_agent_requires_task_permissions_before_starting(monkeypatch):
    from orix.core.agent_coordinator import CodexAdapter

    class Context:
        workspace = Path("/workspace")
        permissions = frozenset()

        def require(self, permission):
            raise PermissionError(permission)

        @property
        def resume_state(self):
            return None

    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: "/usr/bin/codex")
    with pytest.raises(PermissionError, match="workspace.write"):
        CodexAdapter().execute(Context(), {"prompt": "Do work"})


def test_missing_local_cli_has_actionable_message(monkeypatch, tmp_path):
    from orix.core.agent_coordinator import CodexAdapter

    class Context:
        workspace = tmp_path
        permissions = frozenset({"workspace.write", "shell.execute"})
        resume_state = None

        def require(self, permission):
            assert permission in self.permissions

        def emit(self, *args, **kwargs):
            pass

    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: None)
    with pytest.raises(AgentNotInstalled, match="Install codex"):
        CodexAdapter().execute(Context(), {"prompt": "Do work"})

def test_codex_adapter_streams_events_and_checkpoints_provider_session(monkeypatch, tmp_path):
    import io
    import json

    from orix.core.agent_coordinator import CodexAdapter

    output = "\\n".join([
        json.dumps({"type": "thread.started", "thread_id": "thread-abc"}),
        json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Changes completed."}}),
    ]) + "\\n"

    class FakeProcess:
        stdout = io.StringIO(output)

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    class Context:
        workspace = tmp_path
        permissions = frozenset({"workspace.write", "shell.execute"})
        resume_state = None

        def __init__(self):
            self.events = []
            self.checkpoints = []

        def require(self, permission):
            assert permission in self.permissions

        def emit(self, event_type, payload=None):
            self.events.append((event_type, payload))

        def checkpoint(self, value, label="checkpoint"):
            self.checkpoints.append((value, label))

        def raise_if_cancelled(self):
            pass

    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda _: "/usr/bin/codex")
    monkeypatch.setattr("orix.core.agent_coordinator.subprocess.Popen", lambda *a, **k: FakeProcess())
    context = Context()
    result = CodexAdapter().execute(context, {"prompt": "Fix the issue"})

    assert result["session_id"] == "thread-abc"
    assert result["result"] == "Changes completed."
    assert context.checkpoints[0][0]["session_id"] == "thread-abc"
    assert any(event[0] == "agent.stream.event" for event in context.events)
