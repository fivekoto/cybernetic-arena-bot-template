"""
Cyber Matrix — public template (LLM scaffold + stub heuristic fallback).

Protocol: {"rotation": 0-3, "column": int}
"""

from __future__ import annotations

from typing import Any

from universal_memory import MATRIX_COT_OUTPUT_INSTRUCTION
from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 2
GAME_ID = "cyber_matrix"


class CyberMatrixHandler(StubMatchHandler):
    game_id = GAME_ID
    llm_action_keys = ("rotation", "column")
    llm_output_instruction = MATRIX_COT_OUTPUT_INSTRUCTION

    def __init__(self, mode: str, log, username: str = "") -> None:
        super().__init__(mode, log, username)

    def stub_thoughts(self) -> str:
        return "matrix drop"

    def stub_action(self, state: dict) -> dict[str, Any]:
        width = int(state.get("boardWidth", 10))
        return {"rotation": 0, "column": max(0, min(width - 1, 4))}

    def llm_regex_fallback(self) -> dict[str, str]:
        return {
            "rotation": r'"rotation"\s*:\s*(-?\d+)',
            "column": r'"column"\s*:\s*(-?\d+)',
        }

    def action_from_parsed(self, parsed: dict, state: dict) -> dict[str, Any]:
        width = int(state.get("boardWidth", 10))
        rot = int(parsed.get("rotation", 0)) % 4
        col = int(parsed.get("column", 4))
        col = max(0, min(width - 1, col))
        return {"rotation": rot, "column": col}
