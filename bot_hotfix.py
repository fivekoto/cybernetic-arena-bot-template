"""Shared live-reload helper for dashboard `sys_patch`.

Bump SCRIPT_VERSION (or GAMES_SCRIPT_VERSION) after edits — if sys_patch worked,
the bot console prints the new number (e.g. SCRIPT_VERSION 1 → 2).
"""

from __future__ import annotations

import importlib
import sys
from typing import Callable, Optional

OnRebind = Callable[[object, object], None]

HOTFIX_EVENT = "TRIGGER_HOTFIX_REFLECT"


def apply_hotfix(
    instance: object,
    *,
    class_name: str,
    log: Callable[[str], None],
    on_rebind: Optional[OnRebind] = None,
) -> None:
    mod_name = instance.__class__.__module__
    mod = sys.modules.get(mod_name)
    if mod is None:
        log("HOTFIX FAILED: module not loaded")
        return

    old_ver = getattr(mod, "SCRIPT_VERSION", "?")
    log(f"HOTFIX: reloading {mod_name}... (SCRIPT_VERSION={old_ver})")
    try:
        new_mod = importlib.reload(mod)
        cls = getattr(new_mod, class_name)
        instance.__class__ = cls
        if on_rebind:
            on_rebind(instance, new_mod)
        new_ver = getattr(new_mod, "SCRIPT_VERSION", "?")
        log(f"HOTFIX: rebind complete. SCRIPT_VERSION {old_ver} → {new_ver}")
    except Exception as exc:
        log(f"HOTFIX FAILED: {exc}")
