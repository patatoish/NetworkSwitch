"""Windows network mode control — firewall + WinDivert inbound drop for Mute."""

from __future__ import annotations

import subprocess
import threading
import time
from enum import Enum

RULE_PREFIX = "NetworkSwitch_"

RULE_OFF_OUT = f"{RULE_PREFIX}Off_Out"
RULE_OFF_IN = f"{RULE_PREFIX}Off_In"
RULE_GHOST_OUT = f"{RULE_PREFIX}Ghost_Out"
RULE_THROTTLE_GATE = f"{RULE_PREFIX}Throttle_Gate"

ALL_RULES = (RULE_OFF_OUT, RULE_OFF_IN, RULE_GHOST_OUT, RULE_THROTTLE_GATE)

# Block outbound 92% of the time → ~8% bandwidth
THROTTLE_BLOCK_SEC = 0.92
THROTTLE_ALLOW_SEC = 0.08

MUTE_FILTER = "inbound and ip and !loopback"

_ps_lock = threading.Lock()
_init_lock = threading.Lock()
_initialized = False
_current_mode = None  # type: NetworkMode | None

_throttle_stop = threading.Event()
_throttle_thread: threading.Thread | None = None

_mute_stop = threading.Event()
_mute_thread: threading.Thread | None = None
_mute_divert = None
_mute_last_error: str | None = None


class NetworkMode(str, Enum):
    NORMAL = "normal"
    OFF = "off"
    THROTTLE = "throttle"
    GHOST = "ghost"
    MUTE = "mute"


MODE_LABELS = {
    NetworkMode.NORMAL: "Normal",
    NetworkMode.OFF: "Off (blocked)",
    NetworkMode.THROTTLE: "Throttle (crawl)",
    NetworkMode.GHOST: "Ghost (no send)",
    NetworkMode.MUTE: "Mute (no receive)",
}

MODE_DESCRIPTIONS = {
    NetworkMode.NORMAL: "Internet works normally.",
    NetworkMode.OFF: "All internet traffic blocked. Adapter still shows connected.",
    NetworkMode.THROTTLE: "Internet slowed to a crawl. Still connected, barely transfers.",
    NetworkMode.GHOST: "Nothing leaves your PC. Still looks connected.",
    NetworkMode.MUTE: "You can send packets, but nothing comes back in.",
}


def _run_ps(script: str) -> tuple[bool, str]:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output.strip()


def _set_rule(name: str, enabled: bool) -> None:
    flag = "yes" if enabled else "no"
    subprocess.run(
        [
            "netsh", "advfirewall", "firewall", "set", "rule",
            f"name={name}", "new", f"enable={flag}",
        ],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def _disable_all_rules() -> None:
    for name in ALL_RULES:
        _set_rule(name, False)


def _stop_throttle_thread() -> None:
    global _throttle_thread
    _throttle_stop.set()
    if _throttle_thread and _throttle_thread.is_alive():
        _throttle_thread.join(timeout=2)
    _throttle_stop.clear()
    _throttle_thread = None
    _set_rule(RULE_THROTTLE_GATE, False)


def _throttle_loop() -> None:
    while not _throttle_stop.is_set():
        _set_rule(RULE_THROTTLE_GATE, True)
        if _throttle_stop.wait(THROTTLE_BLOCK_SEC):
            break
        _set_rule(RULE_THROTTLE_GATE, False)
        if _throttle_stop.wait(THROTTLE_ALLOW_SEC):
            break
    _set_rule(RULE_THROTTLE_GATE, False)


def _start_throttle_thread() -> None:
    global _throttle_thread
    _stop_throttle_thread()
    _throttle_thread = threading.Thread(target=_throttle_loop, daemon=True)
    _throttle_thread.start()


def _stop_mute_thread() -> None:
    global _mute_thread, _mute_divert
    _mute_stop.set()
    divert = _mute_divert
    if divert is not None:
        try:
            divert.close()
        except Exception:
            pass
    if _mute_thread and _mute_thread.is_alive():
        _mute_thread.join(timeout=3)
    _mute_stop.clear()
    _mute_thread = None
    _mute_divert = None


def _mute_loop() -> None:
    global _mute_divert, _mute_last_error

    divert = None
    try:
        from windivert_setup import setup_windivert

        setup_windivert()
        import pydivert

        divert = pydivert.WinDivert(MUTE_FILTER)
        _mute_divert = divert
        while not _mute_stop.is_set():
            packet = divert.recv()
            if _mute_stop.is_set():
                break
            del packet
    except Exception as exc:
        _mute_last_error = str(exc)
    finally:
        _mute_divert = None
        if divert is not None:
            try:
                divert.close()
            except Exception:
                pass


def _start_mute_thread() -> tuple[bool, str]:
    global _mute_thread, _mute_last_error

    _stop_mute_thread()
    _mute_last_error = None
    _mute_thread = threading.Thread(target=_mute_loop, daemon=True)
    _mute_thread.start()

    # Wait briefly for WinDivert to open or fail
    for _ in range(30):
        if _mute_last_error:
            _stop_mute_thread()
            return False, _mute_last_error
        if _mute_divert is not None:
            return True, ""
        time.sleep(0.1)

    if _mute_last_error:
        _stop_mute_thread()
        return False, _mute_last_error

    return True, ""


def initialize() -> tuple[bool, str]:
    """Create firewall rules once at startup."""
    global _initialized, _current_mode

    with _init_lock:
        if _initialized:
            return True, "Already initialized."

        rule_list = ", ".join(f"'{name}'" for name in ALL_RULES)
        init_script = f"""
$ErrorActionPreference = 'SilentlyContinue'
$names = @({rule_list})

foreach ($name in $names) {{
    Remove-NetFirewallRule -Name $name -ErrorAction SilentlyContinue
}}

New-NetFirewallRule -Name '{RULE_OFF_OUT}' -DisplayName '{RULE_OFF_OUT}' -Direction Outbound -Action Block `
    -RemoteAddress Internet -Enabled False -Profile Any | Out-Null
New-NetFirewallRule -Name '{RULE_OFF_IN}' -DisplayName '{RULE_OFF_IN}' -Direction Inbound -Action Block `
    -RemoteAddress Internet -Enabled False -Profile Any | Out-Null
New-NetFirewallRule -Name '{RULE_GHOST_OUT}' -DisplayName '{RULE_GHOST_OUT}' -Direction Outbound -Action Block `
    -RemoteAddress Internet -Enabled False -Profile Any | Out-Null
New-NetFirewallRule -Name '{RULE_THROTTLE_GATE}' -DisplayName '{RULE_THROTTLE_GATE}' -Direction Outbound -Action Block `
    -RemoteAddress Internet -Enabled False -Profile Any | Out-Null
"""

        with _ps_lock:
            ok, output = _run_ps(init_script)

        if ok:
            _disable_all_rules()
            _initialized = True
            _current_mode = NetworkMode.NORMAL

        return ok, output


def set_mode(mode: NetworkMode) -> tuple[bool, str]:
    global _current_mode

    if not _initialized:
        ok, output = initialize()
        if not ok:
            return False, output or "Failed to initialize network rules."

    if mode == _current_mode:
        return True, MODE_DESCRIPTIONS[mode]

    with _ps_lock:
        _stop_mute_thread()
        _stop_throttle_thread()
        _disable_all_rules()

        if mode == NetworkMode.OFF:
            _set_rule(RULE_OFF_OUT, True)
            _set_rule(RULE_OFF_IN, True)
        elif mode == NetworkMode.GHOST:
            _set_rule(RULE_GHOST_OUT, True)
        elif mode == NetworkMode.MUTE:
            ok, err = _start_mute_thread()
            if not ok:
                _current_mode = NetworkMode.NORMAL
                return False, f"Mute failed: {err}"
        elif mode == NetworkMode.THROTTLE:
            _start_throttle_thread()

    _current_mode = mode
    return True, MODE_DESCRIPTIONS[mode]


def clear_all_rules() -> tuple[bool, str]:
    return set_mode(NetworkMode.NORMAL)


def get_current_mode() -> NetworkMode | None:
    return _current_mode
