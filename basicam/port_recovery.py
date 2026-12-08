"""v10 Block 1: automatic reconnection after the serial port drops.

Pure logic (no Qt, no serial) so the back-off and the reset/no-reset decisions can be tested:
- ``ReconnectSchedule``: 1, 2, 4, 8 s, then every 10 s, giving up after about two minutes.
- ``ReopenTracker``: the first attempts reopen the port with DTR/RTS held low so the board keeps running
  and keeps its position; after two no-reset reopens that opened but got no status reply, fall back to a
  normal open (the board resets, the handshake runs again and the position must be verified again).
"""

from __future__ import annotations

from dataclasses import dataclass, field

BACKOFF_STEPS_S = (1.0, 2.0, 4.0, 8.0)
STEADY_INTERVAL_S = 10.0
GIVE_UP_AFTER_S = 120.0
PROBE_TIMEOUT_S = 2.0  # how long a no-reset reopen waits for the status reply to `?`
NO_RESET_TRIES = 2


@dataclass
class ReconnectSchedule:
    """Delays between reconnect attempts; ``next_delay`` returns None once the time budget is spent."""

    steps: tuple = BACKOFF_STEPS_S
    steady: float = STEADY_INTERVAL_S
    give_up_after: float = GIVE_UP_AFTER_S
    attempts: int = 0
    elapsed: float = 0.0

    def next_delay(self) -> float | None:
        delay = self.steps[self.attempts] if self.attempts < len(self.steps) else self.steady
        if self.elapsed + delay > self.give_up_after + 1e-9:
            return None
        self.attempts += 1
        self.elapsed += delay
        return delay

    def delays(self) -> list[float]:
        """Every delay this schedule would give (a fresh copy is consumed, not this one)."""
        copy = ReconnectSchedule(self.steps, self.steady, self.give_up_after)
        out = []
        while (delay := copy.next_delay()) is not None:
            out.append(delay)
        return out


@dataclass
class ReopenTracker:
    """Chooses a no-reset reopen or a normal (resetting) reopen for each attempt."""

    no_reset_failures: int = 0
    max_no_reset: int = NO_RESET_TRIES
    history: list = field(default_factory=list)

    def use_no_reset(self) -> bool:
        return self.no_reset_failures < self.max_no_reset

    def no_reply(self) -> None:
        """The port opened without a reset but the controller did not answer `?`."""
        self.no_reset_failures += 1
        self.history.append("no_reply")

    def open_failed(self) -> None:
        """The port could not be opened at all (still unplugged): not counted against the no-reset tries."""
        self.history.append("open_failed")


def looks_like_boot_banner(line: str) -> bool:
    """A start-up banner means the board reset while the port reopened: the position is lost."""
    text = str(line or "").strip().casefold()
    return text.startswith(("grbl ", "grblhal ", "[welcome", "grbl_esp32")) or "for help]" in text
