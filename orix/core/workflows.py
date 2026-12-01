"""Durable multi-stage engineering workflows with explicit governance gates."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import uuid

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

from orix.core.task_engine import TaskEngine, TaskError

DEFAULT_POLICY = {
    "allowed_agents": [],
    "require_git": False,
    "require_clean_worktree": False,
    "approval_permissions": [
        "workspace.write",
        "workspace.delete",
        "shell.execute",
        "network.access",
        "git.commit",
        "git.push",
        "github.pull_request.create",
        "deploy.production",
        "admin",
    ],
    "max_stages": 20,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _load(value: Optional[str], fallback: Any = None) -> Any:
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


@dataclass(frozen=True)
class GitSnapshot:
    is_repository: bool
    branch: Optional[str] = None
    commit: Optional[str] = None
    dirty: Optional[bool] = None
    changed_paths: tuple[str, ...] = ()


@dataclass(frozen=True)
class Workflow:
    id: str
    name: str
    status: str
    definition: Mapping[str, Any]
    git_start: Mapping[str, Any]
    created_at: str
    updated_at: str
    error: Optional[str] = None


@dataclass(frozen=True)
class WorkflowStage:
    workflow_id: str
    key: str
    agent: str
    status: str
    input: Any
    permissions: tuple[str, ...]
    depends_on: tuple[str, ...]
    approval_required: bool
    approved_by: Optional[str]
    approved_at: Optional[str]
    task_id: Optional[str]
    output: Any
    error: Optional[str]


@dataclass(frozen=True)
class WorkflowEvent:
    id: int
    workflow_id: str
    event_type: str
    timestamp: str
    payload: Mapping[str, Any]


class WorkflowError(RuntimeError):
    """Base error for workflow validation and execution."""


class ApprovalRequired(WorkflowError):
    """Raised when an operation is waiting for an explicit human approval."""


class WorkflowEngine:
    """SQLite-backed workflow definitions, stage runs, approvals, and audit events.

    Workflows use the existing TaskEngine for all agent execution. Orix never treats
    an agent completion claim as independent verification.
    """

    def __init__(
        self,
        workspace: str | Path = ".",
        *,
        task_engine: Optional[TaskEngine] = None,
        db_path: Optional[str | Path] = None,
        policy_file: Optional[str | Path] = None,
    ) -> None:
        self.workspace = Path(workspace).resolve()
        self.task_engine = task_engine or TaskEngine(self.workspace)
        self.db_path = Path(db_path) if db_path else self.task_engine.db_path
        if not self.db_path.is_absolute():
            self.db_path = (self.workspace / self.db_path).resolve()
        self.policy = self._load_policy(policy_file)
        self._initialize()
        self._recover_interrupted_workflows()

    def _load_policy(self, policy_file: Optional[str | Path]) -> dict[str, Any]:
        candidates = [Path(policy_file).expanduser()] if policy_file else [
            self.workspace / ".orix" / "workflow.toml",
            self.workspace / "orix-workflow.toml",
        ]
        selected = next((path.resolve() for path in candidates if path.is_file()), None)
        policy = dict(DEFAULT_POLICY)
        if selected is None:
            return policy
        try:
            raw = tomllib.loads(selected.read_text(encoding="utf-8")).get("workflow", {})
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise WorkflowError(f"Could not read workflow policy {selected}: {exc}") from exc
        if not isinstance(raw, dict):
            raise WorkflowError("[workflow] must be a TOML table.")
        unknown = set(raw) - set(DEFAULT_POLICY)
        if unknown:
            raise WorkflowError("Unknown workflow policy key(s): " + ", ".join(sorted(unknown)))
        policy.update(raw)
        if not isinstance(policy["allowed_agents"], list) or not all(isinstance(x, str) for x in policy["allowed_agents"]):
            raise WorkflowError("workflow.allowed_agents must be an array of strings.")
        if not isinstance(policy["approval_permissions"], list) or not all(isinstance(x, str) for x in policy["approval_permissions"]):
            raise WorkflowError("workflow.approval_permissions must be an array of strings.")
        if not isinstance(policy["require_git"], bool) or not isinstance(policy["require_clean_worktree"], bool):
            raise WorkflowError("workflow require_git and require_clean_worktree settings must be booleans.")
        if not isinstance(policy["max_stages"], int) or not 1 <= policy["max_stages"] <= 100:
            raise WorkflowError("workflow.max_stages must be an integer between 1 and 100.")
        return policy

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        return db

    def _initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workflow_runs (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT NOT NULL,
                    definition_json TEXT NOT NULL, git_start_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, error TEXT
                );
                CREATE TABLE IF NOT EXISTS workflow_stages (
                    workflow_id TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
                    stage_key TEXT NOT NULL, agent TEXT NOT NULL, status TEXT NOT NULL,
                    input_json TEXT NOT NULL, permissions_json TEXT NOT NULL,
                    depends_on_json TEXT NOT NULL, approval_required INTEGER NOT NULL,
                    approved_by TEXT, approved_at TEXT, task_id TEXT,
                    output_json TEXT, error TEXT, git_before_json TEXT, git_after_json TEXT,
                    PRIMARY KEY(workflow_id, stage_key)
                );
                CREATE TABLE IF NOT EXISTS workflow_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_id TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL, timestamp TEXT NOT NULL, payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_workflow_runs_status ON workflow_runs(status, created_at);
                CREATE INDEX IF NOT EXISTS idx_workflow_events_run ON workflow_events(workflow_id, id);
            """)
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def _recover_interrupted_workflows(self) -> None:
        """Reconcile workflow rows after TaskEngine has recovered orphaned tasks."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT id FROM workflow_runs WHERE status='running'"
            ).fetchall()
        for item in rows:
            workflow_id = item["id"]
            with closing(self._connect()) as db:
                stages = db.execute(
                    "SELECT stage_key,task_id,status FROM workflow_stages "
                    "WHERE workflow_id=? AND status='running'",
                    (workflow_id,),
                ).fetchall()
            for stage in stages:
                if not stage["task_id"]:
                    continue
                try:
                    task = self.task_engine.get(stage["task_id"])
                except TaskError:
                    continue
                if task.status == "interrupted":
                    self._update_stage(workflow_id, stage["stage_key"], "interrupted", error=task.error)
                    self._set_run(workflow_id, "interrupted", task.error)
                    self._event(workflow_id, "workflow.interrupted", {
                        "stage": stage["stage_key"], "task_id": task.id,
                        "reason": "recovered_after_process_exit",
                    })
                    break

    def git_snapshot(self) -> GitSnapshot:
        git = shutil.which("git")
        if not git:
            return GitSnapshot(False)
        def run(*args: str) -> tuple[int, str]:
            try:
                proc = subprocess.run(
                    [git, "-C", str(self.workspace), *args],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=10, check=False, shell=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                return 1, ""
            return proc.returncode, proc.stdout.strip()
        code, _root = run("rev-parse", "--show-toplevel")
        if code:
            return GitSnapshot(False)
        code_branch, branch = run("branch", "--show-current")
        code_commit, commit = run("rev-parse", "HEAD")
        code_status, status = run("status", "--porcelain")
        if code_branch or code_commit or code_status:
            raise WorkflowError("Could not capture the repository's Git state.")
        paths = tuple(line[3:] for line in status.splitlines() if len(line) > 3)
        return GitSnapshot(True, branch or None, commit or None, bool(status), paths)

    @staticmethod
    def _validate_definition(definition: Mapping[str, Any], max_stages: int) -> list[dict[str, Any]]:
        if not isinstance(definition, Mapping):
            raise WorkflowError("Workflow definition must be a JSON object.")
        name = str(definition.get("name", "")).strip()
        stages = definition.get("stages")
        if not name:
            raise WorkflowError("Workflow name is required.")
        if not isinstance(stages, list) or not stages:
            raise WorkflowError("Workflow must contain a non-empty stages array.")
        if len(stages) > max_stages:
            raise WorkflowError(f"Workflow has {len(stages)} stages; policy limit is {max_stages}.")
        normalized: list[dict[str, Any]] = []
        keys: set[str] = set()
        for item in stages:
            if not isinstance(item, dict):
                raise WorkflowError("Each workflow stage must be an object.")
            key = str(item.get("key", "")).strip()
            agent = str(item.get("agent", "")).strip()
            if not key or key in keys:
                raise WorkflowError("Every stage needs a unique, non-empty key.")
            if not agent:
                raise WorkflowError(f"Stage '{key}' needs an agent.")
            permissions = item.get("permissions", [])
            dependencies = item.get("depends_on", [])
            if not isinstance(permissions, list) or not all(isinstance(x, str) and x.strip() for x in permissions):
                raise WorkflowError(f"Stage '{key}' permissions must be an array of non-empty strings.")
            if not isinstance(dependencies, list) or not all(isinstance(x, str) for x in dependencies):
                raise WorkflowError(f"Stage '{key}' depends_on must be an array of stage keys.")
            if key in dependencies:
                raise WorkflowError(f"Stage '{key}' cannot depend on itself.")
            attempts = item.get("max_attempts", 3)
            if not isinstance(attempts, int) or not 1 <= attempts <= 10:
                raise WorkflowError(f"Stage '{key}' max_attempts must be between 1 and 10.")
            approval = item.get("approval_required", False)
            if not isinstance(approval, bool):
                raise WorkflowError(f"Stage '{key}' approval_required must be a boolean.")
            normalized.append({
                "key": key, "agent": agent, "input": item.get("input", {}),
                "permissions": sorted(set(permissions)), "depends_on": list(dict.fromkeys(dependencies)),
                "approval_required": approval, "max_attempts": attempts,
            })
            keys.add(key)
        for stage in normalized:
            missing = set(stage["depends_on"]) - keys
            if missing:
                raise WorkflowError(f"Stage '{stage['key']}' depends on unknown stage(s): {', '.join(sorted(missing))}.")
        # A deterministic topological sort also rejects dependency cycles.
        pending = {stage["key"]: set(stage["depends_on"]) for stage in normalized}
        ordered: list[dict[str, Any]] = []
        while pending:
            ready = [key for key, deps in pending.items() if not deps]
            if not ready:
                raise WorkflowError("Workflow dependencies contain a cycle.")
            for key in ready:
                ordered.append(next(stage for stage in normalized if stage["key"] == key))
                pending.pop(key)
            for deps in pending.values():
                deps.difference_update(ready)
        return ordered

    def _event(self, workflow_id: str, event_type: str, payload: Mapping[str, Any]) -> None:
        with closing(self._connect()) as db:
            db.execute(
                "INSERT INTO workflow_events(workflow_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (workflow_id, event_type, _now(), _dump(dict(payload))),
            )

    def create(self, definition: Mapping[str, Any]) -> Workflow:
        stages = self._validate_definition(definition, self.policy["max_stages"])
        name = str(definition["name"]).strip()
        for stage in stages:
            if self.policy["allowed_agents"] and stage["agent"] != "orix.verify" and stage["agent"] not in self.policy["allowed_agents"]:
                raise WorkflowError(f"Policy does not allow agent '{stage['agent']}'.")
            if stage["agent"] != "orix.verify":
                self.task_engine.registry.get(stage["agent"])
        snapshot = self.git_snapshot()
        if self.policy["require_git"] and not snapshot.is_repository:
            raise WorkflowError("Workflow policy requires a Git repository.")
        if self.policy["require_clean_worktree"] and snapshot.dirty:
            raise WorkflowError("Workflow policy requires a clean Git working tree.")
        workflow_id, now = str(uuid.uuid4()), _now()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO workflow_runs(id,name,status,definition_json,git_start_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (workflow_id, name, "queued", _dump({"name": name, "stages": stages}),
                 _dump(snapshot.__dict__), now, now),
            )
            for stage in stages:
                approval = stage["approval_required"] or bool(
                    set(stage["permissions"]) & set(self.policy["approval_permissions"])
                )
                db.execute(
                    """INSERT INTO workflow_stages
                    (workflow_id,stage_key,agent,status,input_json,permissions_json,depends_on_json,approval_required)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (workflow_id, stage["key"], stage["agent"], "pending", _dump(stage["input"]),
                     _dump(stage["permissions"]), _dump(stage["depends_on"]), int(approval)),
                )
            db.execute(
                "INSERT INTO workflow_events(workflow_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (workflow_id, "workflow.created", now, _dump({
                    "name": name, "stage_count": len(stages), "git": snapshot.__dict__,
                })),
            )
            db.commit()
        return self.get(workflow_id)

    def get(self, workflow_id: str) -> Workflow:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM workflow_runs WHERE id=?", (workflow_id,)).fetchone()
        if row is None:
            raise WorkflowError(f"Workflow '{workflow_id}' was not found.")
        return Workflow(
            id=row["id"], name=row["name"], status=row["status"],
            definition=_load(row["definition_json"], {}),
            git_start=_load(row["git_start_json"], {}),
            created_at=row["created_at"], updated_at=row["updated_at"], error=row["error"],
        )

    def stages(self, workflow_id: str) -> list[WorkflowStage]:
        self.get(workflow_id)
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM workflow_stages WHERE workflow_id=? ORDER BY rowid",
                (workflow_id,),
            ).fetchall()
        return [WorkflowStage(
            workflow_id=row["workflow_id"], key=row["stage_key"], agent=row["agent"],
            status=row["status"], input=_load(row["input_json"]),
            permissions=tuple(_load(row["permissions_json"], [])),
            depends_on=tuple(_load(row["depends_on_json"], [])),
            approval_required=bool(row["approval_required"]), approved_by=row["approved_by"],
            approved_at=row["approved_at"], task_id=row["task_id"],
            output=_load(row["output_json"]), error=row["error"],
        ) for row in rows]

    def list(self, *, limit: int = 50) -> list[Workflow]:
        if limit < 1:
            raise ValueError("limit must be at least 1.")
        with closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM workflow_runs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [Workflow(
            id=row["id"], name=row["name"], status=row["status"],
            definition=_load(row["definition_json"], {}), git_start=_load(row["git_start_json"], {}),
            created_at=row["created_at"], updated_at=row["updated_at"], error=row["error"],
        ) for row in rows]

    def events(self, workflow_id: str, *, after_id: int = 0) -> list[WorkflowEvent]:
        self.get(workflow_id)
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM workflow_events WHERE workflow_id=? AND id>? ORDER BY id",
                (workflow_id, after_id),
            ).fetchall()
        return [WorkflowEvent(
            id=row["id"], workflow_id=row["workflow_id"], event_type=row["event_type"],
            timestamp=row["timestamp"], payload=_load(row["payload_json"], {}),
        ) for row in rows]

    def approve(self, workflow_id: str, stage_key: str, approver: str) -> WorkflowStage:
        approver = str(approver).strip()
        if not approver:
            raise WorkflowError("An approver identity is required.")
        now = _now()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status,approval_required FROM workflow_stages WHERE workflow_id=? AND stage_key=?",
                (workflow_id, stage_key),
            ).fetchone()
            if row is None:
                raise WorkflowError(f"Stage '{stage_key}' was not found in workflow '{workflow_id}'.")
            if not row["approval_required"]:
                raise WorkflowError(f"Stage '{stage_key}' does not require approval.")
            if row["status"] not in {"pending", "awaiting_approval"}:
                raise WorkflowError(f"Stage '{stage_key}' cannot be approved from state '{row['status']}'.")
            db.execute(
                "UPDATE workflow_stages SET approved_by=?,approved_at=?,status='pending' WHERE workflow_id=? AND stage_key=?",
                (approver, now, workflow_id, stage_key),
            )
            db.execute(
                "UPDATE workflow_runs SET status='queued',updated_at=?,error=NULL WHERE id=?",
                (now, workflow_id),
            )
            db.execute(
                "INSERT INTO workflow_events(workflow_id,event_type,timestamp,payload_json) VALUES(?,?,?,?)",
                (workflow_id, "workflow.stage_approved", now, _dump({"stage": stage_key, "approver": approver})),
            )
            db.commit()
        return next(stage for stage in self.stages(workflow_id) if stage.key == stage_key)

    def _set_run(self, workflow_id: str, status: str, error: Optional[str] = None) -> None:
        now = _now()
        with closing(self._connect()) as db:
            db.execute("UPDATE workflow_runs SET status=?,updated_at=?,error=? WHERE id=?",
                       (status, now, error, workflow_id))

    def _update_stage(self, workflow_id: str, key: str, status: str, **fields: Any) -> None:
        allowed = {"task_id", "output_json", "error", "git_before_json", "git_after_json"}
        if set(fields) - allowed:
            raise ValueError("Unsupported workflow stage update field.")
        assignments = ["status=?"] + [f"{field}=?" for field in fields]
        values = [status, *fields.values(), workflow_id, key]
        with closing(self._connect()) as db:
            db.execute(
                f"UPDATE workflow_stages SET {', '.join(assignments)} WHERE workflow_id=? AND stage_key=?",
                values,
            )

    def _guard_git(self, workflow: Workflow) -> GitSnapshot:
        current = self.git_snapshot()
        start = workflow.git_start
        if start.get("is_repository") and not current.is_repository:
            raise WorkflowError("The workflow's Git repository is no longer available.")
        if start.get("branch") and current.branch != start.get("branch"):
            raise WorkflowError(
                f"Git branch changed from '{start.get('branch')}' to '{current.branch}'. "
                "Workflow paused for human review."
            )
        return current

    def run(self, workflow_id: str) -> Workflow:
        workflow = self.get(workflow_id)
        if workflow.status in {"completed", "failed", "cancelled"}:
            raise WorkflowError(f"Workflow is terminal ({workflow.status}) and cannot be run again.")
        try:
            self._guard_git(workflow)
            self._set_run(workflow_id, "running")
            self._event(workflow_id, "workflow.started", {"resume": workflow.status == "interrupted"})
            stages = self.stages(workflow_id)
            outputs = {stage.key: stage.output for stage in stages if stage.status == "completed"}
            stage_definitions = {item["key"]: item for item in workflow.definition["stages"]}
            for stage in stages:
                if stage.status == "completed":
                    continue
                missing = [dep for dep in stage.depends_on if not any(
                    item.key == dep and item.status == "completed" for item in self.stages(workflow_id)
                )]
                if missing:
                    raise WorkflowError(f"Stage '{stage.key}' is blocked by incomplete dependencies: {', '.join(missing)}.")
                if stage.approval_required and not stage.approved_at:
                    self._update_stage(workflow_id, stage.key, "awaiting_approval")
                    self._set_run(workflow_id, "awaiting_approval")
                    self._event(workflow_id, "workflow.approval_requested", {
                        "stage": stage.key, "agent": stage.agent, "permissions": list(stage.permissions),
                    })
                    return self.get(workflow_id)
                current_git = self._guard_git(self.get(workflow_id))
                self._update_stage(workflow_id, stage.key, "running", git_before_json=_dump(current_git.__dict__))
                self._event(workflow_id, "workflow.stage_started", {"stage": stage.key, "agent": stage.agent})
                if stage.agent == "orix.verify":
                    from orix.core.verification import VerificationEngine, write_report
                    config = stage.input if isinstance(stage.input, dict) else {}
                    try:
                        report = VerificationEngine().verify(
                            self.workspace,
                            base_ref=config.get("base"),
                            timeout_seconds=config.get("timeout_seconds", 600),
                            policy_file=config.get("policy_file"),
                            baseline_report=config.get("baseline_report"),
                        )
                        if config.get("output_path"):
                            write_report(report, config["output_path"])
                    except Exception as exc:
                        raise WorkflowError(f"Independent verification stage '{stage.key}' could not run: {exc}") from exc
                    report_data = report.to_dict()
                    after_git = self.git_snapshot()
                    if report.status == "verified":
                        self._update_stage(
                            workflow_id, stage.key, "completed", output_json=_dump(report_data),
                            git_after_json=_dump(after_git.__dict__), error=None,
                        )
                        outputs[stage.key] = report_data
                        self._event(workflow_id, "workflow.verification_completed", {
                            "stage": stage.key, "status": report.status,
                            "checks": len(report.checks), "git_after": after_git.__dict__,
                        })
                        continue
                    if report.status == "review_required":
                        message = "Independent verification requires human review."
                        self._update_stage(
                            workflow_id, stage.key, "review_required", output_json=_dump(report_data),
                            git_after_json=_dump(after_git.__dict__), error=message,
                        )
                        self._set_run(workflow_id, "review_required", message)
                        self._event(workflow_id, "workflow.verification_review_required", {
                            "stage": stage.key, "status": report.status, "warnings": report.warnings,
                        })
                        return self.get(workflow_id)
                    message = "Independent verification failed."
                    self._update_stage(
                        workflow_id, stage.key, "failed", output_json=_dump(report_data),
                        git_after_json=_dump(after_git.__dict__), error=message,
                    )
                    self._set_run(workflow_id, "failed", message)
                    self._event(workflow_id, "workflow.verification_failed", {
                        "stage": stage.key, "status": report.status, "checks": len(report.checks),
                    })
                    return self.get(workflow_id)

                task_id = stage.task_id
                task = None
                if task_id:
                    task = self.task_engine.get(task_id)
                    if task.status == "interrupted":
                        task = self.task_engine.resume(task_id)
                    elif task.status in {"failed", "cancelled"}:
                        raise WorkflowError(f"Task for stage '{stage.key}' is {task.status}; create a new workflow to retry.")
                else:
                    task_input = {
                        "input": stage.input,
                        "workflow": {
                            "id": workflow_id, "name": workflow.name, "stage": stage.key,
                            "outputs": outputs,
                        },
                    }
                    task = self.task_engine.submit(
                        stage.agent, task_input, permissions=stage.permissions,
                        max_attempts=stage_definitions[stage.key].get("max_attempts", 3),
                        concurrency_key=f"workflow:{self.workspace}",
                    )
                    self._update_stage(workflow_id, stage.key, "running", task_id=task.id)
                result = self.task_engine.run_task(task.id)
                after_git = self.git_snapshot()
                if result.status == "interrupted":
                    self._update_stage(workflow_id, stage.key, "interrupted", git_after_json=_dump(after_git.__dict__))
                    self._set_run(workflow_id, "interrupted", result.error)
                    self._event(workflow_id, "workflow.interrupted", {"stage": stage.key, "task_id": task.id})
                    return self.get(workflow_id)
                if result.status != "completed":
                    self._update_stage(workflow_id, stage.key, "failed", error=result.error, git_after_json=_dump(after_git.__dict__))
                    self._set_run(workflow_id, "failed", result.error)
                    self._event(workflow_id, "workflow.stage_failed", {
                        "stage": stage.key, "task_id": task.id, "error": result.error,
                    })
                    return self.get(workflow_id)
                self._update_stage(
                    workflow_id, stage.key, "completed", output_json=_dump(result.output),
                    git_after_json=_dump(after_git.__dict__), error=None,
                )
                outputs[stage.key] = result.output
                self._event(workflow_id, "workflow.stage_completed", {
                    "stage": stage.key, "task_id": task.id,
                    "git_before": current_git.__dict__, "git_after": after_git.__dict__,
                })
            self._set_run(workflow_id, "completed")
            self._event(workflow_id, "workflow.completed", {"stage_count": len(stages)})
            return self.get(workflow_id)
        except WorkflowError as exc:
            status = "review_required" if "paused for human review" in str(exc) else "failed"
            self._set_run(workflow_id, status, str(exc))
            self._event(workflow_id, "workflow.review_required" if status == "review_required" else "workflow.failed",
                        {"error": str(exc)})
            return self.get(workflow_id)
        except TaskError as exc:
            self._set_run(workflow_id, "failed", str(exc))
            self._event(workflow_id, "workflow.failed", {"error": str(exc)})
            return self.get(workflow_id)

    def create_pull_request(self, workflow_id: str, *, title: str, body: str, base: str = "main") -> str:
        workflow = self.get(workflow_id)
        if workflow.status != "completed":
            raise WorkflowError("A pull request can only be created for a completed workflow.")
        stages = self.stages(workflow_id)
        if not any("github.pull_request.create" in stage.permissions for stage in stages):
            raise WorkflowError("Workflow did not grant github.pull_request.create permission.")
        if not title.strip() or not base.strip():
            raise WorkflowError("Pull request title and base branch are required.")
        snapshot = self._guard_git(workflow)
        if not snapshot.is_repository or not snapshot.branch:
            raise WorkflowError("Pull request creation requires a Git branch.")
        if snapshot.dirty:
            raise WorkflowError("Commit or discard working-tree changes before creating a pull request.")
        git = shutil.which("git")
        gh = shutil.which("gh")
        if not git or not gh:
            raise WorkflowError("Git and GitHub CLI (gh) must be installed for optional pull request creation.")
        remote = subprocess.run(
            [git, "-C", str(self.workspace), "ls-remote", "--exit-code", "--heads", "origin", snapshot.branch],
            capture_output=True, text=True, timeout=20, check=False, shell=False,
        )
        if remote.returncode != 0:
            raise WorkflowError(f"Branch '{snapshot.branch}' is not present on origin; push it explicitly first.")
        proc = subprocess.run(
            [gh, "pr", "create", "--head", snapshot.branch, "--base", base,
             "--title", title, "--body", body],
            cwd=str(self.workspace), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60, check=False, shell=False,
        )
        if proc.returncode != 0:
            raise WorkflowError("GitHub CLI could not create the pull request: " + (proc.stderr.strip() or proc.stdout.strip()))
        url = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
        self._event(workflow_id, "workflow.pull_request_created", {
            "url": url, "branch": snapshot.branch, "base": base, "title": title,
        })
        return url
