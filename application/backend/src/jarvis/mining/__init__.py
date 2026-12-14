"""Pearl decentralized compute mining sidecar, metrics parser & HF artifact inspector (F052)."""

from jarvis.mining.sidecar import (
    MinerRegistry,
    MiningSidecarManager,
    ensure_builtin_miners,
    inspect_pearl_artifact,
    parse_prometheus_mining_metrics,
)

__all__ = [
    "MinerRegistry",
    "MiningSidecarManager",
    "ensure_builtin_miners",
    "inspect_pearl_artifact",
    "parse_prometheus_mining_metrics",
]
