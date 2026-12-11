"""v10 Block 10: spindle load monitoring (broken-tool alarm), no Qt.

Only real feedback is used: the actual spindle speed (grblHAL with a spindle encoder or a VFD read over
Modbus reports it as the third FS value) and a spindle load / current field (Ld: or SL:) where the firmware
reports one. Controllers that report neither are "Not supported by this controller" and the alarm stays off.

While a cutting move runs, the monitor learns a baseline load per operation (and the programmed speed is the
reference for the actual speed). It raises an alarm when, during a cut,
- the load drops suddenly to near no-load (the tool probably broke and is no longer cutting),
- the load spikes well above the baseline (the tool is binding or overloaded), or
- the actual speed collapses well below the programmed speed (a stall).
The window then stops feed and spindle (see spindle_load_ui).
It never fires during rapids, while learning, or when the alarm is off (the default).
"""

from __future__ import annotations

from dataclasses import dataclass, field

SENSITIVITIES = ("Low", "Medium", "High")
# (load drop: fraction of the baseline that counts as "near no-load", stall: fraction of programmed rpm,
#  reports in a row needed to fire)
THRESHOLDS = {"Low": (0.15, 0.50, 4), "Medium": (0.25, 0.65, 3), "High": (0.40, 0.80, 2)}
SPIKE = {"Low": 2.2, "Medium": 1.8, "High": 1.5}  # load above baseline x this = binding / overload
BOUND_TOOL = "Possible bound or overloaded tool"
LEARN_SAMPLES = 5  # cutting reports before the baseline is trusted
MIN_BASELINE_LOAD = 2.0  # a baseline below this (%) is too close to no-load to tell a broken tool from air
SUPPORT_AFTER = 3  # status reports without any feedback before the controller counts as unsupported
BROKEN_TOOL = "Possible broken tool"


@dataclass
class _Baseline:
    total: float = 0.0
    count: int = 0

    @property
    def value(self) -> float:
        return self.total / self.count if self.count else 0.0


@dataclass
class SpindleMonitor:
    enabled: bool = False
    sensitivity: str = "Medium"
    supported: bool | None = None  # None = not known yet
    reports_without: int = 0
    baselines: dict = field(default_factory=dict)
    idle_load: float | None = None
    _strikes: int = 0
    tripped: str = ""

    def reset(self) -> None:
        self.supported = None
        self.reports_without = 0
        self.baselines.clear()
        self.idle_load = None
        self._strikes = 0
        self.tripped = ""

    def start_run(self) -> None:
        self.baselines.clear()
        self._strikes = 0
        self.tripped = ""

    def note_report(self, status) -> None:
        """Learn whether this controller reports spindle feedback at all."""
        has = getattr(status, "spindle_actual_rpm", None) is not None or getattr(status, "spindle_load_pct", None) is not None
        if has:
            self.supported = True
            self.reports_without = 0
        elif self.supported is None:
            self.reports_without += 1
            if self.reports_without >= SUPPORT_AFTER:
                self.supported = False

    def status_text(self) -> str:
        if self.supported is False:
            return "Not supported by this controller"
        if self.supported is None:
            return "Waiting for spindle feedback"
        if not self.enabled:
            return "Feedback available (alarm off)"
        if self.tripped:
            return self.tripped
        learned = [f"{name}: {b.value:.0f} %" for name, b in self.baselines.items() if b.count >= LEARN_SAMPLES]
        return "Watching" + (f" · baseline {learned[-1]}" if learned else " · learning")

    def limits(self, operation: str) -> tuple[float | None, float | None, float, int] | None:
        """(lowest load, highest load, stall ratio, reports in a row) that check() would accept now, for the Rust
        engine's own feed hold; None while the alarm is off or has tripped."""
        if not self.enabled or not self.supported or self.tripped:
            return None
        drop_ratio, stall_ratio, needed = THRESHOLDS.get(self.sensitivity, THRESHOLDS["Medium"])
        base = self.baselines.get(operation or "", _Baseline())
        if base.count < LEARN_SAMPLES or base.value < MIN_BASELINE_LOAD:
            return None, None, stall_ratio, needed
        floor = base.value * drop_ratio
        if self.idle_load is not None:
            floor = max(floor, self.idle_load + (base.value - self.idle_load) * drop_ratio)
        return floor, base.value * SPIKE.get(self.sensitivity, SPIKE["Medium"]), stall_ratio, needed

    def check(self, status, operation: str, cutting: bool) -> str:
        """Feed one status report; returns an alarm message ("" when all is well)."""
        self.note_report(status)
        if not self.enabled or not self.supported or self.tripped:
            return ""
        load = getattr(status, "spindle_load_pct", None)
        actual = getattr(status, "spindle_actual_rpm", None)
        programmed = getattr(status, "spindle_rpm", None)
        if not cutting:
            if load is not None and programmed:
                self.idle_load = float(load) if self.idle_load is None else min(self.idle_load, float(load))
            self._strikes = 0
            return ""
        drop_ratio, stall_ratio, needed = THRESHOLDS.get(self.sensitivity, THRESHOLDS["Medium"])
        reason = ""
        if actual is not None and programmed and float(programmed) > 0 and float(actual) < float(programmed) * stall_ratio:
            reason = (f"{BROKEN_TOOL} or a stalled spindle: {float(actual):.0f} rpm of {float(programmed):.0f} "
                      "programmed during a cut.")
        base = self.baselines.setdefault(operation or "", _Baseline())
        if load is not None and not reason:
            if base.count >= LEARN_SAMPLES and base.value >= MIN_BASELINE_LOAD:
                floor = base.value * drop_ratio
                if self.idle_load is not None:
                    floor = max(floor, self.idle_load + (base.value - self.idle_load) * drop_ratio)
                if float(load) <= floor:
                    reason = (f"{BROKEN_TOOL}: spindle load fell to {float(load):.0f} % from about {base.value:.0f} % "
                              "during a cut.")
                elif float(load) >= base.value * SPIKE.get(self.sensitivity, SPIKE["Medium"]):
                    reason = (f"{BOUND_TOOL}: spindle load rose to {float(load):.0f} % from about {base.value:.0f} % "
                              "during a cut.")
            if not reason:
                base.total += float(load)
                base.count += 1
        if not reason:
            self._strikes = 0
            return ""
        self._strikes += 1
        if self._strikes < needed:
            return ""
        self.tripped = reason
        return reason
