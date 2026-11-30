"""Local coding-agent integrations for the Orix task control plane.

Adapters invoke installed agent CLIs and reuse their existing local login state.
Orix never requests, stores, or manages model-provider API keys.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from orix.core.task_engine import AgentRegistry, TaskContext, TaskError


class AgentIntegrationError(TaskError):
    """A local coding-agent integration could not complete."""


class AgentNotInstalled(AgentIntegrationError):
    pass


class AgentNotAuthenticated(AgentIntegrationError):
    pass


class AgentExecutionTimeout(AgentIntegrationError):
    pass


_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|authorization)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"),
)


def _redact(value: str) -> str:
    result = value
    for pattern in _SECRET_PATTERNS:
        def mask(match):
            return f"{match.group(1)}=[REDACTED]" if match.lastindex else "Bearer [REDACTED]"
        result = pattern.sub(mask, result)
    return result


@dataclass(frozen=True)
class AgentStatus:
    name: str
    display_name: str
    installed: bool
    executable: Optional[str] = None
    version: Optional[str] = None
    authentication: str = "not_checked"
    detail: Optional[str] = None


class LocalAgentAdapter:
    """Base class for local CLI agents using their own saved authentication."""

    name = "local-agent"
    display_name = "Local coding agent"
    executable = ""
    version_args: Sequence[str] = ("--version",)
    supports_shell = False
    requires_shell_for_write = False
    auth_probe_args: Sequence[str] = ()

    def __init__(self, *, timeout_seconds: int = 1800) -> None:
        self.timeout_seconds = timeout_seconds

    def probe(self) -> AgentStatus:
        binary = shutil.which(self.executable)
        if not binary:
            return AgentStatus(
                self.name, self.display_name, False,
                detail=f"'{self.executable}' was not found on PATH.",
            )
        version = None
        try:
            result = subprocess.run(
                [binary, *self.version_args],
                capture_output=True, text=True, timeout=10, check=False,
                stdin=subprocess.DEVNULL,
            )
            version = (result.stdout or result.stderr).strip().splitlines()[0][:160] if (result.stdout or result.stderr).strip() else None
        except (OSError, subprocess.SubprocessError):
            pass
        authentication = "not_checked"
        if self.auth_probe_args:
            try:
                auth_result = subprocess.run(
                    [binary, *self.auth_probe_args],
                    capture_output=True, text=True, timeout=10, check=False,
                    stdin=subprocess.DEVNULL,
                )
                authentication = "authenticated" if auth_result.returncode == 0 else "not_authenticated"
            except (OSError, subprocess.SubprocessError):
                authentication = "not_checked"
        detail = "Installed. Authentication is handled by the agent's own CLI."
        if authentication == "not_authenticated":
            detail = "Installed but not signed in. Use the agent's normal login command."
        elif authentication == "authenticated":
            detail = "Installed and the CLI reports an active login."
        return AgentStatus(
            self.name, self.display_name, True, binary, version,
            authentication=authentication, detail=detail,
        )

    def build_command(
        self,
        binary: str,
        prompt: str,
        workspace: Path,
        *,
        allow_edits: bool,
        allow_shell: bool,
        model: Optional[str],
    ) -> List[str]:
        raise NotImplementedError

    def parse_output(self, stdout: str, context: TaskContext) -> Tuple[str, Dict[str, Any]]:
        """Return final user-facing response and adapter metadata."""
        messages: List[str] = []
        metadata: Dict[str, Any] = {"events": 0}
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, TypeError):
                continue
            if not isinstance(event, dict):
                continue
            metadata["events"] += 1
            event_type = str(event.get("type") or event.get("event") or "unknown")
            context.emit("agent.stream_event", {
                "agent": self.name,
                "event_type": event_type[:80],
            })
            text = self._extract_text(event)
            if text:
                messages.append(text)
            for key in ("session_id", "thread_id"):
                if event.get(key):
                    metadata[key] = str(event[key])
        if not messages and stdout.strip():
            return stdout.strip(), metadata
        return "\n".join(messages).strip(), metadata

    @staticmethod
    def _extract_text(event: Mapping[str, Any]) -> Optional[str]:
        for key in ("result", "response", "text"):
            value = event.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        item = event.get("item")
        if isinstance(item, dict):
            if item.get("type") in {"agent_message", "message"}:
                value = item.get("text") or item.get("content")
                if isinstance(value, str) and value.strip():
                    return value.strip()
        message = event.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                parts = [part.get("text", "") for part in content if isinstance(part, dict)]
                joined = "\n".join(part for part in parts if part)
                if joined:
                    return joined
        return None

    def execute(self, context: TaskContext, task_input: Any) -> Dict[str, Any]:
        if not isinstance(task_input, Mapping):
            raise AgentIntegrationError("Agent task input must be a JSON object.")
        prompt = task_input.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise AgentIntegrationError("Agent task input requires a non-empty 'prompt'.")
        context.require("agent.execute")
        context.require("workspace.read")

        allow_edits = task_input.get("allow_edits", False)
        allow_shell = task_input.get("allow_shell", False)
        if not isinstance(allow_edits, bool) or not isinstance(allow_shell, bool):
            raise AgentIntegrationError("allow_edits and allow_shell must be JSON booleans.")
        if allow_edits:
            context.require("workspace.write")
            if self.requires_shell_for_write and not allow_shell:
                raise AgentIntegrationError("This agent's writable sandbox also permits shell commands. Add --allow-shell to grant that capability explicitly, or run without --edit.")
        if allow_shell:
            context.require("shell.execute")
            if not allow_edits:
                raise AgentIntegrationError("Shell execution requires explicit workspace.write permission too.")
            if not self.supports_shell:
                raise AgentIntegrationError(f"{self.display_name} does not expose shell execution through Orix's safe headless profile.")

        timeout = task_input.get("timeout_seconds", self.timeout_seconds)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise AgentIntegrationError("timeout_seconds must be a positive number.")
        timeout = min(int(timeout), 7200)
        model = task_input.get("model")
        if model is not None and (not isinstance(model, str) or not model.strip()):
            raise AgentIntegrationError("model must be a non-empty string when provided.")

        status = self.probe()
        if not status.installed or not status.executable:
            raise AgentNotInstalled(status.detail or f"{self.display_name} is not installed.")
        command = self.build_command(
            status.executable, prompt.strip(), context.workspace,
            allow_edits=allow_edits, allow_shell=allow_shell, model=model,
        )
        context.emit("agent.process_started", {
            "agent": self.name,
            "executable": Path(status.executable).name,
            "workspace": str(context.workspace),
            "write_access": allow_edits,
            "shell_access": allow_shell,
        })
        started = time.monotonic()
        process = None
        try:
            process = subprocess.Popen(
                command,
                cwd=str(context.workspace),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
            )
            input_sent = False
            while True:
                context.raise_if_cancelled()
                elapsed = time.monotonic() - started
                if elapsed > timeout:
                    process.terminate()
                    try:
                        process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
                    raise AgentExecutionTimeout(
                        f"{self.display_name} exceeded the {timeout}-second execution timeout."
                    )
                try:
                    if input_sent:
                        stdout, stderr = process.communicate(timeout=0.25)
                    else:
                        stdout, stderr = process.communicate(input=prompt.strip(), timeout=0.25)
                        input_sent = True
                    break
                except subprocess.TimeoutExpired:
                    input_sent = True
                    continue
        except KeyboardInterrupt:
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise
        except BaseException:
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise

        duration = round(time.monotonic() - started, 3)
        stdout = stdout or ""
        stderr = _redact(stderr or "")
        if process.returncode != 0:
            detail = stderr.strip()[-3000:] or f"CLI exited with code {process.returncode}."
            raise AgentIntegrationError(
                f"{self.display_name} failed (exit {process.returncode}): {detail}"
            )
        response, metadata = self.parse_output(stdout, context)
        if not response:
            response = "The agent process completed without a final text response."
        context.emit("agent.process_completed", {
            "agent": self.name,
            "exit_code": process.returncode,
            "duration_seconds": duration,
        })
        return {
            "agent": self.name,
            "display_name": self.display_name,
            "response": response,
            "exit_code": process.returncode,
            "duration_seconds": duration,
            **metadata,
        }


class ClaudeCodeAdapter(LocalAgentAdapter):
    name = "claude-code"
    auth_probe_args = ("auth", "status")
    display_name = "Claude Code"
    executable = "claude"
    supports_shell = True

    def build_command(self, binary, prompt, workspace, *, allow_edits, allow_shell, model):
        tools = ["Read", "Glob", "Grep"]
        permission_mode = "plan"
        if allow_edits:
            tools.extend(["Edit", "Write"])
            permission_mode = "acceptEdits"
        if allow_shell:
            tools.append("Bash")
        command = [
            binary, "-p", "--output-format", "stream-json", "--verbose",
            "--permission-prompts", "none",
            "--permission-mode", permission_mode,
            "--tools", ",".join(tools),
            "--add-dir", str(workspace),
        ]
        if model:
            command.extend(["--model", model])
        if allow_shell:
            # Shell access is only enabled when the task explicitly grants shell.execute.
            command.extend(["--allowedTools", "Bash"])
        return command

    def parse_output(self, stdout, context):
        messages: List[str] = []
        metadata: Dict[str, Any] = {"events": 0}
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            metadata["events"] += 1
            event_type = str(event.get("type") or "unknown")
            context.emit("agent.stream_event", {"agent": self.name, "event_type": event_type[:80]})
            if event_type == "result":
                if event.get("is_error"):
                    raise AgentIntegrationError("Claude Code reported an execution error.")
                result = event.get("result")
                if isinstance(result, str) and result.strip():
                    messages.append(result.strip())
                for key in ("session_id", "total_cost_usd", "duration_ms", "usage"):
                    if key in event:
                        metadata[key] = event[key]
            elif event_type == "system" and event.get("session_id"):
                metadata["session_id"] = event["session_id"]
        if not messages and stdout.strip():
            return stdout.strip(), metadata
        return "\n".join(messages), metadata


class CodexCLIAdapter(LocalAgentAdapter):
    name = "codex"
    auth_probe_args = ("login", "status")
    requires_shell_for_write = True
    display_name = "OpenAI Codex CLI"
    executable = "codex"
    supports_shell = True

    def build_command(self, binary, prompt, workspace, *, allow_edits, allow_shell, model):
        sandbox = "workspace-write" if allow_edits and allow_shell else ("workspace-write" if allow_edits else "read-only")
        command = [
            binary, "exec", "--json", "--cd", str(workspace),
            "--sandbox", sandbox, "--ask-for-approval", "never",
        ]
        if model:
            command.extend(["--model", model])
        command.append("-")
        return command

    def parse_output(self, stdout, context):
        messages: List[str] = []
        metadata: Dict[str, Any] = {"events": 0}
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            metadata["events"] += 1
            event_type = str(event.get("type") or "unknown")
            context.emit("agent.stream_event", {"agent": self.name, "event_type": event_type[:80]})
            if event_type == "thread.started":
                metadata["thread_id"] = event.get("thread_id")
            elif event_type == "item.completed":
                item = event.get("item", {})
                if isinstance(item, dict) and item.get("type") == "agent_message":
                    text = item.get("text")
                    if isinstance(text, str) and text.strip():
                        messages.append(text.strip())
            elif event_type == "turn.completed":
                metadata["usage"] = event.get("usage")
            elif event_type == "turn.failed":
                error = event.get("error")
                if error:
                    raise AgentIntegrationError(f"Codex turn failed: {_redact(str(error))[:2000]}")
        if not messages and stdout.strip():
            return stdout.strip(), metadata
        return "\n".join(messages), metadata


class GeminiCLIAdapter(LocalAgentAdapter):
    name = "gemini-cli"
    display_name = "Gemini CLI"
    executable = "gemini"

    def build_command(self, binary, prompt, workspace, *, allow_edits, allow_shell, model):
        command = [binary, "--output-format", "stream-json"]
        command.extend(["--approval-mode", "auto_edit" if allow_edits else "default"])
        if model:
            command.extend(["--model", model])
        return command

    def parse_output(self, stdout, context):
        messages: List[str] = []
        metadata: Dict[str, Any] = {"events": 0}
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            metadata["events"] += 1
            event_type = str(event.get("type") or "unknown")
            context.emit("agent.stream_event", {"agent": self.name, "event_type": event_type[:80]})
            if event_type == "result":
                response = event.get("response")
                if isinstance(response, str) and response.strip():
                    messages.append(response.strip())
                stats = event.get("stats")
                if isinstance(stats, dict):
                    metadata["stats"] = stats
                if event.get("session_id"):
                    metadata["session_id"] = str(event["session_id"])
            elif event_type == "message":
                message = event.get("message")
                if isinstance(message, dict) and message.get("role") == "assistant":
                    content = message.get("content")
                    if isinstance(content, str) and content.strip():
                        messages.append(content.strip())
        if not messages and stdout.strip():
            return stdout.strip(), metadata
        return "\n".join(messages), metadata


class AgentCoordinator:
    """Discovers installed local agents and exposes one shared registry."""

    ADAPTERS = (CodexCLIAdapter, ClaudeCodeAdapter, GeminiCLIAdapter)

    def __init__(self) -> None:
        self.adapters = [adapter_type() for adapter_type in self.ADAPTERS]
        self.statuses = [adapter.probe() for adapter in self.adapters]
        self.registry = AgentRegistry()
        for adapter, status in zip(self.adapters, self.statuses):
            if status.installed:
                self.registry.register(adapter)

    def available(self) -> List[str]:
        return self.registry.names()

    def choose(self, preferred: str = "auto") -> str:
        available = self.available()
        statuses = {status.name: status for status in self.statuses}
        if preferred == "auto":
            if not available:
                raise AgentNotInstalled(
                    "No supported coding-agent CLI was found. Install Claude Code, Codex CLI, or Gemini CLI and sign in using that tool's normal login."
                )
            for name in ("codex", "claude-code", "gemini-cli"):
                if name in available and statuses[name].authentication == "authenticated":
                    return name
            # Gemini currently has no stable non-interactive auth-status command.
            for name in ("codex", "claude-code", "gemini-cli"):
                if name in available and statuses[name].authentication == "not_checked":
                    return name
            raise AgentNotAuthenticated(
                "Supported agent CLIs are installed, but none reports an active login. Sign in using the chosen agent's normal CLI login, then retry."
            )
        if preferred not in available:
            raise AgentNotInstalled(
                f"'{preferred}' is not available. Run 'orix agents doctor' to inspect local agent installations."
            )
        if statuses[preferred].authentication == "not_authenticated":
            raise AgentNotAuthenticated(
                f"{statuses[preferred].display_name} is installed but not signed in. Run its normal login command, then retry."
            )
        return preferred

    def register_into(self, registry: AgentRegistry) -> None:
        for adapter in self.adapters:
            if adapter.name in self.available():
                registry.register(adapter)
