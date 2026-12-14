"""Controlled Windows 11 Desktop Intelligence Layer (Prompt 6)."""

from jarvis.desktop.windows import (
    DEFAULT_CONFIGURED_WEBSITES,
    PROTECTED_PROCESS_NAMES,
    DesktopApprovalRequiredError,
    DesktopEmergencyStopError,
    DesktopPermissionError,
    DesktopPolicy,
    WindowsDesktopService,
    register_desktop_plugin,
)

__all__ = [
    "DEFAULT_CONFIGURED_WEBSITES",
    "PROTECTED_PROCESS_NAMES",
    "DesktopApprovalRequiredError",
    "DesktopEmergencyStopError",
    "DesktopPermissionError",
    "DesktopPolicy",
    "WindowsDesktopService",
    "register_desktop_plugin",
]
