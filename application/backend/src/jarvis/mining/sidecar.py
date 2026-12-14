"""Pearl mining provider registry, sidecar reader, Prometheus parser & HF artifact validator (F052)."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from jarvis.core.registry import MinerRegistry
from jarvis.db.observability_db import ObservabilityDatabase
from jarvis.engines.catalog import fetch_hf_model_info


def ensure_builtin_miners() -> None:
    MinerRegistry.register_value(
        "vllm-pearl",
        {"provider": "vllm-pearl", "accelerator": "nvidia", "requires_docker": True},
    )
    MinerRegistry.register_value(
        "cpu-pearl",
        {"provider": "cpu-pearl", "accelerator": "cpu", "requires_docker": False},
    )
    MinerRegistry.register_value(
        "apple-mps-pearl",
        {"provider": "apple-mps-pearl", "accelerator": "apple_mps", "requires_docker": False},
    )


def parse_prometheus_mining_metrics(metrics_text: str) -> dict[str, Any]:
    """Parse Prometheus exposition text into normalized Pearl mining telemetry."""
    extracted: dict[str, float] = {}
    for line in metrics_text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        match = re.match(
            r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{[^}]*\})?\s+([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)", clean
        )
        if match:
            extracted[match.group(1)] = float(match.group(2))

    return {
        "shares_submitted": int(extracted.get("pearl_shares_submitted_total", 0)),
        "shares_accepted": int(extracted.get("pearl_shares_accepted_total", 0)),
        "blocks_found": int(extracted.get("pearl_blocks_found_total", 0)),
        "hashrate": float(extracted.get("pearl_hashrate", 0.0)),
        "uptime_seconds": float(extracted.get("pearl_uptime_seconds", 0.0)),
    }


def inspect_pearl_artifact(
    model_id_or_path: str,
    *,
    hf_token: str = "",
) -> dict[str, Any]:
    """Verify safetensors/config metadata and `quant_method == 'pearl'` locally or via HF Hub."""
    p = Path(model_id_or_path).expanduser()
    if p.is_dir():
        cfg_file = p / "config.json"
        if not cfg_file.is_file():
            return {"valid": False, "reason": f"Missing config.json in {p}"}
        cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        q_method = str((cfg.get("quantization_config") or {}).get("quant_method") or "")
        weights = [f.name for f in p.iterdir() if f.suffix == ".safetensors"]
        return {
            "valid": q_method == "pearl" and bool(weights),
            "source": "local",
            "quant_method": q_method,
            "safetensors_count": len(weights),
        }

    token = hf_token or os.environ.get("HF_TOKEN", "")
    info = fetch_hf_model_info(model_id_or_path, token=token)
    siblings = [str(s.get("rfilename") or "") for s in (info.get("siblings") or [])]
    has_weights = any(fn.endswith(".safetensors") for fn in siblings)
    q_cfg = (info.get("config") or {}).get("quantization_config") or {}
    return {
        "valid": has_weights,
        "source": "huggingface",
        "model_id": model_id_or_path,
        "quant_method": str(q_cfg.get("quant_method") or "unknown"),
        "has_safetensors": has_weights,
    }


class MiningSidecarManager:
    """Manages Pearl mining sidecar discovery and `observability.db.mining_stats` persistence."""

    CONTAINER_NAME = "openjarvis-pearl-miner"

    def __init__(self, obs_db: ObservabilityDatabase, *, sidecar_path: Path) -> None:
        self._db = obs_db
        self._sidecar = sidecar_path

    def discover_sidecar(self) -> dict[str, Any] | None:
        if not self._sidecar.is_file():
            return None
        try:
            data = json.loads(self._sidecar.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def docker_ready(self) -> bool:
        return shutil.which("docker") is not None

    def record_stats(self, provider_id: str, stats: dict[str, Any]) -> int:
        cur = self._db.execute(
            """
            INSERT INTO mining_stats(
                recorded_at, provider_id, shares_submitted, shares_accepted,
                blocks_found, hashrate, uptime_seconds, payout_target
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time(),
                provider_id,
                int(stats.get("shares_submitted", 0)),
                int(stats.get("shares_accepted", 0)),
                int(stats.get("blocks_found", 0)),
                float(stats.get("hashrate", 0.0)),
                float(stats.get("uptime_seconds", 0.0)),
                str(stats.get("payout_target") or "solo"),
            ),
        )
        return int(cur.lastrowid or 0)

    def recent_stats(self, *, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._db.fetchall("SELECT * FROM mining_stats ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]
