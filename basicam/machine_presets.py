"""Machine preset library (v11 Block 6): Brand -> Model -> Version -> upgrade packages. No Qt here.

A preset pre-fills a machine profile: work area, feeds, spindle range, controller, holder, auxiliaries and the
start and end of its G-code. The machines themselves are listed in ``data/machine_presets.json``. ``check`` names the
values that are typical figures rather than published ones (the window marks them), ``enter`` the ones only the
owner can know (the window asks for them). Homing and the soft limit wizard measure the real machine, and
measured limits always win over a preset.

Custom one-off builds have no preset; their control boards do (``BOARDS``).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from basicam.data import DataError, check, is_texts, load

BOARDS = "Controller Boards (Generic / DIY)"
EXPORT = "Export only (LinuxCNC style)"
EXPORT_BEAM = "Export only (industrial laser / waterjet / EDM)"


def _read_posts() -> tuple[dict[str, str], dict[str, dict]]:
    """``data/posts.json``, checked: the controller dialects and each post's program start and end."""
    data = load("posts.json")
    dialects = check("posts.json: dialects", data["dialects"], {k: lambda v: isinstance(v, str) for k in data["dialects"]})
    lines = lambda v: is_texts(v) and bool(v)  # noqa: E731
    for name, post in data["posts"].items():
        check(f"posts.json: {name}", post, {"dialect": lambda v: v in dialects, "header": lines, "footer": lines},
              required=("dialect", "header", "footer"))
        if "M30" not in post["footer"] or "M5" not in post["footer"]:
            raise DataError(f"posts.json: {name}: the footer must stop the spindle (M5) and end the program (M30)")
    return dialects, data["posts"]


DIALECTS, POSTS = _read_posts()
VALUE_LABELS = {"travel": "Work area", "feed": "Max feed", "rapid": "Rapid rate", "rpm": "Spindle speed"}


@dataclass(frozen=True)
class Upgrade:
    """One package the owner ticks. ``sets``: preset values it replaces; ``adds``: auxiliaries; packages of
    the same ``group`` exclude each other; ``axes``: controller axes the package needs."""

    name: str
    sets: dict = field(default_factory=dict)
    adds: tuple[str, ...] = ()
    group: str = ""
    axes: int = 3


@dataclass(frozen=True)
class Preset:
    brand: str
    model: str
    version: str
    travel: tuple[float, float, float]
    rapid: float = 5000.0
    feed: tuple[float, float, float] = (5000.0, 5000.0, 1000.0)
    rpm: tuple[int, int] = (0, 24000)
    controller: str = "GRBL"
    post: str = "grbl"
    process: str = "mill"
    layout: str = "gantry3"
    frame: str = "gantry"
    holder: str = "ER11"  # tool_holding system; "Split 1/4" and "Split 1/8" name one split collet
    homing: bool = True
    home: str = "max"
    probe: bool = False
    spindle_controlled: bool = True
    reverse: bool = False
    aux: tuple[str, ...] = ()
    changer: int = 0
    baud: int = 115200
    upgrades: tuple[Upgrade, ...] = ()
    check: tuple[str, ...] = ("feed", "rapid")
    enter: tuple[str, ...] = ()
    note: str = ""

    @property
    def title(self) -> str:
        return " ".join(p for p in (self.brand, self.model, self.version) if p and p != "Standard" and p != BOARDS)


def presets() -> tuple[Preset, ...]:
    from basicam.machine_preset_data import PRESETS

    return PRESETS


# ------------------------------------------------------------------ finding
def brands() -> list[str]:
    return sorted({p.brand for p in presets() if p.brand != BOARDS}, key=str.casefold) + [BOARDS]


def models(brand: str) -> list[str]:
    return list(dict.fromkeys(p.model for p in presets() if p.brand == brand))


def versions(brand: str, model: str) -> list[str]:
    return [p.version for p in presets() if p.brand == brand and p.model == model]


def find(brand: str, model: str, version: str) -> Preset | None:
    return next((p for p in presets() if (p.brand, p.model, p.version) == (brand, model, version)), None)


def search(text: str) -> list[Preset]:
    words = str(text).casefold().split()
    return [p for p in presets() if all(w in f"{p.brand} {p.model} {p.version}".casefold() for w in words)] if words else []


# ------------------------------------------------------------------ applying
VALUE_KEYS = ("travel", "rapid", "feed", "rpm", "controller", "post", "process", "layout", "frame", "holder", "homing", "home",
              "probe", "spindle_controlled", "reverse", "changer", "baud")


def _chosen(preset: Preset, upgrades) -> list[Upgrade]:
    names = set(upgrades)
    return [u for u in preset.upgrades if u.name in names]


def values_for(preset: Preset, upgrades=()) -> dict:
    """The preset's values with the ticked upgrade packages applied."""
    values = {k: getattr(preset, k) for k in VALUE_KEYS}
    values.update(aux=list(preset.aux), laser_head=False)
    for upgrade in _chosen(preset, upgrades):
        values.update({k: v for k, v in upgrade.sets.items() if k != "z"})
        if "z" in upgrade.sets:
            values["travel"] = (values["travel"][0], values["travel"][1], float(upgrade.sets["z"]))
        values["aux"] += [kind for kind in upgrade.adds if kind not in values["aux"]]
    return values


def problems(preset: Preset, upgrades=(), entered: dict | None = None) -> list[str]:
    """Why this choice cannot be used yet: two packages of one kind, missing axes, values still to enter."""
    from basicam.machine_types import controller_spec

    chosen = _chosen(preset, upgrades)
    values = {**values_for(preset, upgrades), **(entered or {})}
    out = []
    for group in dict.fromkeys(u.group for u in chosen if u.group):
        names = [u.name for u in chosen if u.group == group]
        if len(names) > 1:
            out.append("Choose one of: " + ", ".join(names) + ".")
    spec = controller_spec(values["controller"])
    for upgrade in chosen:
        if upgrade.axes > spec.max_axes:
            out.append(f"{upgrade.name} needs a controller with {upgrade.axes} axes; {spec.name} drives {spec.max_axes}."
                       + (" Tick a controller swap as well." if any(u.group == "controller" for u in preset.upgrades) else ""))
    lathe = str(values["layout"]).startswith("lathe")
    for key in preset.enter:
        value = values[key]
        if key == "rpm":
            missing = float(value[1]) <= 0
        elif isinstance(value, (tuple, list)):
            missing = any(float(v) <= 0 for i, v in enumerate(value) if not (lathe and i == 1))
        else:
            missing = float(value) <= 0
        if missing:
            out.append(f"Enter your machine's {VALUE_LABELS[key].lower()}.")
    return out


def holding_for(holder: str) -> dict:
    from basicam.tool_holding import default_holding

    if not holder:
        return {}
    if holder.startswith("Split "):
        return {"system": "Split", "sizes": [{"1/4": 6.35, "1/8": 3.175}[holder.split()[1]]], "custom": {}}
    return default_holding(holder)


def apply_preset(machine, preset: Preset, upgrades=(), entered: dict | None = None):
    """Fill ``machine`` from the preset. Only what a preset knows changes: the port, limits found by homing,
    keep-outs, the table, the tool table and the rest of the owner's settings stay."""
    from basicam.auxiliaries import AuxOutput
    from basicam.machine_types import Head
    from basicam.rotary_devices import RotaryDevice

    values = {**values_for(preset, upgrades), **(entered or {})}
    machine.travel_mm = tuple(float(v) for v in values["travel"])
    machine.max_feed_mm_min = tuple(float(v) for v in values["feed"])
    machine.rapid_mm_min = float(values["rapid"])
    machine.spindle_min_rpm, machine.spindle_max_rpm = (int(v) for v in values["rpm"])
    machine.controller = values["controller"]
    machine.process, machine.layout, machine.frame = values["process"], values["layout"], values["frame"]
    machine.axes = []  # derived from the layout and travel
    machine.homing_direction = values["home"]
    machine.has_homing_switches = bool(values["homing"])
    machine.probe_present = bool(values["probe"])
    machine.spindle_controlled = bool(values["spindle_controlled"])
    machine.spindle_reverse = bool(values["reverse"])
    machine.baud = int(values["baud"])
    machine.tool_holding = holding_for(values["holder"])
    post = POSTS["grbl_laser" if values["process"] == "laser" and values["post"] == "grbl" else values["post"]]
    machine.post = {"dialect": post["dialect"], "header": list(post["header"]), "footer": list(post["footer"])}
    old = {o.kind: o for o in machine.aux_outputs}  # commands the owner has set stay
    machine.aux_outputs = [old.get(kind) or AuxOutput(kind) for kind in values["aux"]]
    pockets = int(values["changer"])
    lathe = values["layout"].startswith("lathe")
    machine.tool_changer.kind = ("turret" if lathe else "carousel") if pockets else "none"
    machine.tool_changer.pockets = pockets
    machine.tool_change_mode = "Automatic" if pockets else "Manual"
    laser = [h for h in machine.heads if h.process == "laser"]
    machine.heads = [h for h in machine.heads if h.process != "laser"]
    if values["laser_head"]:
        machine.heads += laser or [Head("Laser module", "laser")]
    if values["layout"] == "gantry3_rotary" and not machine.rotary_devices:
        machine.rotary_devices.append(RotaryDevice(name="4th-axis rotary"))
    machine.preset = {"brand": preset.brand, "model": preset.model, "version": preset.version,
                      "upgrades": [u.name for u in _chosen(preset, upgrades)]}
    return machine


def preset_of(machine) -> tuple[Preset | None, list[str]]:
    data = dict(getattr(machine, "preset", {}) or {})
    return find(data.get("brand", ""), data.get("model", ""), data.get("version", "")), list(data.get("upgrades", []))


# ------------------------------------------------------------------ G-code dialects
def apply_dialect(program: str, dialect: str) -> str:
    """The exported file in the controller's own form: Mach and Haas controls take comments only in
    parentheses, and Haas / Fanuc files start and end with % and carry a program number."""
    if dialect not in ("mach3", "haas"):
        return program
    lines = []
    for line in program.splitlines():
        code, mark, comment = line.partition(";")
        if mark:
            text = comment.strip().replace("(", "[").replace(")", "]").replace("·", "-")
            text = text.encode("ascii", "replace").decode("ascii")
            line = f"{code.rstrip()} ({text})".strip() if text else code.rstrip()
        lines.append(line)
    if dialect == "haas":
        lines = ["%", "O00001", *lines, "%"]
    return "\n".join(lines) + "\n"


__all__ = ["BOARDS", "DIALECTS", "POSTS", "Preset", "Upgrade", "VALUE_LABELS", "apply_dialect", "apply_preset", "brands", "find",
           "holding_for", "models", "preset_of", "presets", "problems", "search", "values_for", "versions"]
