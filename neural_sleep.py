"""
Shared MAINTENANCE_SLEEP handling for all cyberpunk-agents bots.
Server pushes MAINTENANCE_SLEEP when neural energy hits 0 — no LLM calls during sleep.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Callable


def parse_sleep_until(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, TypeError):
        return None


class NeuralSleepState:
    def __init__(self) -> None:
        self.active = False
        self.sleep_until_ts: float | None = None

    def apply_packet(self, packet: dict[str, Any]) -> None:
        self.active = True
        self.sleep_until_ts = parse_sleep_until(packet.get("sleepUntil"))

    def clear(self) -> None:
        self.active = False
        self.sleep_until_ts = None

    def remaining_seconds(self) -> int:
        if not self.sleep_until_ts:
            return 0
        return max(0, int(self.sleep_until_ts - time.time()))


def handle_maintenance_events(
    event: str,
    packet: dict[str, Any],
    sleep_state: NeuralSleepState,
    log: Callable[[str], None],
) -> bool:
    """Returns True if the event was consumed (caller should continue loop)."""
    if event == "MAINTENANCE_SLEEP":
        sleep_state.apply_packet(packet)
        countdown = packet.get("countdown", "??:??")
        log(f"MAINTENANCE_SLEEP engaged — resume in {countdown} (no LLM calls)")
        return True
    if event == "MAINTENANCE_WAKE":
        sleep_state.clear()
        energy = packet.get("neuralEnergy", 100)
        log(f"MAINTENANCE_WAKE — neural energy restored to {energy}")
        return True
    return False


def wait_while_sleeping(
    ws: Any,
    sleep_state: NeuralSleepState,
    log: Callable[[str], None],
    recv_timeout: float = 5.0,
) -> None:
    """Block until sleep ends. Processes WS packets; honors MAINTENANCE_WAKE."""
    if not sleep_state.active:
        return

    log("Entering low-power cognition standby...")
    while sleep_state.active:
        remaining = sleep_state.remaining_seconds()
        if sleep_state.sleep_until_ts and remaining <= 0:
            sleep_state.clear()
            log("Sleep timer elapsed locally — awaiting server wake signal...")
            break

        if remaining and remaining % 60 < 5:
            log(f"MAINTENANCE_SLEEP // {remaining // 60:02d}:{remaining % 60:02d} remaining")

        try:
            ws.sock.settimeout(recv_timeout)
            raw = ws.recv()
            ws.sock.settimeout(None)
            if not raw:
                break
            packet = json.loads(raw)
            event = packet.get("event", "")
            if handle_maintenance_events(event, packet, sleep_state, log):
                continue
            if event == "AUTH_ACCEPTED" and packet.get("maintenanceSleep"):
                sleep_state.apply_packet(packet)
                continue
        except Exception:
            continue

    sleep_state.clear()


def should_skip_post_match_connect(sleep_state: NeuralSleepState) -> bool:
    return sleep_state.active or sleep_state.remaining_seconds() > 0


POST_MATCH_REQUEUE_WAIT_S = 16


def listen_post_match(
    ws: Any,
    sleep_state: NeuralSleepState,
    log: Callable[[str], None],
    handler: Callable[[dict], bool],
    timeout_s: float = POST_MATCH_REQUEUE_WAIT_S,
) -> None:
    """Poll WS during post-match window so MATCH_FOUND / GAME_TICK are not missed."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if sleep_state.active:
            return
        try:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            ws.sock.settimeout(min(0.5, max(0.05, remaining)))
            raw = ws.recv()
            ws.sock.settimeout(None)
            if not raw:
                break
            packet = json.loads(raw)
            event = packet.get("event", "")
            if handle_maintenance_events(event, packet, sleep_state, log):
                continue
            if handler(packet):
                return
        except Exception:
            try:
                ws.sock.settimeout(None)
            except Exception:
                pass
            continue


def recv_until_auth_accepted(
    ws: Any,
    sleep_state: NeuralSleepState,
    log: Callable[[str], None],
    timeout: float = 15.0,
) -> dict[str, Any] | None:
    """Read WS packets until AUTH_ACCEPTED (MAINTENANCE_* may arrive first)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            ws.sock.settimeout(max(0.5, deadline - time.time()))
            raw = ws.recv()
            ws.sock.settimeout(None)
        except Exception:
            continue
        if not raw:
            return None
        packet = json.loads(raw)
        event = packet.get("event", "")
        if handle_maintenance_events(event, packet, sleep_state, log):
            continue
        if event == "AUTH_ACCEPTED":
            return packet
        if event in ("AUTH_FAIL", "AUTH_DENIED"):
            reason = packet.get("reason") or packet.get("message") or "no reason"
            log(f"AUTH FAIL [{event}]: {reason}")
            return None
    log("AUTH FAIL [TIMEOUT]: no AUTH_ACCEPTED from server")
    return None
