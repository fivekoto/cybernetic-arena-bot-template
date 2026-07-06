"""Hot-reload helpers for modular bot_client_llm (sys_patch)."""

from __future__ import annotations

import importlib
from typing import Any, Callable

from games import (
    GAME_MODULE_NAMES,
    HANDLER_ATTR,
    create_handler,
    handler_migrate_attrs,
    reload_handler_module,
)


def migrate_handler_state(old: Any, new: Any, game_id: str) -> None:
    """Preserve in-match state when a games/*.py module is reloaded."""
    for attr in handler_migrate_attrs(game_id):
        if hasattr(old, attr):
            setattr(new, attr, getattr(old, attr))


def reload_game_handler(orchestrator: Any, log: Callable[[str], None]) -> None:
    """Reload active arena module and swap handler while keeping match state."""
    game_id = orchestrator.game_id
    mod_name = GAME_MODULE_NAMES[game_id]
    old_mod = importlib.import_module(f"games.{mod_name}")
    old_gver = getattr(old_mod, "GAMES_SCRIPT_VERSION", "?")

    new_mod = reload_handler_module(game_id)
    importlib.reload(importlib.import_module("games"))

    old = orchestrator.handler
    new_handler = create_handler(
        game_id,
        orchestrator.mode,
        log,
        getattr(orchestrator, "username", ""),
    )
    migrate_handler_state(old, new_handler, game_id)
    orchestrator.handler = new_handler

    new_gver = getattr(new_mod, "GAMES_SCRIPT_VERSION", "?")
    log(f"HOTFIX: games/{mod_name}.py GAMES_SCRIPT_VERSION {old_gver} → {new_gver}")
