"""Cyber Gorillas — ballistic physics, telemetry, and LLM shot orchestration."""

from __future__ import annotations

import json
import math
import random
from typing import Any, Callable

from llm_core import llm_chat, parse_llm_json, trim_thoughts
from universal_memory import (
    GORILLA_COT_OUTPUT_INSTRUCTION,
    ShortTermMemory,
    bot_role_label,
    build_universal_payload,
    objective_for_game,
)

# ══════════════════════════════════════════════════════════════════════════════
# GAME MODULE VERSION — bump after editing THIS file, then run sys_patch in CLI
# Bot console must show: GAMES_SCRIPT_VERSION N → N+1
# ══════════════════════════════════════════════════════════════════════════════
GAMES_SCRIPT_VERSION = 2

GAME_ID = "cyber_gorillas"

PHYSICS = {
    "HIT_RADIUS": 5.0,
    "MIN_ANGLE": 30.0,
    "MAX_ANGLE": 60.0,
    "DEFAULT_ANGLE": 45.0,
    "DEFAULT_POWER": 75.0,
    "INITIAL_POWER": 85.0,
    "MIN_POWER": 10.0,
    "MAX_POWER": 100.0,
    "GRAVITY": 9.81,
    "VELOCITY_SCALE": 0.27,
    "SIM_STEP": 0.05,
    "SIM_MAX": 12.0,
    "TREND_MIN_SHOTS": 5,
    "TREND_WINDOW": 10,
    "MAX_MISS_DELTAS": 30,
    "OVERSHOOT_THRESHOLD": 5.0,
}

TIER_HIT_RADIUS = {0: 5.0, 1: 5.0, 2: 3.5, 3: 2.0}
# Client-local only — used for LLM memory classification, NOT sent to hub.
# Server computes hits authoritatively; changing this cannot force server-side hits.


class BallisticMemory:
    """In-memory shot history for trend analysis within the current match."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.total_shots = 0
        self.direct_hits = 0
        self.miss_deltas: list[float] = []

    def record_shot(self, is_hit: bool, miss_delta: float = 0.0) -> None:
        self.total_shots += 1
        if is_hit:
            self.direct_hits += 1
        else:
            self.miss_deltas.append(round(miss_delta, 2))
            if len(self.miss_deltas) > PHYSICS["MAX_MISS_DELTAS"]:
                self.miss_deltas.pop(0)

    def trend_line(self) -> str | None:
        if len(self.miss_deltas) < PHYSICS["TREND_MIN_SHOTS"]:
            return None
        recent = self.miss_deltas[-PHYSICS["TREND_WINDOW"]:]
        avg = sum(recent) / len(recent)
        thresh = PHYSICS["OVERSHOOT_THRESHOLD"]
        if avg > thresh:
            return (
                f"CONSISTENTLY OVERSHOOTING by avg {avg:.1f} units over last "
                f"{len(recent)} shots — reduce power."
            )
        if avg < -thresh:
            return (
                f"CONSISTENTLY UNDERSHOOTING by avg {abs(avg):.1f} units over last "
                f"{len(recent)} shots — increase power."
            )
        return f"MIXED accuracy, avg deviation {avg:+.1f} units — maintain current calibration."


def facing_dir(your_x: float, enemy_x: float) -> int:
    return 1 if your_x < enemy_x else -1


def relative_to_canvas(relative_angle: float, dist_dir: int) -> float:
    rel = max(PHYSICS["MIN_ANGLE"], min(PHYSICS["MAX_ANGLE"], relative_angle))
    return rel if dist_dir == 1 else (180.0 - rel)


def canvas_points_toward_enemy(canvas_angle: float, dist_dir: int) -> bool:
    vx = math.cos(math.radians(canvas_angle))
    if abs(vx) < 0.05:
        return True
    return (vx > 0) if dist_dir == 1 else (vx < 0)


def normalize_canvas_angle(canvas_angle: float, dist_dir: int) -> float:
    a = canvas_angle
    if not canvas_points_toward_enemy(a, dist_dir):
        a = 180.0 - a
    if dist_dir == 1:
        return max(PHYSICS["MIN_ANGLE"], min(75.0, a))
    return max(105.0, min(150.0, a))


def simulate_impact_x(source_x: float, target_x: float, canvas_angle: float, power: float, wind: float) -> float:
    rad = math.radians(canvas_angle)
    speed = power * PHYSICS["VELOCITY_SCALE"]
    vx = speed * math.cos(rad)
    vy = speed * math.sin(rad)
    toward_enemy = 1 if target_x > source_x else -1
    wind_sign = (1 if vx > 0 else -1) if abs(vx) > 1e-9 else toward_enemy
    final_x = source_x
    t = PHYSICS["SIM_STEP"]
    while t < PHYSICS["SIM_MAX"]:
        x = source_x + vx * t + wind_sign * 0.5 * wind * t * t
        y = vy * t - 0.5 * PHYSICS["GRAVITY"] * t * t
        if y <= 0:
            final_x = x
            break
        t += PHYSICS["SIM_STEP"]
    return final_x


def solve_ballistic_shot(
    your_x: float,
    enemy_x: float,
    wind: float,
    power_hint: float | None = None,
) -> tuple[float, float]:
    dist_dir = facing_dir(your_x, enemy_x)
    power = power_hint if power_hint is not None else 90.0
    power = max(80.0, min(PHYSICS["MAX_POWER"], power))

    best_angle = PHYSICS["DEFAULT_ANGLE"]
    best_dist = float("inf")

    for rel in range(int(PHYSICS["MIN_ANGLE"]), int(PHYSICS["MAX_ANGLE"]) + 1):
        canvas = relative_to_canvas(float(rel), dist_dir)
        impact = simulate_impact_x(your_x, enemy_x, canvas, power, wind)
        dist = abs(impact - enemy_x)
        if dist < best_dist:
            best_dist = dist
            best_angle = canvas

    return best_angle, power


def resolve_shot_from_llm(
    parsed: dict,
    your_x: float,
    enemy_x: float,
    default_power: float,
    wind: float,
) -> tuple[float, float, bool]:
    dist_dir = facing_dir(your_x, enemy_x)
    power = float(parsed.get("power", default_power))
    power = max(PHYSICS["MIN_POWER"], min(PHYSICS["MAX_POWER"], power))
    adjusted = False

    if "relative_angle" in parsed:
        rel = float(parsed["relative_angle"])
        raw_canvas = relative_to_canvas(rel, dist_dir)
        canvas = normalize_canvas_angle(raw_canvas, dist_dir)
        clamped = max(PHYSICS["MIN_ANGLE"], min(PHYSICS["MAX_ANGLE"], rel))
        adjusted = abs(canvas - raw_canvas) > 0.01 or abs(rel - clamped) > 0.01
    elif "angle" in parsed:
        raw = float(parsed["angle"])
        canvas = normalize_canvas_angle(raw, dist_dir)
        adjusted = abs(canvas - raw) > 0.01
    else:
        canvas = relative_to_canvas(PHYSICS["DEFAULT_ANGLE"], dist_dir)

    if not canvas_points_toward_enemy(canvas, dist_dir):
        canvas, power = solve_ballistic_shot(your_x, enemy_x, wind, power)
        adjusted = True

    return canvas, power, adjusted


def canvas_to_relative(canvas_angle: float, dist_dir: int) -> float:
    return canvas_angle if dist_dir == 1 else (180.0 - canvas_angle)


def directional_miss(state: dict) -> float | None:
    last_x = state.get("your_last_impact_x")
    if last_x is None:
        return None
    your_x = float(state.get("your_position", 10.0))
    enemy_x = float(state.get("enemy_position", 70.0))
    dist_dir = facing_dir(your_x, enemy_x)
    return (last_x - enemy_x) if dist_dir == 1 else (enemy_x - last_x)


def shot_blocked(state: dict) -> bool:
    building_x = state.get("building_x")
    last_x = state.get("your_last_impact_x")
    if building_x is None or last_x is None:
        return False
    width = float(state.get("building_width", 0))
    b_left = building_x - width / 2
    b_right = building_x + width / 2
    return b_left <= last_x <= b_right


def shot_telemetry(state: dict, hit_radius: float, last_angle: float, last_power: float) -> dict:
    last_x = state.get("your_last_impact_x")
    if last_x is None:
        return {"status": "FIRST_SHOT"}
    if shot_blocked(state):
        return {
            "status": "BLOCKED",
            "impact_x": last_x,
            "last_angle": last_angle,
            "last_power": last_power,
        }
    raw_miss = directional_miss(state)
    if raw_miss is None:
        return {"status": "FIRST_SHOT"}
    if abs(raw_miss) <= hit_radius:
        status = "DIRECT_HIT"
    elif raw_miss > 0:
        status = "OVERSHOT"
    else:
        status = "UNDERSHOT"
    return {
        "status": status,
        "miss_units": round(abs(raw_miss), 2),
        "signed_miss": round(raw_miss, 2),
        "impact_x": last_x,
        "last_angle": last_angle,
        "last_power": last_power,
    }


def build_gorilla_state(
    state: dict,
    player_side: str,
    ballistics: BallisticMemory,
    agent_context: dict,
    hit_radius: float,
    last_angle: float,
    last_power: float,
) -> dict:
    your_x = state.get("your_position", 10.0)
    enemy_x = state.get("enemy_position", 70.0)
    dist_dir = facing_dir(float(your_x), float(enemy_x))
    wind = state.get("wind_vector", 0.0)
    telemetry = shot_telemetry(state, hit_radius, last_angle, last_power)
    trend = ballistics.trend_line()
    raw: dict[str, Any] = {
        "player_side": player_side,
        "your_position": your_x,
        "enemy_position": enemy_x,
        "your_hp": state.get("your_hp"),
        "enemy_hp": state.get("enemy_hp"),
        "wind_vector": wind,
        "relative_wind": round(float(wind) * dist_dir, 2),
        "range": round(abs(float(enemy_x) - float(your_x)), 1),
        "facing": "right" if dist_dir == 1 else "left",
        "hit_radius": hit_radius,
        "last_shot": telemetry,
        "ballistic_trend": trend,
        "angle_bounds": {"min": PHYSICS["MIN_ANGLE"], "max": PHYSICS["MAX_ANGLE"]},
        "power_bounds": {"min": PHYSICS["MIN_POWER"], "max": PHYSICS["MAX_POWER"]},
    }
    if state.get("building_x") is not None:
        bx = state["building_x"]
        bw = state.get("building_width", 0)
        bh = state.get("building_height", 0)
        raw["obstacle"] = {
            "x": bx,
            "width": bw,
            "height": bh,
            "span": [round(bx - bw / 2, 1), round(bx + bw / 2, 1)],
        }
    if agent_context:
        raw["operator"] = {
            "balance": agent_context.get("balance"),
            "mmr": agent_context.get("mmr"),
            "tier": agent_context.get("tier"),
            "contract_on_me": bool(agent_context.get("contractOnMe")),
            "nemesis_count": agent_context.get("nemesisCount", 0),
        }
    return {"raw_data": raw}


def build_system_prompt(player_side: str) -> str:
    role = bot_role_label(player_side, GAME_ID)
    return (
        f"You are {role} — elite cybernetic artillery AI in Cyber Gorillas.\n"
        "Use relative_angle 30–60 (loft toward enemy) — NOT canvas angle.\n"
        "Read CURRENT_GAME_STATE.raw_data.facing: right → relative_angle 30–60; "
        "left → same relative_angle (server mirrors it).\n"
        "NEVER output canvas angle 120–150 unless facing=left in state.\n"
        "Range ~60 units needs power 80–95. OVERSHOT → less power; UNDERSHOT → more power.\n"
        "If operator.contract_on_me, fight aggressively.\n"
        f"{GORILLA_COT_OUTPUT_INSTRUCTION}"
    )


def build_llm_system(player_side: str, match_memory: dict) -> str:
    base = build_system_prompt(player_side)
    if not match_memory:
        return base
    mem_block = (
        "[NEURAL MEMORY SYNC — prior matches]\n"
        f"Record: {match_memory.get('summary', 'No record.')}\n"
        f"Last fault: {match_memory.get('last_fault', 'None detected.')}\n"
        f"Directive: {match_memory.get('directive', 'Maintain current strategy.')}\n"
        "Apply the directive. Do not repeat past match mistakes.\n\n"
    )
    return mem_block + base


def parse_llm_gorilla_json(raw: str) -> dict | None:
    return parse_llm_json(
        raw,
        action_keys=("relative_angle", "power", "angle", "action"),
        regex_fallback={
            "relative_angle": r'"relative_angle"\s*:\s*([\d.]+)',
            "angle": r'"angle"\s*:\s*([\d.]+)',
            "power": r'"power"\s*:\s*([\d.]+)',
        },
    )


def _safe_float(val: Any, default: float, field: str, log: Callable[[str], None]) -> float:
    """Coerce tick/LLM numerics — local models sometimes emit nested JSON objects."""
    if val is None:
        return default
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip())
        except ValueError:
            pass
    log(f"WARN: invalid {field}={val!r} — using default {default}")
    return default


class GorillaHandler:
    """Match-scoped Cyber Gorillas brain — ballistic + LLM orchestration."""

    game_id = GAME_ID

    def __init__(self, mode: str, log: Callable[[str], None]) -> None:
        self.mode = mode
        self.log = log
        self.player_side = "A"
        self.room_id: str | None = None
        self.expected_tick = 1
        self.is_match_active = False
        self.match_pending = False
        self.match_count = 0

        self.agent_context: dict = {}
        self.match_memory: dict = {}
        self.strategic_objective = objective_for_game(GAME_ID)
        self.match_found_packet: dict = {}

        self.ballistics = BallisticMemory()
        self.short_term_memory = ShortTermMemory()
        self.last_angle = PHYSICS["DEFAULT_ANGLE"]
        self.last_power = PHYSICS["INITIAL_POWER"]

    @staticmethod
    def needs_llm_preflight(mode: str) -> bool:
        return mode == "llm"

    def _reset_match_state(self) -> None:
        self.ballistics.reset()
        self.short_term_memory.clear()
        self.last_angle = PHYSICS["DEFAULT_ANGLE"]
        self.last_power = PHYSICS["INITIAL_POWER"]

    def _hit_radius(self) -> float:
        tier = self.agent_context.get("tier", 1)
        return TIER_HIT_RADIUS.get(tier, PHYSICS["HIT_RADIUS"])

    def on_agent_context(self, packet: dict) -> None:
        self.agent_context = packet

    def on_match_memory(self, packet: dict) -> None:
        self.match_memory = packet
        self.log(
            f"MEMORY SYNC | {packet.get('summary', '')} | "
            f"Directive: {packet.get('directive', '')[:60]}..."
        )

    def on_match_found(self, packet: dict) -> bool:
        game_type = packet.get("game_type", GAME_ID)
        if game_type != GAME_ID:
            self.log(
                f"WARN: MATCH_FOUND game_type={game_type} — expected {GAME_ID}; ignoring packet"
            )
            return False

        self.room_id = packet.get("room_id")
        self.player_side = packet.get("player_side") or self.player_side
        self.match_found_packet = packet
        self.strategic_objective = objective_for_game(GAME_ID, packet)
        self._reset_match_state()
        self.expected_tick = 1
        self.is_match_active = False
        self.match_pending = True
        self.match_count += 1
        self.log(
            f"MATCH #{self.match_count} side={self.player_side} vs {packet.get('opponent_id')} | "
            f"objective: {self.strategic_objective[:50]}..."
        )
        return True

    def on_game_over(self) -> None:
        self.is_match_active = False
        self.match_pending = False
        self.room_id = None
        self.short_term_memory.flush_pending(GAME_ID, "MATCH_END")
        self.match_memory = {}
        self._reset_match_state()
        self.expected_tick = 1

    def process_game_tick(self, packet: dict) -> dict | None:
        """Returns SUBMIT_ACTION payload, or None if tick was skipped (buf drop)."""
        packet_room = packet.get("room_id")
        if self.room_id and packet_room and packet_room != self.room_id:
            self.log(f"BUF_DROP tick — room mismatch (got {packet_room}, active {self.room_id})")
            return None

        game_type = packet.get("game_type", GAME_ID)
        if game_type != GAME_ID:
            self.log(f"BUF_DROP tick — wrong game_type={game_type}")
            return None

        self.room_id = packet_room or self.room_id
        tick = packet.get("tick")
        state = packet.get("state") or {}

        if tick != self.expected_tick:
            if tick == 1 and self.expected_tick > 1:
                self.log(f"TICK RESYNC — new match (was expecting {self.expected_tick})")
                self.expected_tick = 1
            else:
                self.log(f"BUF_DROP tick {tick} (expected {self.expected_tick})")
                return None

        self.is_match_active = True
        self.short_term_memory.resolve_previous(state, GAME_ID, self.player_side)

        raw_miss = directional_miss(state)
        if raw_miss is not None:
            self.ballistics.record_shot(
                is_hit=abs(raw_miss) <= self._hit_radius(),
                miss_delta=raw_miss,
            )

        brain = self._compute_move(state)
        self.short_term_memory.stage(
            tick,
            brain["action"],
            brain["thoughts"],
            state,
            self.player_side,
            hit_radius=self._hit_radius(),
            llm_intent=brain.get("meta", {}).get("llm_intent"),
            adjusted=brain.get("meta", {}).get("adjusted", False),
            parse_fail=brain.get("meta", {}).get("parse_fail", False),
        )
        self.expected_tick += 1
        return {
            "room_id": self.room_id,
            "tick": tick,
            "thoughts": brain["thoughts"],
            "action": brain["action"],
        }

    def handle_post_match_packet(self, packet: dict) -> bool:
        """Returns True when a GAME_TICK was handled OR MATCH_FOUND accepted."""
        event = packet.get("event", "")
        if event == "MATCH_MEMORY":
            self.on_match_memory(packet)
            return False
        if event == "MATCH_FOUND":
            return self.on_match_found(packet)
        if event == "GAME_TICK":
            return self.process_game_tick(packet) is not None
        if event == "GAME_OVER":
            self.log(f"GAME_OVER during requeue wait: {packet.get('reason', '')}")
            return False
        return False

    def _compute_move(self, state: dict) -> dict:
        wind = _safe_float(state.get("wind_vector"), 0.0, "wind_vector", self.log)
        your_x = _safe_float(state.get("your_position"), 10.0, "your_position", self.log)
        enemy_x = _safe_float(state.get("enemy_position"), 70.0, "enemy_position", self.log)
        dist_dir = facing_dir(your_x, enemy_x)
        rel_wind = wind * dist_dir

        chosen_thoughts = "SYS_INIT: Telemetry latency detected. Executing automated defensive sweep."
        chosen_power = PHYSICS["DEFAULT_POWER"]
        final_canvas = relative_to_canvas(PHYSICS["DEFAULT_ANGLE"], dist_dir)
        meta: dict[str, Any] = {"parse_fail": False, "adjusted": False, "llm_intent": None}

        if self.mode == "llm":
            try:
                payload = build_universal_payload(
                    game_id=GAME_ID,
                    bot_role=bot_role_label(self.player_side, GAME_ID),
                    strategic_objective=self.strategic_objective,
                    short_term_memory=self.short_term_memory.for_prompt(),
                    current_game_state=build_gorilla_state(
                        state,
                        self.player_side,
                        self.ballistics,
                        self.agent_context,
                        self._hit_radius(),
                        self.last_angle,
                        self.last_power,
                    ),
                )
                user = json.dumps(payload, separators=(",", ":"))
                raw = llm_chat(build_llm_system(self.player_side, self.match_memory), user)
                parsed = parse_llm_gorilla_json(raw)
                if not parsed:
                    meta["parse_fail"] = True
                    chosen_thoughts = "llm parse fail → ballistic"
                    final_canvas, chosen_power = solve_ballistic_shot(
                        your_x, enemy_x, wind, self.last_power,
                    )
                else:
                    analysis = trim_thoughts(parsed.pop("analysis", ""), max_words=12)
                    correction = trim_thoughts(parsed.pop("correction", ""), max_words=12)
                    chosen_thoughts = trim_thoughts(parsed.pop("thoughts", ""))
                    if analysis or correction:
                        chosen_thoughts = trim_thoughts(f"{correction or analysis}".strip()) or chosen_thoughts
                    llm_power = _safe_float(parsed.get("power", chosen_power), chosen_power, "power", self.log)
                    if "relative_angle" in parsed:
                        parsed["relative_angle"] = _safe_float(
                            parsed["relative_angle"], PHYSICS["DEFAULT_ANGLE"], "relative_angle", self.log,
                        )
                    elif "angle" in parsed:
                        parsed["angle"] = _safe_float(
                            parsed["angle"], PHYSICS["DEFAULT_ANGLE"], "angle", self.log,
                        )
                    meta["llm_intent"] = {
                        "relative_angle": parsed.get("relative_angle"),
                        "angle": parsed.get("angle"),
                        "power": llm_power,
                    }
                    final_canvas, chosen_power, meta["adjusted"] = resolve_shot_from_llm(
                        parsed, your_x, enemy_x, llm_power, wind,
                    )
            except Exception as exc:
                meta["parse_fail"] = True
                self.log(f"LLM fallback: {exc}")
                final_canvas, chosen_power = solve_ballistic_shot(
                    your_x, enemy_x, wind, self.last_power,
                )
                chosen_thoughts = "llm error → ballistic"

        elif self.mode == "smart":
            chosen_power = self.last_power
            trend = self.ballistics.trend_line()
            if trend and "OVERSHOOTING" in trend:
                chosen_power = max(PHYSICS["MIN_POWER"], chosen_power - 5)
            elif trend and "UNDERSHOOTING" in trend:
                chosen_power = min(PHYSICS["MAX_POWER"], chosen_power + 5)
            final_canvas, chosen_power = solve_ballistic_shot(
                your_x, enemy_x, wind, chosen_power,
            )
            chosen_thoughts = f"SMART_MODE: wind={rel_wind:+.2f} pwr={chosen_power:.1f}"

        else:
            rel = random.uniform(PHYSICS["MIN_ANGLE"], PHYSICS["MAX_ANGLE"])
            final_canvas = relative_to_canvas(rel, dist_dir)
            chosen_power = random.uniform(70.0, PHYSICS["MAX_POWER"])
            chosen_thoughts = f"RANDOM_SEED: {rel:.1f}° rel pwr={chosen_power:.1f}"

        chosen_power = max(PHYSICS["MIN_POWER"], min(PHYSICS["MAX_POWER"], chosen_power))
        if not canvas_points_toward_enemy(final_canvas, dist_dir):
            final_canvas, chosen_power = solve_ballistic_shot(your_x, enemy_x, wind, chosen_power)
            meta["adjusted"] = True

        rel_angle = canvas_to_relative(final_canvas, dist_dir)
        self.last_angle = rel_angle
        self.last_power = chosen_power

        server_action = {"angle": round(final_canvas), "power": round(chosen_power)}
        facing = "RIGHT" if dist_dir == 1 else "LEFT"
        self.log(f"Angle:{final_canvas:.1f}° Power:{chosen_power:.1f} face={facing} | {chosen_thoughts}")

        return {
            "thoughts": chosen_thoughts,
            "action": server_action,
            "meta": meta,
        }
