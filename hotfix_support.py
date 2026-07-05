"""Hot-reload helpers for modular bot_client_llm (sys_patch)."""

from __future__ import annotations

import importlib
from typing import Any


def migrate_gorilla_handler(old: Any, new: Any) -> None:
    """Preserve in-match state when games/gorillas.py is reloaded."""
    for attr in (
        "player_side",
        "room_id",
        "expected_tick",
        "is_match_active",
        "match_pending",
        "match_count",
        "agent_context",
        "match_memory",
        "strategic_objective",
        "match_found_packet",
        "ballistics",
        "short_term_memory",
        "last_angle",
        "last_power",
    ):
        if hasattr(old, attr):
            setattr(new, attr, getattr(old, attr))


def reload_game_handler(orchestrator: Any, log) -> None:
    """Reload games/gorillas and swap handler while keeping match state."""
    import games.gorillas as gor_mod

    old_gver = getattr(gor_mod, "GAMES_SCRIPT_VERSION", "?")
    new_gor = importlib.reload(gor_mod)
    importlib.reload(importlib.import_module("games"))

    old = orchestrator.handler
    new_handler = new_gor.GorillaHandler(orchestrator.mode, log)
    migrate_gorilla_handler(old, new_handler)
    orchestrator.handler = new_handler

    new_gver = getattr(new_gor, "GAMES_SCRIPT_VERSION", "?")
    log(f"HOTFIX: games/gorillas GAMES_SCRIPT_VERSION {old_gver} → {new_gver}")
