import pytest

import orix.core.eval as eval_module
from orix.core.eval import (
    OrixEvaluationSuite,
    _setup_syntax,
    _verify_syntax,
    _setup_endpoint,
    _verify_endpoint,
    _setup_test,
    _verify_test,
    _setup_architecture,
    _verify_architecture,
    _setup_refactor,
    _verify_refactor,
    EvaluationDependencyError,
)


def test_suite_defines_five_unique_tasks():
    tasks = OrixEvaluationSuite.tasks()
    assert len(tasks) == 5
    assert len({task.id for task in tasks}) == 5


def test_syntax_task_fails_before_repair_and_passes_after(tmp_path):
    _setup_syntax(tmp_path)
    passed, _ = _verify_syntax(tmp_path)
    assert passed is False
    (tmp_path / "buggy.py").write_text(
        "def calculate_total(items):\n    total = 0\n    for item in items:\n        total += item\n    return total\n",
        encoding="utf-8",
    )
    passed, _ = _verify_syntax(tmp_path)
    assert passed is True


def test_endpoint_task_requires_real_route_behavior(tmp_path):
    _setup_endpoint(tmp_path)
    passed, _ = _verify_endpoint(tmp_path)
    assert passed is False
    (tmp_path / "app.py").write_text(
        "class API:\n"
        "    def __init__(self):\n"
        "        self.routes = {}\n"
        "        self.add_route('/health', self.health)\n"
        "    def add_route(self, path, handler):\n"
        "        self.routes[path] = handler\n"
        "    def health(self):\n"
        "        return {'status': 'ok'}\n",
        encoding="utf-8",
    )
    passed, _ = _verify_endpoint(tmp_path)
    assert passed is True


def test_failing_test_benchmark_is_not_automatically_passed(tmp_path):
    _setup_test(tmp_path)
    passed, _ = _verify_test(tmp_path)
    assert passed is False


def test_architecture_task_requires_substantive_document(tmp_path):
    _setup_architecture(tmp_path)
    assert _verify_architecture(tmp_path)[0] is False
    (tmp_path / "ARCHITECTURE.md").write_text(
        "# Architecture\n\nThe application entry point is app.py. It imports the health handler from routes.py.\n\n"
        "When the service receives a health request, app.py calls the health function and returns its status response.\n",
        encoding="utf-8",
    )
    assert _verify_architecture(tmp_path)[0] is True


def test_refactor_task_does_not_pass_without_shared_helper(tmp_path):
    _setup_refactor(tmp_path)
    assert _verify_refactor(tmp_path)[0] is False
    (tmp_path / "math_utils.py").write_text(
        "def _sum_values(*values):\n    return sum(values)\n"
        "def add_pair(a, b):\n    return _sum_values(a, b)\n"
        "def add_triplet(a, b, c):\n    return _sum_values(a, b, c)\n",
        encoding="utf-8",
    )
    assert _verify_refactor(tmp_path)[0] is True


def test_evaluation_records_agent_errors_and_continues(tmp_path):
    class BrokenAgent:
        history = ["attempt"]
        token_usage = 12

        def __init__(self, **kwargs):
            pass

        def run(self):
            raise RuntimeError("provider unavailable")

    suite = OrixEvaluationSuite(agent_factory=BrokenAgent)
    results = suite.run_evaluations()
    assert len(results) == 5
    assert all(result["completed"] is False for result in results)
    assert all(result["status"] == "error" for result in results)
    assert all("provider unavailable" in result["notes"] for result in results)
    assert all(result["tokens_approx"] == 12 for result in results)



def test_endpoint_validator_rejects_runtime_incorrect_handler(tmp_path):
    _setup_endpoint(tmp_path)
    (tmp_path / "app.py").write_text(
        "class API:\n"
        "    def __init__(self):\n"
        "        self.routes = {}\n"
        "        self.add_route('/health', self.health)\n"
        "    def add_route(self, path, handler):\n"
        "        self.routes[path] = handler\n"
        "    def health(self):\n"
        "        return {'status': 'broken'}\n",
        encoding="utf-8",
    )
    assert _verify_endpoint(tmp_path)[0] is False


def test_refactor_validator_rejects_runtime_incorrect_shared_helper(tmp_path):
    _setup_refactor(tmp_path)
    (tmp_path / "math_utils.py").write_text(
        "def _shared_sum(*values):\n    return sum(values) + 1\n"
        "def add_pair(a, b):\n    return _shared_sum(a, b)\n"
        "def add_triplet(a, b, c):\n    return _shared_sum(a, b, c)\n",
        encoding="utf-8",
    )
    assert _verify_refactor(tmp_path)[0] is False


def test_pytest_dependency_is_reported_separately(tmp_path, monkeypatch):
    _setup_test(tmp_path)
    monkeypatch.setattr(eval_module.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(EvaluationDependencyError, match="pytest is required"):
        _verify_test(tmp_path)
