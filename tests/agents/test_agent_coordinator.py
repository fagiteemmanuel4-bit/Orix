import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from orix.core.agent_coordinator import (
    AgentCoordinator,
    AgentIntegrationError,
    ClaudeCodeAdapter,
    CodexCLIAdapter,
    GeminiCLIAdapter,
    _redact,
)


class FakeContext:
    def __init__(self, workspace, permissions=()):
        self.workspace = Path(workspace)
        self.permissions = frozenset(permissions)
        self.events = []

    def require(self, permission):
        if permission not in self.permissions and "admin" not in self.permissions:
            raise PermissionError(permission)

    def emit(self, event_type, payload=None):
        self.events.append((event_type, payload or {}))

    def raise_if_cancelled(self):
        return None


def test_coordinator_registers_only_installed_agents(monkeypatch):
    monkeypatch.setattr("orix.core.agent_coordinator.shutil.which", lambda name: {
        "codex": "/usr/bin/codex",
        "claude": None,
        "gemini": "/usr/bin/gemini",
    }[name])
    monkeypatch.setattr(
        "orix.core.agent_coordinator.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout="v1.0", stderr="", returncode=0),
    )
    coordinator = AgentCoordinator()
    assert coordinator.available() == ["codex", "gemini-cli"]
    assert coordinator.choose("auto") == "codex"
    with pytest.raises(AgentIntegrationError):
        coordinator.choose("claude-code")


def test_codex_command_uses_local_auth_and_restricted_workspace_sandbox(tmp_path):
    adapter = CodexCLIAdapter()
    command = adapter.build_command(
        "/usr/bin/codex", "inspect this repo", tmp_path,
        allow_edits=False, allow_shell=False, model=None,
    )
    assert command[:3] == ["/usr/bin/codex", "exec", "--json"]
    assert "--sandbox" in command
    assert command[command.index("--sandbox") + 1] == "read-only"
    assert "--ask-for-approval" in command
    assert "never" in command
    assert command[-1] == "-"
    assert not any("API_KEY" in item for item in command)


def test_codex_write_mode_keeps_shell_tool_disabled_without_grant(tmp_path):
    command = CodexCLIAdapter().build_command(
        "/usr/bin/codex", "edit a file", tmp_path,
        allow_edits=True, allow_shell=False, model=None,
    )
    assert command[command.index("--sandbox") + 1] == "workspace-write"
    assert command[command.index("--disable") + 1] == "shell_tool"


def test_codex_shell_tool_is_enabled_only_with_explicit_grant(tmp_path):
    command = CodexCLIAdapter().build_command(
        "/usr/bin/codex", "run tests", tmp_path,
        allow_edits=True, allow_shell=True, model=None,
    )
    assert "--disable" not in command


def test_claude_command_uses_plan_mode_by_default(tmp_path):
    command = ClaudeCodeAdapter().build_command(
        "/usr/bin/claude", "inspect", tmp_path,
        allow_edits=False, allow_shell=False, model=None,
    )
    assert command[command.index("--permission-mode") + 1] == "plan"
    assert command[command.index("--permission-prompts") + 1] == "none"
    assert "Bash" not in command


def test_claude_write_and_shell_tools_are_explicit(tmp_path):
    command = ClaudeCodeAdapter().build_command(
        "/usr/bin/claude", "change code", tmp_path,
        allow_edits=True, allow_shell=True, model="sonnet",
    )
    tools = command[command.index("--tools") + 1]
    assert "Edit" in tools and "Write" in tools and "Bash" in tools
    assert command[command.index("--allowedTools") + 1] == "Bash"


def test_gemini_command_uses_headless_json_and_safe_edit_mode(tmp_path):
    command = GeminiCLIAdapter().build_command(
        "/usr/bin/gemini", "inspect", tmp_path,
        allow_edits=True, allow_shell=False, model=None,
    )
    assert "--prompt" not in command
    assert command[command.index("--output-format") + 1] == "stream-json"
    assert command[command.index("--approval-mode") + 1] == "auto_edit"


def test_gemini_rejects_unrestricted_shell_access(tmp_path):
    with pytest.raises(AgentIntegrationError, match="does not expose shell execution"):
        GeminiCLIAdapter().execute(
            FakeContext(tmp_path, ["agent.execute", "workspace.read", "workspace.write", "shell.execute"]),
            {"prompt": "run a shell command", "allow_edits": True, "allow_shell": True},
        )


def test_adapter_executes_without_shell_and_returns_structured_result(tmp_path, monkeypatch):
    adapter = CodexCLIAdapter()
    monkeypatch.setattr(adapter, "probe", lambda: SimpleNamespace(
        installed=True, executable="/usr/bin/codex"
    ))

    class FakeProcess:
        returncode = 0
        def communicate(self, input=None, timeout=None):
            return (
                json.dumps({"type": "thread.started", "thread_id": "thread-1"}) + "\n" +
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Done."}}),
                "",
            )
        def poll(self):
            return 0

    monkeypatch.setattr("orix.core.agent_coordinator.subprocess.Popen", lambda *a, **kw: FakeProcess())
    context = FakeContext(tmp_path, ["agent.execute", "workspace.read"])
    result = adapter.execute(context, {"prompt": "inspect"})
    assert result["response"] == "Done."
    assert result["thread_id"] == "thread-1"
    assert any(name == "agent.process_completed" for name, _ in context.events)


def test_nonzero_agent_exit_is_a_failure(tmp_path, monkeypatch):
    adapter = GeminiCLIAdapter()
    monkeypatch.setattr(adapter, "probe", lambda: SimpleNamespace(
        installed=True, executable="/usr/bin/gemini"
    ))

    class FakeProcess:
        returncode = 2
        def communicate(self, input=None, timeout=None):
            return "", "authentication required"
        def poll(self):
            return 2

    monkeypatch.setattr("orix.core.agent_coordinator.subprocess.Popen", lambda *a, **kw: FakeProcess())
    context = FakeContext(tmp_path, ["agent.execute", "workspace.read"])
    with pytest.raises(AgentIntegrationError, match="exit 2"):
        adapter.execute(context, {"prompt": "inspect"})


def test_secret_redaction_handles_bearer_and_api_keys():
    assert "secret-value" not in _redact("api_key=secret-value")
    assert "token-value" not in _redact("Bearer token-value")


def test_agent_task_requires_explicit_capabilities(tmp_path):
    context = FakeContext(tmp_path, ["agent.execute"])
    with pytest.raises(PermissionError):
        CodexCLIAdapter().execute(context, {"prompt": "inspect"})

def test_auto_selection_prefers_a_signed_in_agent(monkeypatch):
    monkeypatch.setattr(
        "orix.core.agent_coordinator.shutil.which",
        lambda name: "/usr/bin/" + name,
    )

    def fake_run(command, **kwargs):
        if command[1:] == ["login", "status"]:
            return SimpleNamespace(stdout="", stderr="not logged in", returncode=1)
        return SimpleNamespace(stdout="ok", stderr="", returncode=0)

    monkeypatch.setattr("orix.core.agent_coordinator.subprocess.run", fake_run)
    coordinator = AgentCoordinator()
    assert coordinator.choose("auto") == "claude-code"

def test_gemini_parser_returns_final_response_not_prompt_echo(tmp_path):
    adapter = GeminiCLIAdapter()
    context = FakeContext(tmp_path)
    output = chr(10).join([
        json.dumps({"type": "message", "message": {"role": "user", "content": "inspect this"}}),
        json.dumps({"type": "message", "message": {"role": "assistant", "content": "I inspected the files."}}),
        json.dumps({"type": "result", "response": "Final result", "stats": {"tokens": 12}}),
    ])
    response, metadata = adapter.parse_output(output, context)
    assert response == chr(10).join(["I inspected the files.", "Final result"])
    assert metadata["stats"] == {"tokens": 12}

def test_agent_permission_flags_must_be_json_booleans(tmp_path):
    context = FakeContext(tmp_path, ["agent.execute", "workspace.read", "workspace.write"])
    with pytest.raises(AgentIntegrationError, match="JSON booleans"):
        ClaudeCodeAdapter().execute(context, {"prompt": "inspect", "allow_edits": "false"})
