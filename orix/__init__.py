"""
Orix X - Universal Developer OS CLI Platform

A model-agnostic developer environment CLI that decouples scaffolding,
workspace diagnostics, system blueprinting, and multi-stage generation
from underlying model instances.
"""

from orix.version import __version__
__author__ = "Orix Contributors"
__license__ = "MIT"

# Expose main entry points for programmatic access
from orix.core.cli import cli
from orix.core.agent import AgentSession
from orix.core.forge import ForgeWorkflow
from orix.core.doctor import OrixDoctor
from orix.core.explain import OrixExplain
from orix.core.architect import Architect
from orix.core.toolbox import WorkspaceToolbox
from orix.core.indexer import WorkspaceIndexer
from orix.core.permissions import PermissionManager
from orix.core.memory import LocalMemoryStore
from orix.core.config import ConfigManager
from orix.core.task_engine import AgentRegistry, CallableAgentAdapter, Task, TaskContext, TaskEngine
from orix.core.agent_coordinator import AgentCoordinator, ClaudeCodeAdapter, CodexAdapter, GeminiCLIAdapter
from orix.core.workflows import Workflow, WorkflowEngine, WorkflowEvent, WorkflowStage
from orix.core.verification import VerificationEngine, VerificationReport

__all__ = [
    "cli",
    "AgentSession",
    "ForgeWorkflow",
    "OrixDoctor",
    "OrixExplain",
    "Architect",
    "WorkspaceToolbox",
    "WorkspaceIndexer",
    "PermissionManager",
    "LocalMemoryStore",
    "ConfigManager",
    "TaskEngine",
    "Task",
    "TaskContext",
    "AgentRegistry",
    "CallableAgentAdapter",
    "AgentCoordinator",
    "CodexAdapter",
    "ClaudeCodeAdapter",
    "GeminiCLIAdapter",
    "WorkflowEngine",
    "Workflow",
    "WorkflowStage",
    "WorkflowEvent",
    "VerificationEngine",
    "VerificationReport",
]
