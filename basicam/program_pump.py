"""Program streaming on its own thread (v5 Block 2).

The window used to send each program line from its event loop, after reading the previous line's
``ok`` there too. Anything that kept the window busy (a large import, a long toolpath calculation in a
second workflow) then stopped the stream and let the controller's buffer run dry mid-cut. The pump owns
the send / acknowledge loop instead; the window only reads what it received and shows the progress.

Lines are numbered with ``N`` words so the controller can report the block it is executing (``Ln:``),
which the pause-with-retract needs to resume from the exact line.
"""
from __future__ import annotations

import queue
import re
import threading
import time
from typing import Callable

_COMMENT = re.compile(r"\([^)]*\)")


def code_of(raw: str) -> str:
    """The G-code of one program line without comments ('' for a blank / comment-only line)."""
    return _COMMENT.sub("", raw).split(";", 1)[0].strip()


def numbered(code: str, number: int) -> str:
    """``N<number> <code>``; lines that already carry N, settings ($...) and % are left alone."""
    head = code.lstrip()
    if not head or head[0] in "$%" or head[:1].upper() == "N":
        return code
    return f"N{number} {code}"


class ProgramPump:
    """Send-and-wait streaming of ``lines`` to ``controller`` on a daemon thread.

    ``prepare(code)`` turns a line's G-code into what is sent (feed override scaling); it is called on the
    pump thread and must only read state. Everything received is queued for the window
    (:meth:`drain_received`); sent lines are queued as ``(index, text)`` (:meth:`drain_sent`).
    """

    def __init__(self, controller, lines: list[str], prepare: Callable[[str], str] | None = None,
                 first_number: int = 1, start_index: int = 0, poll_s: float = 0.002,
                 gate: Callable[[int, str], bool] | None = None) -> None:
        self.controller = controller
        self.lines = list(lines)
        self.prepare = prepare or (lambda code: code)
        self.first_number = int(first_number)
        self.index = int(start_index)  # next line to send (or the one waiting for its ok)
        self.waiting = False
        self.done: bool | None = None  # True finished, False stopped / error
        self.error = ""
        self.poll_s = poll_s
        self._received: queue.Queue[str] = queue.Queue()
        self._sent: queue.Queue[tuple[int, str]] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sent_numbers: dict[int, int] = {}  # N number -> line index
        # v10 Blocks 5 and 7: ``gate(index, raw line)`` True holds the stream *before* that line until
        # release(); it runs on the pump thread and must only read state
        self.gate = gate
        self.held_at: int | None = None
        self._released: int | None = None
        self._skip: int | None = None

    # -------------------------------------------------------------- control
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="BasiCAM program pump", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self.done is None:
            self.done = False

    def join(self, timeout: float = 1.0) -> None:
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    @property
    def running(self) -> bool:
        return self.done is None and not self._stop.is_set()

    def index_for_number(self, number: int | None) -> int | None:
        """The program line index the controller reported as executing (``Ln:``), if it was ours."""
        if number is None:
            return None
        return self.sent_numbers.get(int(number))

    def release(self, skip: bool = False) -> None:
        """Lift a gate hold: send the held line (or skip it, e.g. an M0 the tool-change dialog replaced)."""
        held = self.held_at
        if held is None:
            return
        self._released = held
        self._skip = held if skip else None
        self.held_at = None

    # -------------------------------------------------------------- window side
    def drain_received(self) -> list[str]:
        out = []
        while True:
            try:
                out.append(self._received.get_nowait())
            except queue.Empty:
                return out

    def drain_sent(self) -> list[tuple[int, str]]:
        out = []
        while True:
            try:
                out.append(self._sent.get_nowait())
            except queue.Empty:
                return out

    # -------------------------------------------------------------- thread
    def step(self) -> None:
        """One pass: read, handle acknowledgements, send the next line. Public for tests."""
        for line in self.controller.read_lines():
            self._received.put(line)
            lowered = line.lower()
            if self.waiting and lowered == "ok":
                self.waiting = False
                self.index += 1
            elif self.waiting and lowered.startswith(("error", "alarm")):
                self.error = line
                self.done = False
                self._stop.set()
                return
        if self.waiting or self.done is not None or self._stop.is_set():
            return
        while self.index < len(self.lines):
            code = code_of(self.lines[self.index])
            if code and self._skip == self.index:
                self._skip = self._released = None
                self.index += 1
                continue
            if code and self.gate is not None and self._released != self.index:
                if self.held_at == self.index or self.gate(self.index, self.lines[self.index]):
                    self.held_at = self.index
                    return
            if code:
                number = self.first_number + self.index
                text = numbered(self.prepare(code), number)
                try:
                    self.controller.send_line(text)
                except Exception as error:  # port gone
                    self.error = str(error)
                    self.done = False
                    self._stop.set()
                    return
                self.sent_numbers[number] = self.index
                self._released = None
                self._sent.put((self.index, text))
                self.waiting = True
                return
            self.index += 1
        self.done = True

    def _run(self) -> None:
        while not self._stop.is_set() and self.done is None:
            try:
                self.step()
            except Exception as error:  # never leave the window thinking it still streams
                self.error = str(error)
                self.done = False
                return
            time.sleep(self.poll_s)
