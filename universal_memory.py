"""
Universal LLM memory envelope for all cyberpunk-agents bots.

Hub sends STRATEGIC_OBJECTIVE on MATCH_FOUND; bots build SHORT_TERM_MEMORY
with per-tick results after observing the next GAME_TICK state.
"""

from __future__ import annotations

import os
from typing import Any, Callable

MEMORY_TICK_MAX = int(os.environ.get("TICK_HISTORY_MAX", "5"))

# Fallback if hub packet omits strategic_objective (keep in sync with src/config/games.ts)
FALLBACK_OBJECTIVES: dict[str, str] = {
    "grid_hack": (
        "Own more grid cells than the opponent when time runs out. "
        "Expand toward the enemy. Firewall only YOUR owned border cells when ahead (node_lead > 0)."
    ),
    "cyber_gorillas": (
        "Destroy the enemy gorilla before yours falls. Learn from each shot's miss distance and wind."
    ),
    "ghost_run": (
        "Capture nodes before round 30 — sprint aggressively when the target is within 4 tiles; "
        "accept alarm risk to beat the enemy to the node."
    ),
    "cyber_tron": (
        "Trap the enemy light-cycle — force them to crash into your trail. "
        "When the enemy is within 4 cells, prioritize cut-off maneuvers: move in front of their path to block escape."
    ),
    "cyber_matrix": (
        "Top out the opponent with line clears and garbage pressure while keeping your stack low."
    ),
}

COT_OUTPUT_INSTRUCTION = (
    "Think briefly from SHORT_TERM_MEMORY, then act.\n"
    "OUTPUT: one line JSON only. NO markdown fences. Put action fields FIRST.\n"
    '{"actionType":"connect|firewall|overload|pass","targetX":0,"targetY":0,'
    '"analysis":"4 words max","correction":"4 words max","thoughts":"5 words max"}'
)

GORILLA_COT_OUTPUT_INSTRUCTION = (
    "Think briefly from SHORT_TERM_MEMORY, then act.\n"
    "OUTPUT: one line JSON only. NO markdown fences. Put action fields FIRST.\n"
    '{"relative_angle":45.0,"power":80.0,'
    '"analysis":"4 words max","correction":"4 words max","thoughts":"5 words max"}'
)

TRON_COT_OUTPUT_INSTRUCTION = (
    "Think briefly from SHORT_TERM_MEMORY, then act.\n"
    "OUTPUT: one line JSON only. NO markdown fences. Put action fields FIRST.\n"
    '{"direction":"UP|DOWN|LEFT|RIGHT",'
    '"analysis":"4 words max","correction":"4 words max","thoughts":"5 words max"}'
)

GHOST_COT_OUTPUT_INSTRUCTION = (
    "Think briefly from SHORT_TERM_MEMORY, then act.\n"
    "OUTPUT: one line JSON only. NO markdown fences. Put action fields FIRST.\n"
    '{"direction":"UP|DOWN|LEFT|RIGHT","mode":"SPRINT|NORMAL|STEALTH",'
    '"analysis":"4 words max","correction":"4 words max","thoughts":"5 words max"}'
)

MATRIX_COT_OUTPUT_INSTRUCTION = (
    "Think briefly from SHORT_TERM_MEMORY, then act.\n"
    "OUTPUT: one line JSON only. NO markdown fences. Put action fields FIRST.\n"
    '{"rotation":0,"column":3,'
    '"analysis":"4 words max","correction":"4 words max","thoughts":"5 words max"}'
)


def format_action(action: dict) -> str:
    at = action.get("actionType", "pass")
    if at == "pass":
        return "pass"
    x, y = int(action.get("targetX", 0)), int(action.get("targetY", 0))
    return f"{at} [{x},{y}]"


def format_action_for_game(game_id: str, action: dict) -> str:
    if game_id == "cyber_gorillas":
        angle = action.get("angle")
        power = action.get("power")
        if angle is not None and power is not None:
            return f"shot a={float(angle):.0f} p={float(power):.0f}"
        rel = action.get("relative_angle")
        if rel is not None and power is not None:
            return f"shot rel={float(rel):.0f} p={float(power):.0f}"
        return "shot"
    if game_id == "cyber_tron":
        d = action.get("direction") or action.get("action")
        if d is not None:
            return str(d).upper()
        return "pass"
    if game_id == "ghost_run":
        d = action.get("direction")
        m = action.get("mode")
        if d is not None and m is not None:
            return f"{str(d).upper()}/{str(m).upper()}"
        if d is not None:
            return str(d).upper()
        return "pass"
    if game_id == "cyber_matrix":
        rot = action.get("rotation")
        col = action.get("column")
        if rot is not None and col is not None:
            return f"rot{int(rot)}/col{int(col)}"
        return "pass"
    return format_action(action)


def objective_for_game(game_id: str, packet: dict | None = None) -> str:
    if packet:
        obj = packet.get("strategic_objective") or packet.get("STRATEGIC_OBJECTIVE")
        if obj:
            return str(obj)
    return FALLBACK_OBJECTIVES.get(game_id, "Win the match under the game rules.")


def bot_role_label(my_side: str, game_id: str) -> str:
    if game_id == "grid_hack":
        return "Node_A" if my_side == "A" else "Node_B"
    return f"Player_{my_side}"


def build_universal_payload(
    game_id: str,
    bot_role: str,
    strategic_objective: str,
    short_term_memory: list[dict],
    current_game_state: dict,
) -> dict:
    return {
        "game_id": game_id,
        "bot_role": bot_role,
        "STRATEGIC_OBJECTIVE": strategic_objective,
        "SHORT_TERM_MEMORY": short_term_memory,
        "CURRENT_GAME_STATE": current_game_state,
    }


def _nodes_for_side(state: dict, my_side: str) -> tuple[int, int]:
    my = state.get("nodeCountA") if my_side == "A" else state.get("nodeCountB")
    enemy = state.get("nodeCountB") if my_side == "A" else state.get("nodeCountA")
    return int(my or 0), int(enemy or 0)


def classify_grid_hack_result(pending: dict, state_after: dict, my_side: str) -> str:
    if pending.get("parse_fail"):
        return "FAILED_PARSE"

    if pending.get("adjusted"):
        return "ADJUSTED"

    final = pending.get("final_action") or {}
    at = final.get("actionType", "pass")
    if at == "pass":
        return "NEUTRAL"

    my_before = int(pending.get("my_nodes", 0))
    enemy_before = int(pending.get("enemy_nodes", 0))
    my_after, enemy_after = _nodes_for_side(state_after, my_side)

    energy = int(pending.get("energy", 0))
    costs = state_after.get("costs") or {}
    need = int(costs.get(at, {"connect": 10, "firewall": 20, "overload": 70}.get(at, 0)))
    if energy < need:
        return "FAILED_NO_ENERGY"

    if at == "connect":
        if my_after > my_before:
            return "SUCCESS"
        if enemy_after < enemy_before:
            return "SUCCESS"
        return "STALLED"

    if at == "firewall":
        return "SUCCESS"

    if at == "overload":
        if enemy_after < enemy_before or my_after > my_before:
            return "SUCCESS"
        return "NEUTRAL"

    return "NEUTRAL"


def _gorilla_raw_miss(state_after: dict) -> float | None:
    last_x = state_after.get("your_last_impact_x")
    if last_x is None:
        return None
    your_x = float(state_after.get("your_position", 10.0))
    enemy_x = float(state_after.get("enemy_position", 70.0))
    dist_dir = 1 if your_x < enemy_x else -1
    return (last_x - enemy_x) if dist_dir == 1 else (enemy_x - last_x)


def _gorilla_blocked(state_after: dict) -> bool:
    building_x = state_after.get("building_x")
    last_x = state_after.get("your_last_impact_x")
    if building_x is None or last_x is None:
        return False
    width = float(state_after.get("building_width", 0))
    b_left = building_x - width / 2
    b_right = building_x + width / 2
    return b_left <= last_x <= b_right


def classify_cyber_gorillas_result(pending: dict, state_after: dict, _my_side: str) -> str:
    if pending.get("parse_fail"):
        return "FAILED_PARSE"
    if pending.get("adjusted"):
        return "ADJUSTED"

    if state_after.get("your_last_impact_x") is None:
        return "NEUTRAL"

    if _gorilla_blocked(state_after):
        return "BLOCKED"

    raw_miss = _gorilla_raw_miss(state_after)
    if raw_miss is None:
        return "NEUTRAL"

    hit_radius = float(pending.get("hit_radius", 5.0))
    if abs(raw_miss) <= hit_radius:
        return "DIRECT_HIT"
    if raw_miss > 0:
        return "OVERSHOT"
    return "UNDERSHOT"


def _tron_player(state: dict, my_side: str) -> dict:
    if state.get("playerA") and state.get("playerB"):
        return state.get("playerA") if my_side == "A" else state.get("playerB")
    return {}


def classify_cyber_tron_result(pending: dict, state_after: dict, my_side: str) -> str:
    if pending.get("parse_fail"):
        return "FAILED_PARSE"
    if pending.get("adjusted"):
        return "ADJUSTED"

    if not pending.get("was_alive", True):
        return "NEUTRAL"

    me = _tron_player(state_after, my_side)
    if not me:
        return "NEUTRAL"

    if me.get("crashed"):
        reason = me.get("crashReason") or ""
        return {
            "WALL": "CRASHED_WALL",
            "SELF_TRAIL": "CRASHED_SELF",
            "OPPONENT_TRAIL": "CRASHED_OPP",
            "HEAD_ON": "HEAD_ON",
        }.get(reason, "CRASHED")

    return "SAFE"


def _ghost_player(state: dict, my_side: str) -> dict:
    if state.get("playerA") and state.get("playerB"):
        return state.get("playerA") if my_side == "A" else state.get("playerB")
    return {}


def _ghost_enemy(state: dict, my_side: str) -> dict:
    if state.get("playerA") and state.get("playerB"):
        return state.get("playerB") if my_side == "A" else state.get("playerA")
    return {}


def classify_ghost_run_result(pending: dict, state_after: dict, my_side: str) -> str:
    if pending.get("parse_fail"):
        return "FAILED_PARSE"
    if pending.get("adjusted"):
        return "ADJUSTED"
    if pending.get("was_frozen"):
        return "NEUTRAL"

    me = _ghost_player(state_after, my_side)
    enemy = _ghost_enemy(state_after, my_side)
    if not me:
        return "NEUTRAL"

    my_before = int(pending.get("my_score", 0))
    enemy_before = int(pending.get("enemy_score", 0))
    my_after = int(me.get("score", 0))
    enemy_after = int(enemy.get("score", 0)) if enemy else enemy_before
    trip_before = int(pending.get("my_trip_count", 0))
    trip_after = int(me.get("tripCount", 0))

    if my_after > my_before:
        return "CAPTURED"
    if enemy_after > enemy_before:
        return "LOST_CAPTURE"
    if trip_after > trip_before:
        return "TRIPPED"

    pos_before = pending.get("my_pos") or {}
    if me.get("x") == pos_before.get("x") and me.get("y") == pos_before.get("y"):
        mode = str((pending.get("final_action") or {}).get("mode", "")).upper()
        if mode != "STEALTH":
            return "BLOCKED"
        return "STALLED"

    return "SAFE"


def _matrix_player(state: dict, my_side: str) -> dict:
    if state.get("playerA") and state.get("playerB"):
        return state.get("playerA") if my_side == "A" else state.get("playerB")
    return {}


def classify_cyber_matrix_result(pending: dict, state_after: dict, my_side: str) -> str:
    if pending.get("parse_fail"):
        return "FAILED_PARSE"
    if pending.get("adjusted"):
        return "ADJUSTED"

    me = _matrix_player(state_after, my_side)
    if not me:
        return "NEUTRAL"

    if me.get("toppedOut"):
        return "TOPPED_OUT"

    lines_before = int(pending.get("my_lines", 0))
    lines_after = int(me.get("linesCleared", 0))
    lines_delta = lines_after - lines_before

    garbage_recv_before = int(pending.get("my_garbage_received", 0))
    garbage_recv_after = int(me.get("garbageReceived", 0))

    if lines_delta >= 2:
        return "ATTACK_CLEAR"
    if lines_delta == 1:
        return "CLEAR_1"
    if garbage_recv_after > garbage_recv_before:
        return "GARBAGE_HIT"
    return "PLACED"


RESULT_CLASSIFIERS: dict[str, Callable[[dict, dict, str], str]] = {
    "grid_hack": classify_grid_hack_result,
    "cyber_gorillas": classify_cyber_gorillas_result,
    "cyber_tron": classify_cyber_tron_result,
    "ghost_run": classify_ghost_run_result,
    "cyber_matrix": classify_cyber_matrix_result,
}


class ShortTermMemory:
    """Rolling SHORT_TERM_MEMORY with result classification on the next tick."""

    def __init__(self, max_len: int = MEMORY_TICK_MAX):
        self.max_len = max_len
        self.items: list[dict] = []
        self._pending: dict | None = None

    def clear(self):
        self.items.clear()
        self._pending = None

    def resolve_previous(self, state_after: dict, game_id: str, my_side: str):
        if not self._pending:
            return
        classifier = RESULT_CLASSIFIERS.get(game_id, lambda _p, _s, _side: "NEUTRAL")
        result = classifier(self._pending, state_after, my_side)
        final = self._pending.get("final_action") or {}
        self.items.append({
            "tick": self._pending.get("tick"),
            "action": format_action_for_game(game_id, final),
            "result": result,
            "thought": self._pending.get("thought", ""),
        })
        while len(self.items) > self.max_len:
            self.items.pop(0)
        self._pending = None

    def flush_pending(self, game_id: str, result: str = "MATCH_END"):
        if not self._pending:
            return
        final = self._pending.get("final_action") or {}
        self.items.append({
            "tick": self._pending.get("tick"),
            "action": format_action_for_game(game_id, final),
            "result": result,
            "thought": self._pending.get("thought", ""),
        })
        while len(self.items) > self.max_len:
            self.items.pop(0)
        self._pending = None

    def stage(
        self,
        tick: int,
        final_action: dict,
        thought: str,
        state_before: dict,
        my_side: str,
        *,
        llm_intent: dict | None = None,
        adjusted: bool = False,
        parse_fail: bool = False,
        **extra,
    ):
        my_nodes, enemy_nodes = _nodes_for_side(state_before, my_side)
        self._pending = {
            "tick": tick,
            "final_action": final_action,
            "llm_intent": llm_intent or final_action,
            "thought": thought,
            "my_nodes": my_nodes,
            "enemy_nodes": enemy_nodes,
            "energy": state_before.get("energyAfterRegen", state_before.get("energy", 0)),
            "adjusted": adjusted,
            "parse_fail": parse_fail,
            **extra,
        }

    def for_prompt(self) -> list[dict]:
        return list(self.items)

    def firewall_streak(self) -> int:
        streak = 0
        for item in reversed(self.items):
            if str(item.get("action", "")).startswith("firewall"):
                streak += 1
            else:
                break
        return streak

    def failed_streak(self) -> int:
        streak = 0
        for item in reversed(self.items):
            r = item.get("result", "")
            if r in (
                "STALLED", "FAILED_NO_ENERGY", "FAILED_PARSE", "ADJUSTED",
                "CRASHED", "CRASHED_WALL", "CRASHED_SELF", "CRASHED_OPP", "HEAD_ON",
                "TRIPPED", "LOST_CAPTURE", "BLOCKED",
                "TOPPED_OUT",
            ):
                streak += 1
            else:
                break
        return streak
