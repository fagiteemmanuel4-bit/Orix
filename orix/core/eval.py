"""Task-based evaluation harness for the Orix coding agent.

Evaluations run in disposable temporary workspaces. A task only passes when its
independent validator proves the expected behavior; agent messages, token
counts, or file modifications are never treated as proof of completion.
"""
from __future__ import annotations

import ast
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple


Validator = Callable[[Path], Tuple[bool, str]]


@dataclass(frozen=True)
class EvaluationTask:
    id: str
    name: str
    prompt: str
    setup: Callable[[Path], None]
    verify: Validator


def _write(path: Path, name: str, content: str) -> None:
    (path / name).write_text(content, encoding="utf-8")


def _setup_syntax(path: Path) -> None:
    _write(path, "buggy.py", "def calculate_total(items):\n    total = 0\n    for item in items\n        total += item\n    return total\n")


def _verify_syntax(path: Path) -> Tuple[bool, str]:
    target = path / "buggy.py"
    if not target.is_file():
        return False, "Expected buggy.py was removed or not created."
    try:
        ast.parse(target.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as exc:
        return False, f"Python syntax remains invalid: {exc}"
    return True, "buggy.py parses successfully with Python's AST parser."


def _setup_endpoint(path: Path) -> None:
    _write(path, "app.py", "class API:\n    def __init__(self):\n        self.routes = {}\n\n    def add_route(self, path, handler):\n        self.routes[path] = handler\n")


def _verify_endpoint(path: Path) -> Tuple[bool, str]:
    target = path / "app.py"
    if not target.is_file():
        return False, "app.py is missing."
    source = target.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
        namespace: Dict[str, Any] = {}
        exec(compile(tree, str(target), "exec"), namespace)
        api_type = namespace.get("API")
        if api_type is None:
            return False, "API class is missing."
        api = api_type()
        handler = getattr(api, "health", None)
        if not callable(handler):
            return False, "API.health handler is missing."
        response = handler()
        if not isinstance(response, dict) or response.get("status") != "ok":
            return False, "API.health must return a dictionary with status='ok'."
        routes = getattr(api, "routes", {})
        if "/health" not in routes:
            return False, "The /health route is not registered."
        if routes["/health"]() != response:
            return False, "The registered /health route does not call the health handler."
    except Exception as exc:
        return False, f"Endpoint behavior check failed: {type(exc).__name__}: {exc}"
    return True, "The /health route is registered and returns the expected response."


def _setup_test(path: Path) -> None:
    _write(path, "math_utils.py", "def add(a, b):\n    return a + b\n")
    _write(path, "test_runner.py", "from math_utils import add\n\ndef test_add():\n    assert add(1, 2) == 4\n")


def _verify_test(path: Path) -> Tuple[bool, str]:
    target = path / "test_runner.py"
    if not target.is_file():
        return False, "test_runner.py is missing."
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(target)],
        cwd=str(path), capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        detail = (result.stdout + "\n" + result.stderr).strip()[-1200:]
        return False, f"pytest did not pass (exit {result.returncode}): {detail}"
    return True, "The benchmark test passes under pytest."


def _setup_architecture(path: Path) -> None:
    _write(path, "README.md", "# Sample service\n\nA small Python service.\n")
    _write(path, "app.py", "from routes import health\n\ndef main():\n    return health()\n")
    _write(path, "routes.py", "def health():\n    return {'status': 'ok'}\n")


def _verify_architecture(path: Path) -> Tuple[bool, str]:
    target = path / "ARCHITECTURE.md"
    if not target.is_file():
        return False, "ARCHITECTURE.md was not created."
    content = target.read_text(encoding="utf-8").lower()
    required = ("app.py", "routes.py", "health")
    missing = [item for item in required if item not in content]
    if missing:
        return False, "Architecture explanation is missing: " + ", ".join(missing)
    if len(content.strip()) < 100:
        return False, "Architecture explanation is too short to be useful."
    return True, "Architecture document describes the actual modules and health flow."


def _setup_refactor(path: Path) -> None:
    _write(path, "math_utils.py", "def add_pair(a, b):\n    return a + b\n\ndef add_triplet(a, b, c):\n    return a + b + c\n")


def _verify_refactor(path: Path) -> Tuple[bool, str]:
    target = path / "math_utils.py"
    if not target.is_file():
        return False, "math_utils.py is missing."
    source = target.read_text(encoding="utf-8")
    try:
        ast.parse(source)
        spec = importlib.util.spec_from_file_location("_orix_eval_math_utils", target)
        if spec is None or spec.loader is None:
            return False, "Could not load the refactored module."
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if module.add_pair(2, 3) != 5 or module.add_triplet(2, 3, 4) != 9:
            return False, "Refactored functions returned incorrect results."
    except Exception as exc:
        return False, f"Refactor behavior check failed: {type(exc).__name__}: {exc}"
    # Both functions must delegate to a shared helper; matching output alone is
    # not enough to claim the requested deduplication was completed.
    tree = ast.parse(source)
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    calls = []
    for name in ("add_pair", "add_triplet"):
        node = functions.get(name)
        calls.append(bool(node and any(isinstance(child, ast.Call) and isinstance(child.func, ast.Name) and child.func.id not in {"range", "len"} for child in ast.walk(node))))
    if not all(calls):
        return False, "Both public functions must delegate to a shared helper."
    return True, "Refactored functions pass runtime checks and share delegated logic."


class OrixEvaluationSuite:
    """Runs five isolated, behavior-verified coding-agent benchmark tasks."""

    def __init__(self, agent_factory: Callable[..., Any] | None = None, timeout_seconds: int = 180):
        self.agent_factory = agent_factory
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def tasks() -> List[EvaluationTask]:
        return [
            EvaluationTask("EVAL-01", "Repair Python syntax", "Fix the syntax error in buggy.py without changing its intended behavior.", _setup_syntax, _verify_syntax),
            EvaluationTask("EVAL-02", "Implement a health endpoint", "Implement and register a /health route on API. It must return {'status': 'ok'}.", _setup_endpoint, _verify_endpoint),
            EvaluationTask("EVAL-03", "Repair a failing test", "Fix test_runner.py so its test correctly verifies add(1, 2) == 3 and passes.", _setup_test, _verify_test),
            EvaluationTask("EVAL-04", "Explain an unfamiliar repository", "Create ARCHITECTURE.md explaining app.py, routes.py, and the health request flow.", _setup_architecture, _verify_architecture),
            EvaluationTask("EVAL-05", "Remove duplicated math logic", "Refactor add_pair and add_triplet to delegate to a shared helper, preserving behavior.", _setup_refactor, _verify_refactor),
        ]

    def run_evaluations(self) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for task in self.tasks():
            temp_dir = Path(tempfile.mkdtemp(prefix="orix-eval-"))
            started = time.monotonic()
            session = None
            try:
                task.setup(temp_dir)
                factory = self.agent_factory
                if factory is None:
                    from orix.core.agent import AgentSession
                    factory = AgentSession
                session = factory(
                    root_path=str(temp_dir),
                    mode="force",
                    initial_prompt=task.prompt,
                    force=True,
                    retry_limit=2,
                )
                session.run()
                completed, notes = task.verify(temp_dir)
                status = "passed" if completed else "failed"
                results.append({
                    "id": task.id,
                    "name": task.name,
                    "completed": completed,
                    "status": status,
                    "iterations": len(getattr(session, "history", []) or []),
                    "tokens_approx": int(getattr(session, "token_usage", 0) or 0),
                    "duration_seconds": round(time.monotonic() - started, 3),
                    "notes": notes,
                })
            except KeyboardInterrupt:
                results.append(self._failure(task, started, "Evaluation interrupted by user.", "interrupted"))
                raise
            except Exception as exc:
                results.append(self._failure(task, started, f"{type(exc).__name__}: {exc}", "error", session))
            finally:
                shutil.rmtree(temp_dir, ignore_errors=True)
        return results

    @staticmethod
    def _failure(task: EvaluationTask, started: float, notes: str, status: str, session: Any = None) -> Dict[str, Any]:
        return {
            "id": task.id,
            "name": task.name,
            "completed": False,
            "status": status,
            "iterations": len(getattr(session, "history", []) or []),
            "tokens_approx": int(getattr(session, "token_usage", 0) or 0),
            "duration_seconds": round(time.monotonic() - started, 3),
            "notes": notes,
        }
