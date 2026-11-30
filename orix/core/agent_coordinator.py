"""Local coding-agent adapters and a provider-neutral coordinator.

Orix never collects model API keys. These adapters invoke the user's own installed
coding-agent CLIs, which retain responsibility for their own sign-in and billing.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Type

from orix.core.task_engine import AgentRegistry, TaskContext, TaskEngine, TaskError


MAX_PROMPT_CHARS = 100_000
MAX_CAPTURE_CHARS = 2_000_000
DEFAULT_TIMEOUT_SECONDS = 3_600
MAX_TIMEOUT_SECONDS = 14_400


class AgentNotInstalled(TaskError):
    """Raised when a requested local agent executable is not on PATH."""


class AgentExecutionError(TaskError):
    """Raised when a local coding agent exits unsuccessfully."""


@dataclass(frozen=True)
class AgentAvailability:
    name: str
    executable: str
    installed: bool
    path: Optional[str] = None
    version: Optional[str] = None
    authentication: str = "Managed by the installed agent; Orix does not request API keys."


class LocalCodingAgent:
    """Base adapter for a locally installed, non-interactive coding agent."""

    name = "base"
    executable = ""
    version_args: Sequence[str] = ("--version")

    def availability(self) -> AgentAvailability:
        path = shutil.which(self.executable)
        version = None
        if path:
            try:
                result = subprocess.run(
                    [path, *self.version_args],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                    shell=False,
                )
                version = (result.stdout or result.stderr).strip().splitlines()
                version = version[0][:160] if version else None
            except (OSError, subprocess.TimeoutExpired):
                version = "Installed (version unavailable)"
        return AgentAvailability(
            name=self.name,
            executable=self.executable,
            installed=bool(path),
            path=path,
            version=version,
        )

    def build_command(
        self,
        executable: str,
        prompt: str,
        workspace: Path,
        permissions: Iterable[str],
        resume_state: Any,
    ) -> List[str]:
        raise NotImplementedError

    def execute(self, context: TaskContext, task_input: Any) -> Mapping[str, Any]:
        if not isinstance(task_input, dict):
            raise ValueError("Coding-agent task input must be a JSON object.")
        prompt = task_input.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Coding-agent task input requires a non-empty 'prompt'.")
        if len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError(f"Prompt exceeds the {MAX_PROMPT_CHARS} character limit.")

        context.require("workspace.write")
        context.require("shell.execute")

        timeout = task_input.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
        if isinstance(timeout, bool) or not isinstance(timeout, int):
            raise ValueError("'timeout_seconds' must be an integer.")
        if timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
            raise ValueError(f"'timeout_seconds' must be between 1 and {MAX_TIMEOUT_SECONDS}.")

        executable = shutil.which(self.executable)
        if not executable:
            raise AgentNotInstalled(
                f"{self.name} is not installed or not available on PATH. "
                f"Install {self.executable} and sign in using its own CLI."
            )

        workspace = context.workspace
        command = self.build_command(
            executable, prompt, workspace, context.permissions, context.resume_state
        )
        context.emit("agent.process.started", {
            "agent": self.name,
            "executable": self.executable,
            "workspace": str(workspace),
            "resuming": bool(context.resume_state),
        })

        lines: queue.Queue[Optional[str]] = queue.Queue()
        captured: List[str] = []
        captured_chars = 0
        session_id: Optional[str] = None
        final_text: Optional[str] = None
        overflow = False

        try:
            process = subprocess.Popen(
                command,
                cwd=str(workspace),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                shell=False,
                close_fds=(os.name != "nt"),
            )
        except OSError as exc:
            raise AgentExecutionError(f"Could not start {self.name}: {exc}") from exc

        def read_output() -> None:
            try:
                assert process.stdout is not None
                for line in process.stdout:
                    lines.put(line)
            finally:
                lines.put(None)

        reader = threading.Thread(target=read_output, name=f"orix-{self.name}-output", daemon=True)
        reader.start()
        started = time.monotonic()
        reader_finished = False
        try:
            while process.poll() is None or not reader_finished:
                context.raise_if_cancelled()
                if time.monotonic() - started > timeout:
                    raise TimeoutError(f"{self.name} exceeded the {timeout}-second task timeout.")
                try:
                    line = lines.get(timeout=0.2)
                except queue.Empty:
                    continue
                if line is None:
                    reader_finished = True
                    continue
                if captured_chars < MAX_CAPTURE_CHARS:
                    remaining = MAX_CAPTURE_CHARS - captured_chars
                    captured.append(line[:remaining])
                    captured_chars += min(len(line), remaining)
                    if len(line) > remaining:
                        overflow = True
                else:
                    overflow = True
                try:
                    event = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if not isinstance(event, dict):
                    continue
                event_session = self._session_id(event)
                if event_session and event_session != session_id:
                    session_id = event_session
                    context.checkpoint(
                        {"provider": self.name, "session_id": session_id},
                        label="provider-session",
                    )
                event_type = str(event.get("type") or event.get("event") or "output")
                text_value = self._message_text(event)
                if text_value:
                    final_text = text_value
                context.emit("agent.stream.event", {
                    "agent": self.name,
                    "provider_event": event_type[:100],
                })
            return_code = process.wait()
        except BaseException:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise
        finally:
            if process.stdout:
                process.stdout.close()
            reader.join(timeout=1)

        output_text = "".join(captured)
        if return_code != 0:
            tail = output_text[-4_000:].strip()
            raise AgentExecutionError(
                f"{self.name} exited with code {return_code}."
                + (f" Output: {tail}" if tail else "")
            )

        if final_text is None:
            final_text = self._extract_text(output_text)
        context.emit("agent.process.completed", {
            "agent": self.name,
            "exit_code": return_code,
            "output_truncated": overflow,
            "session_id_available": bool(session_id),
        })
        return {
            "agent": self.name,
            "session_id": session_id,
            "result": final_text or "Agent process completed without a final text message.",
            "exit_code": return_code,
            "output_truncated": overflow,
        }

    def _session_id(self, event: Mapping[str, Any]) -> Optional[str]:
        for key in ("session_id", "thread_id"):
            value = event.get(key)
            if isinstance(value, str) and value:
                return value
        item = event.get("item")
        if isinstance(item, dict):
            value = item.get("thread_id") or item.get("session_id")
            if isinstance(value, str) and value:
                return value
        return None

    def _message_text(self, event: Mapping[str, Any]) -> Optional[str]:
        for key in ("result", "text", "content", "message"):
            value = event.get(key)
            if isinstance(value, str) and value.strip():
                return value
        item = event.get("item")
        if isinstance(item, dict):
            value = item.get("text")
            if isinstance(value, str) and value.strip():
                return value
            content = item.get("content")
            if isinstance(content, list):
                parts = [part.get("text", "") for part in content if isinstance(part, dict)]
                joined = "".join(part for part in parts if isinstance(part, str))
                if joined.strip():
                    return joined
        message = event.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, list):
                parts = [part.get("text", "") for part in content if isinstance(part, dict)]
                joined = "".join(part for part in parts if isinstance(part, str))
                if joined.strip():
                    return joined
        return None

    def _extract_text(self, output: str) -> Optional[str]:
        candidates = []
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except (TypeError, ValueError):
                continue
            if isinstance(event, dict):
                text_value = self._message_text(event)
                if text_value:
                    candidates.append(text_value)
        if candidates:
            return candidates[-1]
        return output[-MAX_CAPTURE_CHARS:].strip() or None


class CodexAdapter(LocalCodingAgent):
    name = "codex"
    executable = "codex"

    def build_command(self, executable, prompt, workspace, permissions, resume_state):
        session_id = _resume_id(resume_state, self.name)
        prefix = [executable, "exec"]
        if session_id:
            prefix.extend(["resume", session_id])
        prefix.extend([
            "--json",
            "--sandbox", "workspace-write",
            "--ask-for-approval", "never",
            "--cd", str(workspace),
            prompt,
        ])
        return prefix


class ClaudeCodeAdapter(LocalCodingAgent):
    name = "claude"
    executable = "claude"

    def build_command(self, executable, prompt, workspace, permissions, resume_state):
        command = [
            executable, "-p", prompt,
            "--output-format", "stream-json",
            "--verbose",
            "--permission-mode", "acceptEdits",
        ]
        session_id = _resume_id(resume_state, self.name)
        if session_id:
            command.extend(["--resume", session_id])
        if "shell.execute" in permissions or "admin" in permissions:
            command.extend(["--allowedTools", "Bash"])
        return command


class GeminiCLIAdapter(LocalCodingAgent):
    name = "gemini"
    executable = "gemini"

    def build_command(self, executable, prompt, workspace, permissions, resume_state):
        command = [
            executable, "--prompt", prompt,
            "--output-format", "stream-json",
            "--sandbox",
            "--approval-mode", "yolo",
        ]
        session_id = _resume_id(resume_state, self.name)
        if session_id:
            command.extend(["--resume", session_id])
        return command


def _resume_id(state: Any, provider: str) -> Optional[str]:
    if isinstance(state, dict) and state.get("provider") == provider:
        value = state.get("session_id")
        if isinstance(value, str) and value:
            return value
    return None


def builtin_agent_adapters() -> List[LocalCodingAgent]:
    """Return the first-party adapters supported by Orix."""
    return [CodexAdapter(), ClaudeCodeAdapter(), GeminiCLIAdapter()]


class AgentCoordinator:
    """High-level coordinator facade over the persistent Orix task engine."""

    def __init__(
        self,
        workspace: str | Path = ".",
        *,
        max_concurrency: int = 2,
        engine: Optional[TaskEngine] = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.adapters = builtin_agent_adapters()
        registry = AgentRegistry()
        for adapter in self.adapters:
            registry.register(adapter)
        self.engine = engine or TaskEngine(
            self.workspace, registry=registry, max_concurrency=max_concurrency
        )

    def available_agents(self) -> List[AgentAvailability]:
        return [adapter.availability() for adapter in self.adapters]

    def submit(
        self,
        agent: str,
        prompt: str,
        *,
        allow_write: bool = False,
        allow_shell: bool = False,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        max_attempts: int = 2,
        concurrency_key: Optional[str] = None,
    ):
        if not allow_write or not allow_shell:
            raise TaskError("Agent execution requires explicit workspace.write and shell.execute grants.")
        permissions = []
        if allow_write:
            permissions.append("workspace.write")
        if allow_shell:
            permissions.append("shell.execute")
        return self.engine.submit(
            agent,
            {"prompt": prompt, "timeout_seconds": timeout_seconds},
            permissions=permissions,
            max_attempts=max_attempts,
            concurrency_key=concurrency_key or str(self.workspace),
        )

    def run(
        self,
        agent: str,
        prompt: str,
        *,
        allow_write: bool = False,
        allow_shell: bool = False,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ):
        task = self.submit(
            agent, prompt,
            allow_write=allow_write,
            allow_shell=allow_shell,
            timeout_seconds=timeout_seconds,
            max_attempts=1,
        )
        return self.engine.run_task(task.id)


def register_builtin_adapters(registry: AgentRegistry) -> None:
    """Register first-party adapters into an existing task registry."""
    for adapter in builtin_agent_adapters():
        registry.register(adapter)
