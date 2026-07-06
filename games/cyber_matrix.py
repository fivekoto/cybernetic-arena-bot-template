"""
Cyber Matrix — public template stub.

Implement Tetris duel placement logic.
Protocol: action = {"rotation": 0-3, "column": int}
"""

from __future__ import annotations

from typing import Any

from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 1
GAME_ID = "cyber_matrix"


class CyberMatrixHandler(StubMatchHandler):
    """Stub handler — center drop until you implement piece AI."""

    game_id = GAME_ID

    def __init__(self, mode: str, log, username: str = "") -> None:
        super().__init__(mode, log, username)

    def stub_thoughts(self) -> str:
        return "STUB: cyber_matrix — implement rotation/column"

    def stub_action(self, _state: dict) -> dict[str, Any]:
        return {"rotation": 0, "column": 4}
