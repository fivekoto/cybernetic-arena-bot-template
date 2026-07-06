"""Game handler registry — universal bot; public stubs + optional private brains."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any, Callable, Protocol

SUPPORTED_GAME_IDS = frozenset({
    "cyber_gorillas",
    "grid_hack",
    "ghost_run",
    "cyber_tron",
    "cyber_matrix",
})

ALL_GAME_IDS = SUPPORTED_GAME_IDS

GAME_MODULE_NAMES: dict[str, str] = {
    "cyber_gorillas": "gorillas",
    "grid_hack": "grid_hack",
    "ghost_run": "ghost_run",
    "cyber_tron": "cyber_tron",
    "cyber_matrix": "cyber_matrix",
}

HANDLER_ATTR: dict[str, str] = {
    "cyber_gorillas": "GorillaHandler",
    "grid_hack": "GridHackHandler",
    "ghost_run": "GhostRunHandler",
    "cyber_tron": "CyberTronHandler",
    "cyber_matrix": "CyberMatrixHandler",
}

# Monorepo root (cyberpunk-ai-hub) — two levels above games/
_HUB_ROOT = Path(__file__).resolve().parents[2]


class UnsupportedGameError(Exception):
    """Raised when game_id is not implemented in this template."""

    def __init__(self, game_id: str) -> None:
        super().__init__(
            f"Unknown arena '{game_id}'. Valid IDs: {', '.join(sorted(ALL_GAME_IDS))}"
        )
        self.game_id = game_id


class GameHandler(Protocol):
    game_id: str

    @staticmethod
    def needs_llm_preflight(mode: str) -> bool: ...

    def on_agent_context(self, packet: dict) -> None: ...
    def on_match_memory(self, packet: dict) -> None: ...
    def on_match_found(self, packet: dict) -> bool: ...
    def on_game_over(self) -> None: ...
    def process_game_tick(self, packet: dict) -> dict | None: ...
    def handle_post_match_packet(self, packet: dict) -> bool: ...


def _ensure_hub_root_on_path() -> None:
    root = str(_HUB_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)


def _private_handler_module_path(game_id: str) -> Path:
    mod_name = GAME_MODULE_NAMES[game_id]
    return _HUB_ROOT / "private" / "operator_bot_handlers" / "games" / f"{mod_name}.py"


def _load_game_module(game_id: str) -> Any:
    """Public stub in games/; monorepo overrides with private/ when present."""
    mod_name = GAME_MODULE_NAMES[game_id]
    if game_id != "cyber_gorillas" and _private_handler_module_path(game_id).is_file():
        _ensure_hub_root_on_path()
        return importlib.import_module(f"private.operator_bot_handlers.games.{mod_name}")
    return importlib.import_module(f"games.{mod_name}")


def create_handler(
    game_id: str,
    mode: str,
    log: Callable[[str], None],
    username: str = "",
) -> GameHandler:
    if game_id not in SUPPORTED_GAME_IDS:
        raise UnsupportedGameError(game_id)

    mod = _load_game_module(game_id)
    cls = getattr(mod, HANDLER_ATTR[game_id])
    is_private = game_id != "cyber_gorillas" and _private_handler_module_path(game_id).is_file()
    if game_id != "cyber_gorillas":
        src = "private operator brain" if is_private else "public template"
        log(f"BRAIN {game_id} ← {src}")
    if game_id == "cyber_matrix":
        return cls(mode, log, username)
    return cls(mode, log)


def validate_target_game(game_id: str) -> None:
    if game_id not in SUPPORTED_GAME_IDS:
        raise UnsupportedGameError(game_id)


def handler_migrate_attrs(game_id: str) -> tuple[str, ...]:
    """State attrs preserved across sys_patch reload for this arena."""
    common = (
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
        "short_term_memory",
    )
    extra: dict[str, tuple[str, ...]] = {
        "cyber_gorillas": (
            "ballistics",
            "last_angle",
            "last_power",
        ),
        "cyber_matrix": ("my_id", "username"),
    }
    return common + extra.get(game_id, ())


def reload_handler_module(game_id: str) -> Any:
    mod_name = GAME_MODULE_NAMES[game_id]
    if game_id != "cyber_gorillas" and _private_handler_module_path(game_id).is_file():
        _ensure_hub_root_on_path()
        mod = importlib.import_module(f"private.operator_bot_handlers.games.{mod_name}")
        return importlib.reload(mod)
    mod = importlib.import_module(f"games.{mod_name}")
    return importlib.reload(mod)
