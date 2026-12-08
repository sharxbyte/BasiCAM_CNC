"""v10 Block 1: keep Windows from suspending the USB serial port while a machine is connected.

Turns off "USB selective suspend" for the active power plan with ``powercfg`` (no elevation: if Windows
refuses, nothing is changed and the caller shows a hint about the Device Manager setting). The previous
AC/DC values are written to a flag file first, so they are restored on disconnect, on exit, and on the next
start after a crash. No-op on other systems.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

USB_SUBGROUP = "2a737441-1930-4402-8d77-b2bebba308a3"
SELECTIVE_SUSPEND = "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"
_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_HEX_VALUE = re.compile(r":\s*0x([0-9a-fA-F]+)")

DEVICE_MANAGER_HINT = (
    "Windows may switch the USB serial port off to save power, which drops the machine connection. "
    "To stop it: Device Manager > Ports (COM & LPT) > your controller > Properties > Power Management, "
    "untick \"Allow the computer to turn off this device to save power\" (and the same on the USB Root Hub)."
)


def is_supported() -> bool:
    return sys.platform.startswith("win")


def _run(args: list[str]) -> subprocess.CompletedProcess | None:
    """powercfg without a console window; None when it cannot run at all."""
    kwargs = {"capture_output": True, "text": True, "timeout": 10}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(["powercfg", *args], **kwargs)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _ok(result) -> bool:
    return result is not None and getattr(result, "returncode", 1) == 0


def active_scheme() -> str | None:
    result = _run(["/getactivescheme"])
    if not _ok(result):
        return None
    match = _GUID.search(result.stdout or "")
    return match.group(0) if match else None


def read_values(scheme: str) -> tuple[int, int] | None:
    """(AC, DC) selective-suspend indexes of ``scheme``; the last two hex values in the query output
    (the words are translated on non-English Windows, the order is not)."""
    result = _run(["/query", scheme, USB_SUBGROUP, SELECTIVE_SUSPEND])
    if not _ok(result):
        return None
    values = _HEX_VALUE.findall(result.stdout or "")
    if len(values) < 2:
        return None
    return int(values[-2], 16), int(values[-1], 16)


def _write(scheme: str, ac: int, dc: int) -> bool:
    steps = (
        ["/setacvalueindex", scheme, USB_SUBGROUP, SELECTIVE_SUSPEND, str(int(ac))],
        ["/setdcvalueindex", scheme, USB_SUBGROUP, SELECTIVE_SUSPEND, str(int(dc))],
        ["/setactive", scheme],
    )
    return all(_ok(_run(step)) for step in steps)


def disable_selective_suspend(flag_path: Path) -> str:
    """Turn selective suspend off. Returns "disabled", "already_off", "unsupported" or "failed"."""
    if not is_supported():
        return "unsupported"
    flag_path = Path(flag_path)
    if flag_path.exists():
        return "disabled"  # already done by this program (a flag holds the values to restore)
    scheme = active_scheme()
    old = read_values(scheme) if scheme else None
    if scheme is None or old is None:
        return "failed"
    if old == (0, 0):
        return "already_off"
    try:
        flag_path.parent.mkdir(parents=True, exist_ok=True)
        flag_path.write_text(json.dumps({"scheme": scheme, "ac": old[0], "dc": old[1]}), encoding="utf-8")
    except OSError:
        return "failed"  # without a flag a crash could not restore the values: change nothing
    if _write(scheme, 0, 0):
        return "disabled"
    _write(scheme, old[0], old[1])  # best effort: put back anything that did change
    try:
        flag_path.unlink()
    except OSError:
        pass
    return "failed"


def restore_selective_suspend(flag_path: Path) -> bool:
    """Put back the values saved in ``flag_path`` (also after a crash). True when nothing is left to do."""
    flag_path = Path(flag_path)
    if not flag_path.exists():
        return True
    try:
        saved = json.loads(flag_path.read_text(encoding="utf-8"))
        scheme = str(saved["scheme"])
        ac, dc = int(saved["ac"]), int(saved["dc"])
    except (OSError, ValueError, KeyError, TypeError):
        try:
            flag_path.unlink()
        except OSError:
            pass
        return False
    if not _GUID.fullmatch(scheme):
        try:
            flag_path.unlink()
        except OSError:
            pass
        return False
    if not is_supported():
        return False
    if not _write(scheme, ac, dc):
        return False  # keep the flag: the next start tries again
    try:
        flag_path.unlink()
    except OSError:
        pass
    return True
