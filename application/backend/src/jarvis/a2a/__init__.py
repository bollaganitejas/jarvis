"""Standalone and mountable Google A2A JSON-RPC agent server (F037)."""

from __future__ import annotations

from jarvis.a2a.server import build_agent_card, create_a2a_app, create_a2a_router

__all__ = ["build_agent_card", "create_a2a_app", "create_a2a_router"]
