"""The controller and the program pump on the Rust serial engine (v12 Block 7).

Both keep the interface of ``machine.GrblController`` and ``program_pump.ProgramPump``, so the window, the handshake,
KILL, pause, tool changes and single block work the same. What differs is inside the engine thread: lines are sent
ahead into the controller's receive buffer (character counting), and a load spike holds the feed without waiting for
Python. See ``rust/basicam_rs/src/serial.rs`` for the safety rules.
"""
from __future__ import annotations

import re
import threading
from types import SimpleNamespace
from typing import Callable

from basicam import accel
from basicam.machine import GrblController
from basicam.program_pump import ProgramPump, code_of, numbered

DEFAULT_RX_BUFFER = 128
RX_MARGIN = 8  # bytes left free for real-time characters and firmware that counts differently
# G10 / G28.1 / G30.1 and $ settings write the EEPROM; G54-G59, G28, G30 read it. AVR boards can lose serial data then.
_EEPROM = re.compile(r"^\$|\bG0*(?:10|28|30|5[4-9])(?:\.1)?(?![\d.])", re.IGNORECASE)
_MOTION = re.compile(r"\bG0*([0-3])(?![0-9.])", re.IGNORECASE)


def rx_buffer_bytes(options: str) -> int:
    """The receive buffer from ``[OPT:V,15,128]`` (codes, planner blocks, buffer), less a margin."""
    numbers = [int(part) for part in str(options or "").split(",")[1:] if part.strip().isdigit()]
    size = numbers[1] if len(numbers) > 1 else DEFAULT_RX_BUFFER
    return max(64, min(size, 1024)) - RX_MARGIN


class RustGrblController(GrblController):
    def __init__(self, port: str, baudrate: int = 115200, reset_on_open: bool = True, engine=None) -> None:
        self.engine = engine if engine is not None else accel.rs.SerialEngine(str(port), int(baudrate), bool(reset_on_open))
        self.port = SimpleNamespace(port=str(port), baudrate=int(baudrate), write=self._write)
        self.reset_on_open = bool(reset_on_open)
        self.lock = threading.RLock()
        self.streaming = False

    def _write(self, data: bytes) -> None:
        """What ``GrblController``'s own methods write: one line or one real-time byte."""
        if data.endswith(b"\n"):
            self.engine.write_line(data[:-1].decode("ascii"))
        elif not (self.streaming and data == b"?"):  # the engine polls while it streams
            self.engine.write_realtime(data[0])

    @property
    def is_open(self) -> bool:
        return self.engine is not None and self.engine.is_open

    def read_lines(self) -> list[str]:
        return self.engine.read_lines() if self.engine is not None else []

    def read_raw(self) -> bytes:
        return bytes(self.engine.read_raw()) if self.engine is not None else b""

    def close(self) -> None:
        engine, self.engine = self.engine, None
        if engine is not None:
            engine.close()


class RustProgramPump(ProgramPump):
    """``stops``: line indexes that hold until :meth:`release` (tool changes); ``single_block``: whether each motion
    block holds. Both replace the Python pump's ``gate`` callback, which would need the interpreter for every line."""

    def __init__(self, controller: RustGrblController, lines: list[str], prepare: Callable[[str], str] | None = None,
                 first_number: int = 1, stops=(), single_block: bool = False, rx_buffer: int = DEFAULT_RX_BUFFER - RX_MARGIN) -> None:
        super().__init__(controller, lines, prepare, first_number)
        from basicam.single_block import is_motion_block

        self.engine = controller.engine
        self.rx_buffer = int(rx_buffer)
        self._codes = [code_of(raw) for raw in self.lines]
        self._stops = {int(i) for i in stops}
        self._single = bool(single_block)
        self._motion = [bool(code) and is_motion_block(code) for code in self._codes]
        self._prepared_for = None

    # -------------------------------------------------------------- what to send
    def _texts(self) -> list[str | None]:
        return [numbered(self.prepare(code), self.first_number + i) if code else None for i, code in enumerate(self._codes)]

    def _scale_key(self) -> str:
        return self.prepare("G1 X1 F1000")

    def start(self) -> None:
        feed, feeding = [], False
        for code in self._codes:
            found = _MOTION.findall(code)
            if found:
                feeding = found[-1] != "0"
            feed.append(feeding)
        self.sent_numbers = {self.first_number + i: i for i, code in enumerate(self._codes) if code}
        self._prepared_for = self._scale_key()
        self.controller.streaming = True
        self.engine.start_program(self._texts(), [i in self._stops for i in range(len(self.lines))], self._motion, feed,
                                  [bool(_EEPROM.search(code)) for code in self._codes], self.rx_buffer, self._single)

    def set_single_block(self, on: bool) -> None:
        self._single = bool(on)
        self.engine.set_single_block(self._single)

    def set_load_limits(self, limits: tuple | None) -> None:
        """(floor, ceiling, stall ratio, reports in a row), or None: the engine's own feed hold (see SpindleMonitor)."""
        self.engine.set_load_limits(*(limits or ()))

    def release(self, skip: bool = False) -> None:
        if self.held_at is not None:
            self.held_at = None
            self.engine.release(bool(skip))

    def stop(self) -> None:
        super().stop()
        self.controller.streaming = False
        try:
            self.engine.stop_program()
        except OSError:
            pass  # the port is gone: nothing is sent any more

    def join(self, timeout: float = 1.0) -> None:
        pass

    # -------------------------------------------------------------- window side
    def _refresh(self) -> None:
        self.index, self.held_at, done, error = self.engine.progress()
        if done is not None and self.done is None:
            self.done, self.error = done, error
            self.controller.streaming = False

    def drain_sent(self) -> list[tuple[int, str]]:
        if self.done is None:
            key = self._scale_key()
            if key != self._prepared_for:  # the speed multiplier changed: new F words for what is not sent yet
                self._prepared_for = key
                self.engine.replace_lines([(i, text) for i, text in enumerate(self._texts()) if text is not None and i >= self.index])
        sent = self.engine.take_sent()
        self._refresh()
        return sent

    def drain_received(self) -> list[str]:
        lines = self.engine.read_lines()
        self._refresh()
        return lines

    def step(self) -> None:
        raise NotImplementedError("The Rust engine runs on its own thread.")


__all__ = ["RustGrblController", "RustProgramPump", "rx_buffer_bytes"]
