from click.testing import CliRunner
from importlib.metadata import version as distribution_version

import orix
from orix.core.cli import cli
from orix.core.selftest import OrixSelfTest
from orix.core.verification import VerificationEngine
from orix.core.workflows import WorkflowEngine
from orix.version import __version__


def test_package_version_is_shared_by_public_api_and_cli():
    assert orix.__version__ == __version__
    assert distribution_version("orix") == __version__
    result = CliRunner().invoke(cli, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_workflow_and_verification_engines_are_public_package_exports():
    assert orix.WorkflowEngine is WorkflowEngine
    assert orix.VerificationEngine is VerificationEngine


def test_release_self_test_includes_workflows_and_independent_verification(tmp_path):
    self_test = OrixSelfTest(str(tmp_path))
    workflow = self_test._check_workflow_engine()
    verification = self_test._check_verification_engine()
    assert workflow["status"] is True, workflow["details"]
    assert verification["status"] is True, verification["details"]


def test_cli_exposes_phase_three_and_four_commands():
    runner = CliRunner()
    for command in (["verify", "--help"], ["workflow", "--help"], ["task", "--help"], ["agents", "--help"]):
        result = runner.invoke(cli, command)
        assert result.exit_code == 0, (command, result.output)
