"""Plugin manifest definitions, schemas, validation, and policy-bound exceptions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any


class PluginPermissionError(PermissionError):
    """Raised when a plugin lacks required central CapabilityPolicy permissions."""


class PluginDisabledError(RuntimeError):
    """Raised when attempting to execute a disabled plugin."""


class PluginValidationError(ValueError):
    """Raised when plugin input or manifest validation fails."""


class PluginApprovalRequiredError(RuntimeError):
    """Raised when executing a sensitive or destructive plugin action without prior HITL approval."""

    def __init__(self, message: str, *, action: dict[str, Any]) -> None:
        super().__init__(message)
        self.action = action


_TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}


def validate_json_schema(arguments: dict[str, Any], schema: dict[str, Any], *, label: str = "input") -> None:
    """Validate an argument dictionary against a JSON-Schema object subset."""
    if not isinstance(arguments, dict):
        raise PluginValidationError(f"{label} must be a JSON object.")

    required = schema.get("required") or []
    for key in required:
        if key not in arguments or arguments[key] is None:
            raise PluginValidationError(f"Missing required {label} field: '{key}'.")

    properties = schema.get("properties") or {}
    if schema.get("additionalProperties") is False:
        unknown = [k for k in arguments if k not in properties]
        if unknown:
            raise PluginValidationError(f"Unexpected {label} field(s): {', '.join(unknown)}.")

    for key, val in arguments.items():
        if key not in properties or val is None:
            continue
        prop = properties[key]
        expected_type = prop.get("type")
        if expected_type and expected_type in _TYPE_MAP:
            py_type = _TYPE_MAP[expected_type]
            # bool is a subclass of int in Python; reject booleans for numeric/int fields!
            if expected_type in {"integer", "number"} and isinstance(val, bool):
                raise PluginValidationError(f"Field '{key}' expected '{expected_type}', got 'boolean'.")
            if not isinstance(val, py_type):
                raise PluginValidationError(
                    f"Field '{key}' expected '{expected_type}', got '{type(val).__name__}'."
                )
        allowed_enum = prop.get("enum")
        if allowed_enum is not None and val not in allowed_enum:
            raise PluginValidationError(f"Field '{key}' must be one of {allowed_enum}, got '{val}'.")


@dataclass(slots=True)
class PluginManifest:
    """Formal plugin metadata, permission model, and typed I/O schemas."""

    id: str
    name: str
    description: str
    version: str = "1.0.0"
    category: str = "productivity"
    offline_capable: bool = True
    requires_internet: bool = False
    permissions: list[str] = field(default_factory=list)
    required_capabilities: list[str] = field(default_factory=list)
    destructive: bool = False
    requires_approval: bool = False
    input_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    output_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    config_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    default_config: dict[str, Any] = field(default_factory=dict)
    source: str = "builtin"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, source: str = "custom") -> PluginManifest:
        pid = str(data.get("id") or "").strip().lower()
        name = str(data.get("name") or "").strip()
        desc = str(data.get("description") or "").strip()
        if not pid or not name or not desc:
            raise PluginValidationError(
                "Custom plugin manifest must include non-empty 'id', 'name', and 'description'."
            )
        if not pid.replace("_", "").replace("-", "").isalnum():
            raise PluginValidationError("Plugin 'id' may only contain letters, digits, '_' and '-'.")

        caps = [str(c).strip() for c in (data.get("required_capabilities") or []) if str(c).strip()]
        offline_cap = bool(data.get("offline_capable", True))
        req_net = bool(data.get("requires_internet", not offline_cap))
        return cls(
            id=pid,
            name=name,
            description=desc,
            version=str(data.get("version") or "1.0.0"),
            category=str(data.get("category") or "custom"),
            offline_capable=offline_cap and not req_net,
            requires_internet=req_net,
            permissions=[str(p).strip() for p in (data.get("permissions") or []) if str(p).strip()],
            required_capabilities=caps,
            destructive=bool(data.get("destructive", False)),
            requires_approval=bool(data.get("requires_approval", False)),
            input_schema=dict(data.get("input_schema") or {"type": "object", "properties": {}}),
            output_schema=dict(data.get("output_schema") or {"type": "object", "properties": {}}),
            config_schema=dict(data.get("config_schema") or {"type": "object", "properties": {}}),
            default_config=dict(data.get("default_config") or {}),
            source=source,
        )


@dataclass(slots=True)
class PluginDefinition:
    """Registered plugin definition pairing manifest with its execution handler."""

    manifest: PluginManifest
    handler: Callable[[dict[str, Any], dict[str, Any], Any], dict[str, Any]] | None = None
    requires_approval_fn: Callable[[dict[str, Any]], bool] | None = None
    required_capabilities_fn: Callable[[dict[str, Any]], list[str]] | None = None

    def validate_args(self, arguments: dict[str, Any]) -> None:
        validate_json_schema(arguments, self.manifest.input_schema, label="input")

    def validate_config(self, config: dict[str, Any]) -> None:
        if self.manifest.config_schema.get("properties"):
            validate_json_schema(config, self.manifest.config_schema, label="config")
