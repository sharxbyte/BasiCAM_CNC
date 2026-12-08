"""v10 Block 1: keep the machine connected (auto-reconnect, reopen without reset, USB power saving).

A mixin for the main window. It relies on the window's connection plumbing in ``app.py``:
``grbl_controller``, ``machine_timer``, ``terminal_core``, ``settings``, ``_open_controller``,
``_set_machine_controls``, ``_clock``, ``session_manager``.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QLabel, QVBoxLayout, QWidget

from basicam import usb_power
from basicam.machine import GrblController, parse_grbl_status
from basicam.port_recovery import PROBE_TIMEOUT_S, ReconnectSchedule, ReopenTracker, looks_like_boot_banner

AUTO_RECONNECT_KEY = "machine/auto_reconnect"
USB_KEEP_AWAKE_KEY = "machine/usb_keep_awake"
USB_HINT_SHOWN_KEY = "machine/usb_hint_shown"


def _bool_setting(settings, key: str, default: bool) -> bool:
    if settings is None:
        return default
    value = settings.value(key, default)
    if isinstance(value, str):
        return value.strip().casefold() in ("1", "true", "yes", "on")
    return bool(value)


class ConnectionKeeperMixin:
    """Auto-reconnect after a dropped port, preferring a reopen that does not reset the board."""

    # ---- settings
    def auto_reconnect_enabled(self) -> bool:
        return _bool_setting(getattr(self, "settings", None), AUTO_RECONNECT_KEY, True)

    def set_auto_reconnect_enabled(self, enabled: bool) -> None:
        settings = getattr(self, "settings", None)
        if settings is not None:
            settings.setValue(AUTO_RECONNECT_KEY, bool(enabled))
        box = getattr(self, "auto_reconnect_box", None)
        if box is not None and box.isChecked() != bool(enabled):
            box.blockSignals(True)
            box.setChecked(bool(enabled))
            box.blockSignals(False)
        if not enabled:
            self._cancel_auto_reconnect("Auto-reconnect turned off.")

    def usb_keep_awake_enabled(self) -> bool:
        return _bool_setting(getattr(self, "settings", None), USB_KEEP_AWAKE_KEY, True)

    def set_usb_keep_awake_enabled(self, enabled: bool) -> None:
        settings = getattr(self, "settings", None)
        if settings is not None:
            settings.setValue(USB_KEEP_AWAKE_KEY, bool(enabled))
        if not enabled:
            self._usb_keep_awake_off()
        elif self.grbl_controller is not None:
            self._usb_keep_awake_on()

    def _reconnect_note(self, text: str) -> None:
        """The Connect tab's reconnect line: attempts, and the result once reconnected."""
        label = getattr(self, "reconnect_status_label", None)
        if label is not None:
            label.setText(text)
            label.setVisible(bool(text))

    def _build_auto_reconnect_box(self) -> QWidget:
        box = QCheckBox("Auto-reconnect if the port drops")
        box.setToolTip(
            "When the USB connection drops, try the same port and baud rate again (1, 2, 4, 8 s, then every 10 s, "
            "for about two minutes). The port is reopened without resetting the board when possible, so the "
            "position is kept. Never after you disconnect yourself."
        )
        box.setChecked(self.auto_reconnect_enabled())
        box.toggled.connect(self.set_auto_reconnect_enabled)
        self.auto_reconnect_box = box
        self.reconnect_status_label = QLabel("")
        self.reconnect_status_label.setWordWrap(True)
        self.reconnect_status_label.setVisible(False)
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(box)
        layout.addWidget(self.reconnect_status_label)
        return holder

    # ---- controller construction (tests replace this)
    def _make_controller(self, port: str, baudrate: int, reset_on_open: bool = True):
        return GrblController(str(port), int(baudrate), reset_on_open=reset_on_open)

    # ---- the port dropped
    def _connection_lost(self, port: str, baud: str, kept: dict) -> None:
        """Called by the poll loop after the port failed; ``kept`` holds the state from before the drop."""
        self._kept_connection_state = dict(kept or {})
        self._reconnect_probe = None
        if not port or not self.auto_reconnect_enabled():
            self._usb_keep_awake_off()
            return
        if not self.auto_reconnect_pending():  # a drop during a reconnect attempt keeps the running schedule
            self._reconnect_schedule = ReconnectSchedule()
            self._reopen_tracker = ReopenTracker()
        self._reconnect_target = (str(port), str(baud))
        self._schedule_next_reconnect()

    def auto_reconnect_pending(self) -> bool:
        return getattr(self, "_reconnect_target", None) is not None

    def _reconnect_timer_obj(self) -> QTimer:
        timer = getattr(self, "_reconnect_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._auto_reconnect_attempt)
            self._reconnect_timer = timer
        return timer

    def _schedule_next_reconnect(self) -> None:
        schedule = getattr(self, "_reconnect_schedule", None)
        target = getattr(self, "_reconnect_target", None)
        if schedule is None or target is None:
            return
        delay = schedule.next_delay()
        if delay is None:
            self._cancel_auto_reconnect(
                f"Auto-reconnect gave up on {target[0]} after about two minutes. Check the cable and power, "
                "then use Reconnect."
            )
            self._usb_keep_awake_off()
            return
        self._reconnect_next_delay = delay
        message = f"Connection lost · reconnecting to {target[0]} (attempt {schedule.attempts} in {delay:g} s)"
        self._reconnect_note(message)
        self.terminal_core.log("info", f"{message}.")
        self._reconnect_timer_obj().start(int(delay * 1000))

    def _cancel_auto_reconnect(self, message: str = "") -> None:
        timer = getattr(self, "_reconnect_timer", None)
        if timer is not None:
            timer.stop()
        was_pending = self.auto_reconnect_pending()
        self._reconnect_target = None
        self._reconnect_schedule = None
        self._reconnect_probe = None
        if message and was_pending:
            self.terminal_core.log("info", message)
            self._reconnect_note(message)

    def _auto_reconnect_attempt(self) -> bool:
        """One attempt: a no-reset reopen (waiting for a status reply), or a normal open after two misses."""
        target = getattr(self, "_reconnect_target", None)
        if target is None or self.grbl_controller is not None:
            return False
        port, baud = target
        tracker = getattr(self, "_reopen_tracker", None) or ReopenTracker()
        self._reopen_tracker = tracker
        if not tracker.use_no_reset():
            return self._reconnect_with_reset(port, baud)
        try:
            baudrate = int(baud)
        except (TypeError, ValueError):
            baudrate = 115200
        try:
            controller = self._make_controller(port, baudrate, reset_on_open=False)
        except Exception as error:
            tracker.open_failed()
            self.terminal_core.log("info", f"Reconnect: {port} is not back yet ({error}).")
            self._schedule_next_reconnect()
            return False
        self.grbl_controller = controller
        kept = getattr(self, "_kept_connection_state", {}) or {}
        # identification is kept (the board did not reset), but nothing is trusted until it answers `?`
        self.handshake = kept.get("handshake")
        self.grbl_capabilities = kept.get("capabilities")
        if kept.get("settings"):
            self.grbl_settings = dict(kept["settings"])
        self.preflight_complete = False
        self.position_verified = False
        now = self._clock()
        self._reconnect_probe = {"started": now, "port": port, "baud": baudrate}
        self._last_status_at = now
        self._not_responding = False
        self.machine_poll_ticks = 0
        try:
            controller.send_realtime(b"?")
        except Exception:
            pass
        self.terminal_core.log("info", f"Reopened {port} without resetting the board; asking for its status.")
        self.machine_timer.start()
        self._set_machine_controls()
        return True

    def _reconnect_with_reset(self, port: str, baud: str) -> bool:
        """Fallback: a normal open (the board may reset) with the full handshake; the position is cleared."""
        self.terminal_core.log(
            "info", f"Reconnect: {port} did not answer without a reset; opening it normally (the board resets)."
        )
        ok = bool(self._open_controller(port, str(baud), quiet=True))
        if ok:
            self._reconnect_done(kept_position=False)
        else:
            self._schedule_next_reconnect()
        return ok

    def _reconnect_done(self, kept_position: bool) -> None:
        port = (getattr(self, "_reconnect_target", None) or ("",))[0]
        timer = getattr(self, "_reconnect_timer", None)
        if timer is not None:
            timer.stop()
        self._reconnect_target = None
        self._reconnect_schedule = None
        self._reconnect_probe = None
        self._lost_port = None
        if kept_position:
            message = f"Reconnected to {port}, position kept."
        else:
            message = f"Reconnected to {port}; the controller reset, the position must be verified again."
        self.terminal_core.log("info", message)
        self._reconnect_note(message)
        self.statusBar().showMessage(message, 10000)
        self._set_diagnostic("" if kept_position else "The controller reset while reconnecting: verify the position.")
        self._usb_keep_awake_on()
        self._set_machine_controls()

    def _reconnect_probe_lines(self, lines: list[str]) -> list[str]:
        """While a no-reset reopen waits for its status reply. Returns the lines the normal loop should see."""
        probe = getattr(self, "_reconnect_probe", None)
        if probe is None:
            return lines
        if any(looks_like_boot_banner(line) for line in lines):
            return self._probe_saw_reset(lines)  # a banner anywhere in the batch: the board reset
        for line in lines:
            if parse_grbl_status(line) is not None:
                kept = getattr(self, "_kept_connection_state", {}) or {}
                self._reconnect_probe = None
                self.preflight_complete = bool(kept.get("preflight_complete", False))
                self.position_verified = bool(kept.get("position_verified", False))
                box = getattr(self, "position_verified_box", None)
                if box is not None:
                    box.blockSignals(True)
                    box.setChecked(self.position_verified)
                    box.blockSignals(False)
                self._reconnect_done(kept_position=True)
                return lines
        if self._clock() - float(probe["started"]) >= PROBE_TIMEOUT_S:
            self._probe_no_reply()
            return []
        return lines

    def _probe_saw_reset(self, lines: list[str]) -> list[str]:
        """The board printed its start-up banner: it reset anyway. Identify it again; the position is lost."""
        from basicam.grbl_handshake import Handshake

        probe = self._reconnect_probe or {}
        self._reconnect_probe = None
        boot_wait = float(getattr(self.current_machine, "boot_wait_s", 3.0) or 3.0) if self.current_machine else 3.0
        self.handshake = Handshake(baud=int(probe.get("baud", 115200)), boot_wait_s=boot_wait)
        self.handshake.start(self._clock())
        self._handshake_reported = False
        self.grbl_capabilities = None
        self.grbl_status = None
        self.preflight_complete = False
        self._preflight_pending = True
        self.position_verified = False
        self._reconnect_done(kept_position=False)
        return lines

    def _probe_no_reply(self) -> None:
        probe = self._reconnect_probe or {}
        self._reconnect_probe = None
        tracker = getattr(self, "_reopen_tracker", None) or ReopenTracker()
        self._reopen_tracker = tracker
        tracker.no_reply()
        self.terminal_core.log("info", f"Reconnect: no status reply from {probe.get('port', 'the port')}.")
        self.machine_timer.stop()
        try:
            self.grbl_controller.close()
        except Exception:
            pass
        self.grbl_controller = None
        self.grbl_capabilities = None
        self._set_machine_controls()
        target = getattr(self, "_reconnect_target", None)
        if target is not None and not tracker.use_no_reset():
            self._reconnect_with_reset(*target)
        else:
            self._schedule_next_reconnect()

    # ---- Windows USB selective suspend
    def _usb_flag_path(self) -> Path:
        manager = getattr(self, "session_manager", None)
        base = Path(getattr(manager, "cache_dir", Path.home())).parent
        return base / "usb_power_restore.json"

    def _usb_keep_awake_on(self) -> str:
        if not self.usb_keep_awake_enabled() or not usb_power.is_supported():
            return "off"
        result = usb_power.disable_selective_suspend(self._usb_flag_path())
        if result == "failed":
            settings = getattr(self, "settings", None)
            if not _bool_setting(settings, USB_HINT_SHOWN_KEY, False):
                if settings is not None:
                    settings.setValue(USB_HINT_SHOWN_KEY, True)
                self.terminal_core.log("info", usb_power.DEVICE_MANAGER_HINT)
                self.statusBar().showMessage(
                    "Could not turn off USB power saving; see the terminal for the Device Manager setting.", 15000
                )
        return result

    def _usb_keep_awake_off(self) -> bool:
        try:
            return usb_power.restore_selective_suspend(self._usb_flag_path())
        except Exception:
            return False
