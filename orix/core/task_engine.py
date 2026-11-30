"""Persistent, provider-neutral task execution for the Orix control plane.

The engine deliberately does not assume that an agent's completion claim is proof.
It records execution state and evidence supplied by adapters; independent verification
remains a separate responsibility.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Protocol


TASK_STATES = {"queued", "running", "completed", "failed", "cancelled", "interrupted"}
TERMINAL_STATES = {"completed", "failed", "cancelled"}
_ALLOWED_TRANSITIONS = {
    "queued": {"running", "cancelled"},
    "running": {"completed", "failed", "cancelled", "interrupted"},
    "interrupted": {"queued", "cancelled"},
    "completed": set(),
    "failed": set(),
    "cancelled": set(),
}
DEFAULT_DB = ".orix/control_plane.sqlite3"


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _loads(value: Optional[str], fallback: Any = None) -> Any:
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


@dataclass(frozen=True)
class Task:
    id: str
    agent: str
    status: str
    input: Any
    output: Any = None
    error: Optional[str] = None
    permissions: tuple[str, ...] = ()
    checkpoint: Any = None
    attempt: int = 0
    max_attempts: int = 1
    created_at: str = ""
    updated_at: str = ""
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    concurrency_key: Optional[str] = None
    cancel_requested: bool = False
    worker_pid: Optional[int] = None


@dataclass(frozen=True)
class ExecutionEvent:
    id: int
    task_id: str
    event_type: str
    timestamp: str
    payload: Mapping[str, Any]


class TaskError(RuntimeError):
    """Base exception for task execution errors."""


class TaskNotFound(TaskError):
    pass


class InvalidTaskTransition(TaskError):
    pass


class PermissionDenied(TaskError):
    pass


class AgentAdapter(Protocol):
    """An agent adapter receives a task context and returns a JSON-serializable result."""

    name: str

    def execute(self, context: "TaskContext", task_input: Any) -> Any:
        ...


@dataclass
class CallableAgentAdapter:
    name: str
    handler: Callable[["TaskContext", Any], Any]

    def execute(self, context: "TaskContext", task_input: Any) -> Any:
        return self.handler(context, task_input)


class AgentRegistry:
    """One stable interface for multiple coding-agent implementations."""

    def __init__(self) -> None:
        self._adapters: Dict[str, AgentAdapter] = {}

    def register(self, adapter: AgentAdapter, *, replace: bool = False) -> None:
        name = str(adapter.name).strip()
        if not name:
            raise ValueError("Agent adapter name cannot be blank.")
        if name in self._adapters and not replace:
            raise ValueError(f"Agent adapter '{name}' is already registered.")
        self._adapters[name] = adapter

    def get(self, name: str) -> AgentAdapter:
        try:
            return self._adapters[name]
        except KeyError as exc:
            raise TaskError(f"No agent adapter registered as '{name}'.") from exc

    def names(self) -> List[str]:
        return sorted(self._adapters)


class TaskContext:
    """Capabilities exposed to an adapter while a task is running."""

    def __init__(self, engine: "TaskEngine", task_id: str, permissions: Iterable[str]):
        self._engine = engine
        self.task_id = task_id
        self.permissions = frozenset(permissions)

    @property
    def workspace(self) -> Path:
        """Resolved workspace assigned to this task's execution engine."""
        return self._engine.workspace

    def require(self, permission: str) -> None:
        if permission not in self.permissions and "admin" not in self.permissions:
            raise PermissionDenied(f"Task '{self.task_id}' lacks permission '{permission}'.")

    def checkpoint(self, value: Any, *, label: str = "checkpoint") -> None:
        """Persist a resume point. Adapters must checkpoint only safe-to-resume state."""
        self._engine._save_checkpoint(self.task_id, value, label)

    @property
    def resume_state(self) -> Any:
        return self._engine.get(self.task_id).checkpoint

    def emit(self, event_type: str, payload: Optional[Mapping[str, Any]] = None) -> None:
        self._engine._event(self.task_id, event_type, dict(payload or {}))

    def raise_if_cancelled(self) -> None:
        if self._engine.cancel_requested(self.task_id):
            raise _TaskCancelled("Cancellation requested.")


class _TaskCancelled(Exception):
    pass


class TaskEngine:
    """SQLite-backed task lifecycle, event journal, resumability and bounded concurrency.

    A running task found after process restart is marked interrupted, never completed.
    Resume is explicit and starts a new attempt using the adapter's persisted checkpoint.
    """

    def __init__(
        self,
        workspace: str | Path = ".",
        *,
        registry: Optional[AgentRegistry] = None,
        max_concurrency: int = 2,
        db_path: Optional[str | Path] = None,
        permission_policy: Optional[Callable[[str, Iterable[str]], bool]] = None,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1.")
        self.workspace = Path(workspace).resolve()
        self.db_path = Path(db_path) if db_path else self.workspace / DEFAULT_DB
        if not self.db_path.is_absolute():
            self.db_path = (self.workspace / self.db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.db_path.parent, 0o700)
        except OSError:
            pass
        self.registry = registry or AgentRegistry()
        self.max_concurrency = max_concurrency
        self.permission_policy = permission_policy or self._default_permission_policy
        self._lock = threading.RLock()
        self._initialize()
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass
        self._recover_orphaned_runs()

    @staticmethod
    def _default_permission_policy(agent: str, permissions: Iterable[str]) -> bool:
        # Explicit permissions are required. "admin" is an explicit grant, not a default.
        return all(isinstance(item, str) and item.strip() for item in permissions)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY,
                    agent TEXT NOT NULL,
                    status TEXT NOT NULL,
                    input_json TEXT NOT NULL,
                    output_json TEXT,
                    error TEXT,
                    permissions_json TEXT NOT NULL,
                    checkpoint_json TEXT,
                    attempt INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    concurrency_key TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    worker_pid INTEGER
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_status_created
                    ON tasks(status, created_at);
                CREATE INDEX IF NOT EXISTS idx_tasks_concurrency
                    ON tasks(concurrency_key, status);
                CREATE TABLE IF NOT EXISTS task_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_task_id ON task_events(task_id, id);
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)").fetchall()}
            if "worker_pid" not in columns:
                db.execute("ALTER TABLE tasks ADD COLUMN worker_pid INTEGER")

    @staticmethod
    def _process_is_alive(pid: int) -> bool:
        """Check local worker liveness without sending a signal on Windows."""
        if os.name == "nt":
            # Windows os.kill(pid, 0) is not a harmless probe on all Python versions.
            # Use process-query APIs and fail closed (assume alive) on uncertainty.
            try:
                import ctypes
                from ctypes import wintypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel32.OpenProcess.restype = wintypes.HANDLE
                kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
                kernel32.GetExitCodeProcess.restype = wintypes.BOOL
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                kernel32.CloseHandle.restype = wintypes.BOOL
                handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
                if not handle:
                    return ctypes.get_last_error() == 5  # Access denied means the process may be alive.
                try:
                    exit_code = wintypes.DWORD()
                    if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                        return True
                    return exit_code.value == 259  # STILL_ACTIVE
                finally:
                    kernel32.CloseHandle(handle)
            except Exception:
                return True
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    def _recover_orphaned_runs(self, *, force: bool = False) -> None:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT id,worker_pid FROM tasks WHERE status='running'").fetchall()
            for row in rows:
                pid = row["worker_pid"]
                if not force and pid and self._process_is_alive(int(pid)):
                    continue
                now = _utcnow()
                db.execute(
                    "UPDATE tasks SET status='interrupted', error=?, updated_at=?, worker_pid=NULL WHERE id=?",
                    ("Process ended while this task was running; explicit resume required.", now, row["id"]),
                )
                db.execute(
                    "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                    (row["id"], "task.interrupted", now, _json({"reason": "process_recovery"})),
                )

    def submit(
        self,
        agent: str,
        task_input: Any,
        *,
        permissions: Iterable[str] = (),
        max_attempts: int = 3,
        concurrency_key: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> Task:
        if not str(agent).strip():
            raise ValueError("Agent name cannot be blank.")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1.")
        grants = tuple(sorted(set(permissions)))
        if not self.permission_policy(agent, grants):
            raise PermissionDenied(f"Permission policy rejected task for agent '{agent}'.")
        # Confirm an adapter exists before accepting work; no phantom queued tasks.
        self.registry.get(agent)
        identifier = task_id or str(uuid.uuid4())
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(
                    """INSERT INTO tasks
                    (id,agent,status,input_json,permissions_json,max_attempts,created_at,updated_at,concurrency_key)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (identifier, agent, "queued", _json(task_input), _json(grants),
                     max_attempts, now, now, concurrency_key),
                )
            except sqlite3.IntegrityError as exc:
                raise TaskError(f"Task '{identifier}' already exists.") from exc
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (identifier, "task.queued", now, _json({"agent": agent, "permissions": grants})),
            )
            db.commit()
        return self.get(identifier)

    def get(self, task_id: str) -> Task:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise TaskNotFound(f"Task '{task_id}' was not found.")
        return self._row_to_task(row)

    def list_tasks(self, *, status: Optional[str] = None, limit: int = 50) -> List[Task]:
        if limit < 1:
            raise ValueError("limit must be at least 1.")
        if status is not None and status not in TASK_STATES:
            raise ValueError(f"Unknown task status '{status}'.")
        with closing(self._connect()) as db:
            if status:
                rows = db.execute(
                    "SELECT * FROM tasks WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [self._row_to_task(row) for row in rows]

    def events(self, task_id: str, *, after_id: int = 0) -> List[ExecutionEvent]:
        self.get(task_id)  # validate task exists
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM task_events WHERE task_id=? AND id>? ORDER BY id",
                (task_id, after_id),
            ).fetchall()
        return [ExecutionEvent(
            id=row["id"], task_id=row["task_id"], event_type=row["event_type"],
            timestamp=row["timestamp"], payload=_loads(row["payload_json"], {}),
        ) for row in rows]

    def resume(self, task_id: str) -> Task:
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,attempt,max_attempts FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(f"Task '{task_id}' was not found.")
            if row["status"] != "interrupted":
                raise InvalidTaskTransition("Only interrupted tasks can be resumed.")
            if row["attempt"] >= row["max_attempts"]:
                raise TaskError("Task has exhausted its configured maximum attempts.")
            db.execute(
                """UPDATE tasks SET status='queued',error=NULL,cancel_requested=0,
                   updated_at=?,finished_at=NULL WHERE id=? AND status='interrupted'""",
                (now, task_id),
            )
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, "task.resumed", now, _json({"next_attempt": row["attempt"] + 1})),
            )
            db.commit()
        return self.get(task_id)

    def cancel(self, task_id: str) -> Task:
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(f"Task '{task_id}' was not found.")
            status = row["status"]
            if status == "queued":
                target, event_type, payload = "cancelled", "task.cancelled", {"reason": "cancelled_before_start"}
                db.execute(
                    "UPDATE tasks SET status='cancelled',updated_at=?,finished_at=?,worker_pid=NULL WHERE id=? AND status='queued'",
                    (now, now, task_id),
                )
            elif status == "running":
                target, event_type, payload = "running", "task.cancel_requested", {}
                db.execute(
                    "UPDATE tasks SET cancel_requested=1,updated_at=? WHERE id=? AND status='running'",
                    (now, task_id),
                )
            elif status == "interrupted":
                target, event_type, payload = "cancelled", "task.cancelled", {"reason": "cancelled_while_interrupted"}
                db.execute(
                    "UPDATE tasks SET status='cancelled',updated_at=?,finished_at=?,worker_pid=NULL WHERE id=? AND status='interrupted'",
                    (now, now, task_id),
                )
            else:
                raise InvalidTaskTransition(f"Cannot cancel a task in state '{status}'.")
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, event_type, now, _json(payload)),
            )
            db.commit()
        return self.get(task_id)

    def run_task(self, task_id: str) -> Task:
        """Claim and execute one queued task synchronously."""
        task = self._claim(task_id)
        if task is None:
            return self.get(task_id)
        context = TaskContext(self, task.id, task.permissions)
        self._event(task.id, "agent.started", {"agent": task.agent, "attempt": task.attempt})
        try:
            context.raise_if_cancelled()
            result = self.registry.get(task.agent).execute(context, task.input)
            context.raise_if_cancelled()
            # Force serialization now, so unsupported result objects fail the task explicitly.
            encoded = _json(result)
            self._finish(task.id, "completed", output_json=encoded)
        except _TaskCancelled as exc:
            self._finish(task.id, "cancelled", error=str(exc))
        except KeyboardInterrupt:
            self._interrupt(task.id, "Execution interrupted by keyboard interrupt.")
            raise
        except Exception as exc:
            self._finish(task.id, "failed", error=f"{type(exc).__name__}: {exc}")
        return self.get(task_id)

    def run_queued(self, *, limit: Optional[int] = None) -> List[Task]:
        """Drain queued work using a bounded worker pool.

        Tasks sharing a concurrency_key are serialized. The scheduler runs another
        dispatch round after active tasks finish so blocked tasks are not stranded.
        """
        selected_ids = [task.id for task in self.list_tasks(status="queued", limit=limit or 1000)]
        if limit is not None:
            selected_ids = selected_ids[:limit]
        if not selected_ids:
            return []
        while True:
            pending = [task_id for task_id in selected_ids if self.get(task_id).status == "queued"]
            if not pending:
                break
            progressed = False
            with ThreadPoolExecutor(max_workers=self.max_concurrency, thread_name_prefix="orix-task") as pool:
                futures = {pool.submit(self.run_task, task_id): task_id for task_id in pending}
                for future in as_completed(futures):
                    future.result()
            progressed = any(self.get(task_id).status != "queued" for task_id in pending)
            if not progressed:
                # Another process may own a matching concurrency key. Do not busy-loop.
                break
        return [self.get(task_id) for task_id in selected_ids]

    def _claim(self, task_id: str) -> Optional[Task]:
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(f"Task '{task_id}' was not found.")
            if row["status"] != "queued":
                db.commit()
                return None
            key = row["concurrency_key"]
            if key and db.execute(
                "SELECT 1 FROM tasks WHERE concurrency_key=? AND status='running' LIMIT 1",
                (key,),
            ).fetchone():
                db.commit()
                return None
            attempt = row["attempt"] + 1
            db.execute(
                """UPDATE tasks SET status='running',attempt=?,started_at=?,updated_at=?,
                   finished_at=NULL,cancel_requested=0,worker_pid=? WHERE id=? AND status='queued'""",
                (attempt, now, now, os.getpid(), task_id),
            )
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, "task.started", now, _json({"attempt": attempt})),
            )
            db.commit()
        return self.get(task_id)

    def _transition(
        self, task_id: str, target: str, *, event_type: Optional[str] = None,
        payload: Optional[Mapping[str, Any]] = None,
    ) -> None:
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(f"Task '{task_id}' was not found.")
            current = row["status"]
            if target not in _ALLOWED_TRANSITIONS.get(current, set()):
                raise InvalidTaskTransition(f"Cannot transition task from '{current}' to '{target}'.")
            db.execute(
                "UPDATE tasks SET status=?,updated_at=?,finished_at=?,worker_pid=NULL WHERE id=? AND status=?",
                (target, now, now if target in TERMINAL_STATES else None, task_id, current),
            )
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, event_type or f"task.{target}", now, _json(dict(payload or {}))),
            )
            db.commit()


    def _finish(
        self, task_id: str, status: str, *, output_json: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        if status not in {"completed", "failed", "cancelled"}:
            raise ValueError("Invalid final task status.")
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(f"Task '{task_id}' was not found.")
            current = row["status"]
            if status not in _ALLOWED_TRANSITIONS.get(current, set()):
                raise InvalidTaskTransition(f"Cannot finish task from '{current}' as '{status}'.")
            db.execute(
                """UPDATE tasks SET status=?,output_json=?,error=?,updated_at=?,finished_at=?,
                   worker_pid=NULL WHERE id=? AND status=?""",
                (status, output_json, error, now, now, task_id, current),
            )
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, f"task.{status}", now, _json({"error": error} if error else {"has_output": output_json is not None})),
            )
            db.commit()


    def _interrupt(self, task_id: str, reason: str) -> None:
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(f"Task '{task_id}' was not found.")
            current = row["status"]
            if "interrupted" not in _ALLOWED_TRANSITIONS.get(current, set()):
                raise InvalidTaskTransition(f"Cannot interrupt task from '{current}'.")
            db.execute(
                "UPDATE tasks SET status='interrupted',error=?,updated_at=?,worker_pid=NULL WHERE id=? AND status=?",
                (reason, now, task_id, current),
            )
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, "task.interrupted", now, _json({"reason": reason})),
            )
            db.commit()


    def _save_checkpoint(self, task_id: str, value: Any, label: str) -> None:
        now = _utcnow()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise TaskNotFound(f"Task '{task_id}' was not found.")
            if row["status"] != "running":
                raise InvalidTaskTransition("Checkpoints can only be saved while a task is running.")
            db.execute(
                "UPDATE tasks SET checkpoint_json=?,updated_at=? WHERE id=? AND status='running'",
                (_json(value), now, task_id),
            )
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, "task.checkpoint", now, _json({"label": label})),
            )
            db.commit()


    def _event(self, task_id: str, event_type: str, payload: Mapping[str, Any]) -> None:
        if not event_type or not isinstance(event_type, str):
            raise ValueError("Event type must be a non-empty string.")
        self.get(task_id)
        with closing(self._connect()) as db:
            db.execute(
                "INSERT INTO task_events(task_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (task_id, event_type, _utcnow(), _json(dict(payload))),
            )

    def cancel_requested(self, task_id: str) -> bool:
        with closing(self._connect()) as db:
            row = db.execute("SELECT cancel_requested FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise TaskNotFound(f"Task '{task_id}' was not found.")
        return bool(row["cancel_requested"])

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> Task:
        return Task(
            id=row["id"], agent=row["agent"], status=row["status"],
            input=_loads(row["input_json"]), output=_loads(row["output_json"]),
            error=row["error"], permissions=tuple(_loads(row["permissions_json"], [])),
            checkpoint=_loads(row["checkpoint_json"]), attempt=row["attempt"],
            max_attempts=row["max_attempts"], created_at=row["created_at"],
            updated_at=row["updated_at"], started_at=row["started_at"],
            finished_at=row["finished_at"], concurrency_key=row["concurrency_key"],
            cancel_requested=bool(row["cancel_requested"]),
            worker_pid=row["worker_pid"],
        )
