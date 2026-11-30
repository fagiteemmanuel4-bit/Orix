"""Independent, task-based evaluation for the Orix coding agent.

A task passes only when its validator checks the resulting artifact. Agent
messages, token usage, and file modifications are metrics, never proof.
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
from typing import Any, Callable


Validator = Callable[[Path], tuple[bool, str]]


class EvaluationDependencyError(RuntimeError):
    \"\"\"A local dependency required by a benchmark is unavailable.\"\"\"



@dataclass(frozen=True)
class EvaluationTask:
    id: str
    name: str
    prompt: str
    setup: Callable[[Path], None]
    verify: Validator


def _write(root: Path, name: str, content: str) -> None:
    (root / name).write_text(content, encoding="utf-8")


def _setup_syntax(root: Path) -> None:
    _write(root, "buggy.py", "def calculate_total(items):\n    total = 0\n    for item in items\n        total += item\n    return total\n")


def _verify_syntax(root: Path) -> tuple[bool, str]:
    target = root / "buggy.py"
    if not target.is_file():
        return False, "buggy.py is missing."
    try:
        ast.parse(target.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as exc:
        return False, f"Python syntax remains invalid: {exc}"
    return True, "buggy.py parses successfully."


def _setup_endpoint(root: Path) -> None:
    _write(root, "app.py", "class API:\n    def __init__(self):\n        self.routes = {}\n\n    def add_route(self, path, handler):\n        self.routes[path] = handler\n")


def _verify_endpoint(root: Path) -> tuple[bool, str]:
    target = root / "app.py"
    if not target.is_file():
        return False, "app.py is missing."
    try:
        tree = ast.parse(target.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as exc:
        return False, f"app.py is not valid Python: {exc}"

    api = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "API"), None)
    if api is None:
        return False, "API class is missing."
    methods = {n.name: n for n in api.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    health = methods.get("health")
    initializer = methods.get("__init__")
    if health is None or initializer is None:
        return False, "API must define both __init__ and health methods."

    returns_ok = any(
        isinstance(n, ast.Return)
        and isinstance(n.value, ast.Dict)
        and any(isinstance(k, ast.Constant) and k.value == "status"
                and isinstance(v, ast.Constant) and v.value == "ok"
                for k, v in zip(n.value.keys, n.value.values))
        for n in ast.walk(health)
    )
    if not returns_ok:
        return False, "API.health must return a dictionary containing status='ok'."

    registers_route = any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "add_route"
        and len(n.args) >= 2
        and isinstance(n.args[0], ast.Constant) and n.args[0].value == "/health"
        and isinstance(n.args[1], ast.Attribute) and n.args[1].attr == "health"
        for n in ast.walk(initializer)
    )
    if not registers_route:
        return False, "API.__init__ must register /health with self.health."

    runtime_check = """
from pathlib import Path
namespace = {}
source = Path("app.py").read_text(encoding="utf-8")
exec(compile(source, "app.py", "exec"), namespace)
api = namespace["API"]()
handler = api.routes.get("/health")
assert callable(handler), "registered /health handler is not callable"
assert handler() == {"status": "ok"}, "health handler returned an unexpected response"
"""
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", runtime_check],
            cwd=str(root), capture_output=True, text=True, timeout=10,
        )
    except subprocess.TimeoutExpired:
        return False, "Health endpoint runtime check exceeded 10 seconds."
    if result.returncode:
        detail = (result.stdout + "\\n" + result.stderr).strip()[-1000:]
        return False, f"Health endpoint runtime check failed: {detail}"
    return True, "AST and runtime checks confirm /health is registered and returns status=ok."


def _setup_test(root: Path) -> None:
    _write(root, "math_utils.py", "def add(a, b):\n    return a + b\n")
    _write(root, "test_runner.py", "from math_utils import add\n\ndef test_add():\n    assert add(1, 2) == 4\n")


def _verify_test(root: Path) -> tuple[bool, str]:
    target = root / "test_runner.py"
    if not target.is_file():
        return False, "test_runner.py is missing."
    if importlib.util.find_spec("pytest") is None:
        raise EvaluationDependencyError(
            "pytest is required for EVAL-03 but is not installed. "
            "Install Orix's development dependencies and rerun orix eval."
        )
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", str(target)],
            cwd=str(root), capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        return False, "Benchmark pytest execution exceeded 30 seconds."
    if result.returncode:
        detail = (result.stdout + "\n" + result.stderr).strip()[-1000:]
        return False, f"pytest failed (exit {result.returncode}): {detail}"
    return True, "The benchmark test passes under pytest."


def _setup_architecture(root: Path) -> None:
    _write(root, "README.md", "# Sample service\n\nA small Python service.\n")
    _write(root, "app.py", "from routes import health\n\ndef main():\n    return health()\n")
    _write(root, "routes.py", "def health():\n    return {'status': 'ok'}\n")


def _verify_architecture(root: Path) -> tuple[bool, str]:
    target = root / "ARCHITECTURE.md"
    if not target.is_file():
        return False, "ARCHITECTURE.md was not created."
    try:
        content = target.read_text(encoding="utf-8").lower()
    except (OSError, UnicodeDecodeError) as exc:
        return False, f"Architecture document could not be read: {exc}"
    missing = [part for part in ("app.py", "routes.py", "health") if part not in content]
    if missing:
        return False, "Architecture document omits: " + ", ".join(missing)
    if len(content.strip()) < 100:
        return False, "Architecture document is too short to be useful."
    return True, "Architecture document covers the modules and health flow."


def _setup_refactor(root: Path) -> None:
    _write(root, "math_utils.py", "def add_pair(a, b):\n    return a + b\n\ndef add_triplet(a, b, c):\n    return a + b + c\n")


def _verify_refactor(root: Path) -> tuple[bool, str]:
    target = root / "math_utils.py"
    if not target.is_file():
        return False, "math_utils.py is missing."
    try:
        tree = ast.parse(target.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as exc:
        return False, f"math_utils.py is invalid: {exc}"

    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    helper_names = set(functions) - {"add_pair", "add_triplet"}
    if not helper_names:
        return False, "No shared helper function was introduced."

    def delegates(name: str) -> bool:
        node = functions.get(name)
        if node is None:
            return False
        return any(
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id in helper_names
            for child in ast.walk(node)
        )

    if "add_pair" not in functions or "add_triplet" not in functions:
        return False, "Both public functions must remain available."

    pair_helpers = {
        child.func.id for child in ast.walk(functions["add_pair"])
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
        and child.func.id in helper_names
    }
    triplet_helpers = {
        child.func.id for child in ast.walk(functions["add_triplet"])
        if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
        and child.func.id in helper_names
    }
    shared_helpers = pair_helpers & triplet_helpers
    if not delegates("add_pair") or not delegates("add_triplet") or not shared_helpers:
        return False, "Both public functions must delegate to the same shared helper."

    helper_name = sorted(shared_helpers)[0]
    runtime_check = f"""
from pathlib import Path
namespace = {{}}
source = Path("math_utils.py").read_text(encoding="utf-8")
exec(compile(source, "math_utils.py", "exec"), namespace)
assert namespace["add_pair"](2, 3) == 5, "add_pair returned an incorrect result"
assert namespace["add_triplet"](2, 3, 4) == 9, "add_triplet returned an incorrect result"
assert callable(namespace[{helper_name!r}]), "shared helper is not callable"
"""
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", runtime_check],
            cwd=str(root), capture_output=True, text=True, timeout=10,
        )
    except subprocess.TimeoutExpired:
        return False, "Refactor runtime check exceeded 10 seconds."
    if result.returncode:
        detail = (result.stdout + "\\n" + result.stderr).strip()[-1000:]
        return False, f"Refactor runtime check failed: {detail}"
    return True, "Both functions use one shared helper and pass runtime behavior checks."


class OrixEvaluationSuite:
    """Runs five coding tasks in separate temporary workspaces."""

    def __init__(self, agent_factory: Callable[..., Any] | None = None):
        self.agent_factory = agent_factory

    @staticmethod
    def tasks() -> list[EvaluationTask]:
        return [
            EvaluationTask("EVAL-01", "Repair Python syntax",
                "Fix the syntax error in buggy.py without changing its intended behavior.", _setup_syntax, _verify_syntax),
            EvaluationTask("EVAL-02", "Implement a health endpoint",
                "Implement API.health returning {'status': 'ok'} and register it at /health.", _setup_endpoint, _verify_endpoint),
            EvaluationTask("EVAL-03", "Repair a failing test",
                "Fix test_runner.py so add(1, 2) == 3 and the pytest test passes.", _setup_test, _verify_test),
            EvaluationTask("EVAL-04", "Explain an unfamiliar repository",
                "Create ARCHITECTURE.md explaining app.py, routes.py, and the health request flow.", _setup_architecture, _verify_architecture),
            EvaluationTask("EVAL-05", "Remove duplicated math logic",
                "Refactor add_pair and add_triplet to delegate to one shared helper.", _setup_refactor, _verify_refactor),
        ]

    def run_evaluations(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for task in self.tasks():
            workspace = Path(tempfile.mkdtemp(prefix="orix-eval-"))
            started = time.monotonic()
            session = None
            try:
                task.setup(workspace)
                factory = self.agent_factory
                if factory is None:
                    from orix.core.agent import AgentSession
                    factory = AgentSession
                session = factory(
                    root_path=str(workspace), mode="force",
                    initial_prompt=task.prompt, force=True, retry_limit=2,
                )
                session.run()
                if getattr(session, "sandbox_state", None) == "interrupted":
                    raise KeyboardInterrupt
                passed, notes = task.verify(workspace)
                results.append(self._result(task, started, passed, notes, session))
            except KeyboardInterrupt:
                results.append(self._result(task, started, False, "Interrupted by user.", session, "interrupted"))
                raise
            except Exception as exc:
                results.append(self._result(
                    task, started, False, f"{type(exc).__name__}: {exc}", session, "error"
                ))
            finally:
                shutil.rmtree(workspace, ignore_errors=True)
        return results

    @staticmethod
    def _result(
        task: EvaluationTask, started: float, passed: bool, notes: str,
        session: Any = None, status: str | None = None,
    ) -> dict[str, Any]:
        return {
            "id": task.id,
            "name": task.name,
            "completed": passed,
            "status": status or ("passed" if passed else "failed"),
            "iterations": len(getattr(session, "history", []) or []),
            "tokens_approx": int(getattr(session, "token_usage", 0) or 0),
            "duration_seconds": round(time.monotonic() - started, 3),
            "notes": notes,
        }
