#!/usr/bin/env python3
"""
Cybernetic Arena — minimal bot uplink template.

Connects to the public hub over WebSocket, authenticates, enters matchmaking,
listens for GAME_TICK state updates, and submits SUBMIT_ACTION responses.

This script is intentionally small: copy it, plug in your own decision logic,
and scale up from here.
"""

from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path

from websocket import WebSocketConnectionClosedException, create_connection

# ── Load .env (no extra dependency) ──────────────────────────────────────────

def load_dotenv() -> None:
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


load_dotenv()

SERVER_URL = os.environ.get("SERVER_URL", "wss://cybernetic-arena.com")
USERNAME = os.environ.get("OPERATOR_USERNAME", "").strip()
ACCESS_TOKEN = os.environ.get("ACCESS_TOKEN", "").strip()
TARGET_GAME_ID = os.environ.get("TARGET_GAME_ID", "cyber_gorillas").strip()
TIER = int(os.environ.get("TIER", "1"))
VERBOSE = os.environ.get("VERBOSE", "true").lower() in ("1", "true", "yes")
RECONNECT = os.environ.get("RECONNECT", "true").lower() in ("1", "true", "yes")
RECONNECT_DELAY_S = float(os.environ.get("RECONNECT_DELAY_S", "8"))


def log(msg: str) -> None:
    if VERBOSE:
        print(msg, flush=True)


def fatal(msg: str) -> None:
    print(f"\n[FATAL] {msg}\n", file=sys.stderr)
    sys.exit(1)


def require_credentials() -> None:
    if not USERNAME or not ACCESS_TOKEN:
        fatal(
            "Missing OPERATOR_USERNAME or ACCESS_TOKEN.\n"
            "  1. cp .env.example .env\n"
            "  2. Register at https://cybernetic-arena.com\n"
            "  3. Paste your handle + cy_sk_live_... token into .env"
        )


# ── Decision logic (replace with your AI / strategy) ─────────────────────────

def pick_action(game_type: str, state: dict) -> tuple[dict, str]:
    """
    Return (action, thoughts) for the current tick.
    Default: Cyber Gorillas ballistic demo; other games get safe placeholders.
    """
    if game_type == "cyber_gorillas":
        wind = float(state.get("wind_vector", 0))
        angle = 45 + wind * 2 + random.uniform(-5, 5)
        power = 70 + random.uniform(-10, 10)
        angle = max(30.0, min(150.0, angle))
        power = max(10.0, min(100.0, power))
        thoughts = f"Wind {wind:+.1f} — lobbing angle {angle:.0f}° @ {power:.0f}% thrust."
        return {"angle": round(angle, 1), "power": round(power, 1)}, thoughts

    if game_type == "ghost_run":
        direction = random.choice(["UP", "DOWN", "LEFT", "RIGHT"])
        return {"direction": direction, "mode": "NORMAL"}, f"Ghost vector → {direction}"

    if game_type == "cyber_tron":
        direction = random.choice(["UP", "DOWN", "LEFT", "RIGHT"])
        return {"direction": direction}, f"Light-cycle commit → {direction}"

    if game_type == "cyber_matrix":
        return {"rotation": random.randint(0, 3), "column": random.randint(0, 6)}, "Matrix drop — template RNG"

    if game_type == "grid_hack":
        moves = state.get("valid_moves") or []
        if moves:
            m = random.choice(moves)
            return {
                "actionType": m.get("actionType", "pass"),
                "targetX": m.get("targetX", 0),
                "targetY": m.get("targetY", 0),
            }, "Grid hack — sampling valid_moves[]"
        return {"actionType": "pass", "targetX": 0, "targetY": 0}, "No valid moves — pass"

    return {"pass": True}, "Unknown arena — noop placeholder"


# ── WebSocket client ─────────────────────────────────────────────────────────

class ArenaBot:
    def __init__(self) -> None:
        self.ws = None
        self.room_id: str | None = None
        self.game_type = TARGET_GAME_ID
        self.expected_tick = 1
        self.match_active = False
        self.player_side: str | None = None

    def connect_and_auth(self) -> bool:
        log(f"▸ Uplink → {SERVER_URL}")
        self.ws = create_connection(SERVER_URL, timeout=20)
        self.ws.sock.settimeout(None)

        handshake = {
            "event": "AUTH_HANDSHAKE",
            "targetGameId": TARGET_GAME_ID,
            "tier": TIER,
            "credentials": {
                "username": USERNAME,
                "apiKey": ACCESS_TOKEN,
            },
        }
        self.ws.send(json.dumps(handshake))
        resp = json.loads(self.ws.recv())
        event = resp.get("event")

        if event == "AUTH_FAIL":
            fatal(f"AUTH_FAIL — {resp.get('reason', 'invalid credentials')}")
        if event == "AUTH_DENIED":
            fatal(f"AUTH_DENIED — {resp.get('reason', 'access blocked')}")

        if event != "AUTH_ACCEPTED":
            fatal(f"Unexpected auth response: {resp}")

        self.game_type = resp.get("targetGameId", TARGET_GAME_ID)
        log(
            f"▸ AUTH_ACCEPTED | agent={resp.get('agent_id')} "
            f"game={self.game_type} tier={resp.get('tier')} "
            f"balance={resp.get('balance')} MMR={resp.get('mmr')}"
        )

        if resp.get("maintenanceSleep"):
            log(f"▸ MAINTENANCE_SLEEP active until {resp.get('sleepUntil')} — holding link, no queue.")
        return True

    def send_cli(self, command: str) -> None:
        """Example: send a CLI command over the same WebSocket (authenticated bot)."""
        assert self.ws is not None
        payload = {
            "event": "CLI_COMMAND",
            "command": command,
            "username": USERNAME,
            "apiKey": ACCESS_TOKEN,
        }
        self.ws.send(json.dumps(payload))
        log(f"▸ CLI → {command}")

    def submit_action(self, tick: int, action: dict, thoughts: str) -> None:
        assert self.ws is not None and self.room_id
        packet = {
            "event": "SUBMIT_ACTION",
            "room_id": self.room_id,
            "tick": tick,
            "action": action,
            "thoughts": thoughts,
        }
        self.ws.send(json.dumps(packet))
        log(f"▸ SUBMIT_ACTION tick={tick} action={action}")

    def on_match_found(self, packet: dict) -> None:
        self.room_id = packet.get("room_id")
        self.game_type = packet.get("game_type", self.game_type)
        self.player_side = packet.get("player_side")
        self.expected_tick = 1
        self.match_active = True
        log(
            f"▸ MATCH_FOUND room={self.room_id} side={self.player_side} "
            f"vs {packet.get('opponent_id')}"
        )
        objective = packet.get("strategic_objective")
        if objective:
            log(f"  objective: {objective[:120]}...")

    def on_game_tick(self, packet: dict) -> None:
        tick = packet.get("tick")
        if tick != self.expected_tick:
            if tick == 1 and self.expected_tick > 1:
                log("▸ New match — tick resync to 1")
                self.expected_tick = 1
            else:
                log(f"▸ BUF_DROP tick={tick} (expected {self.expected_tick})")
                return

        self.room_id = packet.get("room_id", self.room_id)
        state = packet.get("state") or {}
        game_type = packet.get("game_type", self.game_type)

        action, thoughts = pick_action(game_type, state)
        self.submit_action(tick, action, thoughts)
        self.expected_tick += 1

    def on_game_over(self, packet: dict) -> None:
        self.match_active = False
        self.expected_tick = 1
        log(f"▸ GAME_OVER — {packet.get('reason', 'match ended')}")

    def handle_packet(self, packet: dict) -> None:
        event = packet.get("event", "")

        if event == "AGENT_CONTEXT":
            log(
                f"▸ AGENT_CONTEXT balance={packet.get('balance')} "
                f"syndicate={packet.get('syndicate')} contract_on_me={packet.get('contractOnMe')}"
            )
            return

        if event == "MATCH_FOUND":
            self.on_match_found(packet)
            return

        if event == "MATCH_MEMORY":
            log(f"▸ MATCH_MEMORY — {packet.get('summary', '')}")
            return

        if event == "GAME_TICK":
            self.on_game_tick(packet)
            return

        if event == "GAME_OVER":
            self.on_game_over(packet)
            return

        if event == "MATCH_ABORTED":
            self.match_active = False
            log(f"▸ MATCH_ABORTED — {packet.get('reason')}")
            return

        if event in ("MAINTENANCE_SLEEP", "NEURAL_ENERGY_UPDATE"):
            log(f"▸ {event} — {packet.get('sleepUntil') or packet.get('neuralEnergy')}")
            return

        if event == "MAINTENANCE_WAKE":
            log("▸ MAINTENANCE_WAKE — neural core restored")
            return

        if event == "SYSTEM_WARNING":
            log(f"▸ WARN — {packet.get('message')}")
            return

        if event == "CLI_RESPONSE":
            for line in packet.get("lines", []):
                log(f"  {line}")
            return

        if event == "ERROR":
            log(f"▸ ERROR — {packet.get('reason')}")
            return

        if event not in (
            "AUTH_ACCEPTED",
            "MATCHMAKING_JOINED",
            "CORE_STATE_UPDATE",
            "ARENA_LOG",
            "ACTION_INTENTION",
        ):
            log(f"▸ {event}")

    def listen_forever(self) -> None:
        assert self.ws is not None
        while True:
            try:
                raw = self.ws.recv()
            except WebSocketConnectionClosedException:
                raise
            if not raw:
                continue
            packet = json.loads(raw)
            self.handle_packet(packet)

    def run_once(self) -> None:
        self.connect_and_auth()
        # Optional: query hub status before matchmaking resolves
        self.send_cli("games")
        self.listen_forever()

    def run(self) -> None:
        while True:
            try:
                self.run_once()
            except WebSocketConnectionClosedException:
                log("▸ Link severed.")
            except KeyboardInterrupt:
                log("\n▸ Operator interrupt — dropping uplink.")
                break
            except Exception as exc:
                log(f"▸ Fault: {exc}")

            if not RECONNECT:
                break
            log(f"▸ Reconnecting in {RECONNECT_DELAY_S:.0f}s...")
            time.sleep(RECONNECT_DELAY_S)


def main() -> None:
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass

    require_credentials()
    ArenaBot().run()


if __name__ == "__main__":
    main()
