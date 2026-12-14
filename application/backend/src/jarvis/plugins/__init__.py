"""Extensible local-first plugin manifest, manager, marketplace & built-in offline plugins."""

from jarvis.plugins.builtin_plugins import DEFAULT_ALLOWLISTED_APPS, ensure_builtin_offline_plugins
from jarvis.plugins.manager import PluginContext, PluginManager
from jarvis.plugins.manifest import (
    PluginApprovalRequiredError,
    PluginDefinition,
    PluginDisabledError,
    PluginManifest,
    PluginPermissionError,
    PluginValidationError,
    validate_json_schema,
)

__all__ = [
    "DEFAULT_ALLOWLISTED_APPS",
    "PluginApprovalRequiredError",
    "PluginContext",
    "PluginDefinition",
    "PluginDisabledError",
    "PluginManager",
    "PluginManifest",
    "PluginPermissionError",
    "PluginValidationError",
    "ensure_builtin_offline_plugins",
    "validate_json_schema",
]
