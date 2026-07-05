"""Game handler registry — Phase 1 ships Cyber Gorillas only."""

from __future__ import annotations

from typing import Any, Callable, Protocol

SUPPORTED_GAME_IDS = frozenset({"cyber_gorillas"})

COMING_SOON_GAME_IDS = frozenset({
    "grid_hack",
    "ghost_run",
    "cyber_tron",
    "cyber_matrix",
})

ALL_GAME_IDS = SUPPORTED_GAME_IDS | COMING_SOON_GAME_IDS


class UnsupportedGameError(Exception):
    """Raised when TARGET_GAME_ID is not implemented in this template version."""

    def __init__(self, game_id: str) -> None:
        if game_id in COMING_SOON_GAME_IDS:
            super().__init__(
                f"{game_id} is under development in this template (Coming Soon).\n"
                "  Phase 1 supports cyber_gorillas only — set TARGET_GAME_ID=cyber_gorillas\n"
                "  or use bot_client.py as a raw protocol demo for other arenas."
            )
        else:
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


def create_handler(game_id: str, mode: str, log: Callable[[str], None]) -> GameHandler:
    if game_id not in SUPPORTED_GAME_IDS:
        raise UnsupportedGameError(game_id)

    if game_id == "cyber_gorillas":
        from games.gorillas import GorillaHandler
        return GorillaHandler(mode, log)

    raise UnsupportedGameError(game_id)


def validate_target_game(game_id: str) -> None:
    if game_id not in SUPPORTED_GAME_IDS:
        raise UnsupportedGameError(game_id)
