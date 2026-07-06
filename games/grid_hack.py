"""
Grid Hack — public template (LLM scaffold + stub heuristic fallback).

Protocol: {"actionType": "connect"|"firewall"|"overload"|"pass", "targetX": int, "targetY": int}
"""

from __future__ import annotations

from typing import Any

from universal_memory import COT_OUTPUT_INSTRUCTION
from games._scaffold import StubMatchHandler

GAMES_SCRIPT_VERSION = 2
GAME_ID = "grid_hack"


class GridHackHandler(StubMatchHandler):
    game_id = GAME_ID
    llm_action_keys = ("actionType", "targetX", "targetY")
    llm_output_instruction = COT_OUTPUT_INSTRUCTION

    def stub_thoughts(self) -> str:
        return "grid connect"

    def stub_action(self, state: dict) -> dict[str, Any]:
        vm = state.get("valid_moves") or {}
        opts = vm.get("connect_options") or []
        if opts:
            x, y = opts[0]
            return {"actionType": "connect", "targetX": int(x), "targetY": int(y)}
        return {"actionType": "pass", "targetX": 0, "targetY": 0}

    def llm_regex_fallback(self) -> dict[str, str]:
        return {
            "actionType": r'"actionType"\s*:\s*"(\w+)"',
            "targetX": r'"targetX"\s*:\s*(-?\d+)',
            "targetY": r'"targetY"\s*:\s*(-?\d+)',
        }

    def action_from_parsed(self, parsed: dict, state: dict) -> dict[str, Any]:
        action = {
            "actionType": str(parsed.get("actionType", "pass")),
            "targetX": int(parsed.get("targetX", 0)),
            "targetY": int(parsed.get("targetY", 0)),
        }
        vm = state.get("valid_moves") or {}
        at = action["actionType"]
        if at == "connect":
            opts = {tuple(o) for o in (vm.get("connect_options") or [])}
            if (action["targetX"], action["targetY"]) not in opts and opts:
                x, y = next(iter(opts))
                action["targetX"], action["targetY"] = int(x), int(y)
        return action
