"""The machines of the preset library (v11 Block 6). Data only; ``machine_presets`` explains the fields.

Work areas are the makers' published figures where those could be found; every other value is named in
``check`` so the window marks it as typical. Lengths are mm, feeds mm/min.
"""
from __future__ import annotations

from basicam.machine_presets import BOARDS, EXPORT, EXPORT_BEAM, Preset, Upgrade

IN = 25.4
ALL = ("travel", "feed", "rapid", "rpm")
TFR = ("travel", "feed", "rapid")

# ------------------------------------------------------------------ upgrade packages
HOMING = Upgrade("Limit / homing switch kit", {"homing": True})
PROBE = Upgrade("Touch probe / tool setter", {"probe": True})
AIR = Upgrade("Air assist", adds=("air_assist",))
MIST = Upgrade("Mist / air blast", adds=("mist",))
FLOOD = Upgrade("Flood coolant", adds=("flood",))
DUST = Upgrade("Dust collection (switched by the controller)", adds=("dust",))
FUME = Upgrade("Fume extraction (switched by the controller)", adds=("fume",))
ROTARY = Upgrade("4th-axis rotary", {"layout": "gantry3_rotary"}, axes=4)
LASER_HEAD = Upgrade("Laser module (second head)", {"laser_head": True})


def _spindle(name: str, low: int, high: int, holder: str, controlled: bool = True) -> Upgrade:
    return Upgrade(name, {"rpm": (low, high), "holder": holder, "spindle_controlled": controlled}, group="spindle")


VFD_800 = _spindle("0.8 kW VFD spindle (ER11)", 8000, 24000, "ER11")
VFD_1500 = _spindle("1.5 kW VFD spindle (ER11)", 8000, 24000, "ER11")
VFD_2200 = _spindle("2.2 kW VFD spindle (ER20)", 8000, 24000, "ER20")
VFD_3000 = _spindle("3 kW VFD spindle (ER20)", 6000, 24000, "ER20")
TRIM_ROUTER = _spindle('Trim router, 1/4" collet', 10000, 30000, "Split 1/4", False)


def _swap(name: str, controller: str, post: str) -> Upgrade:
    return Upgrade(f"Controller swap: {name}", {"controller": controller, "post": post}, group="controller")


TO_GRBLHAL = _swap("grblHAL board", "grblHAL", "grbl")
TO_FLUIDNC = _swap("FluidNC board", "FluidNC", "grbl")
TO_LINUXCNC = _swap("LinuxCNC (Mesa)", EXPORT, "linuxcnc")
TO_GRBL_LASER = _swap("GRBL laser board", "GRBL", "grbl_laser")
SWAPS = (TO_GRBLHAL, TO_FLUIDNC)

ROUTER_PACKS = (VFD_800, VFD_1500, VFD_2200, PROBE, LASER_HEAD, AIR, DUST, *SWAPS, ROTARY)
SMALL_PACKS = (PROBE, LASER_HEAD, AIR, *SWAPS, ROTARY)
PLANT_PACKS = (PROBE, DUST, MIST, ROTARY)
MILL_PACKS = (PROBE, FLOOD, MIST, ROTARY)
LASER_PACKS = (HOMING, AIR, FUME)


def _bed(label: str, x: float, y: float, z: float) -> Upgrade:
    return Upgrade(label, {"travel": (x, y, z)}, group="bed")


def _rows(brand: str, model: str, sizes, **common) -> list[Preset]:
    """One preset per version of a model: ``sizes`` = (version, (x, y, z)[, changes])."""
    return [Preset(brand, model, row[0], row[1], **{**common, **(row[2] if len(row) > 2 else {})}) for row in sizes]


def _inch(*rows) -> list[tuple]:
    """Rows whose work area is given in inches."""
    return [(row[0], tuple(round(v * IN, 1) for v in row[1]), *row[2:]) for row in rows]


def _router(**changes) -> dict:
    """A belt or screw driven hobby router with a hand-switched trim router."""
    return {"rpm": (10000, 30000), "holder": "Split 1/4", "spindle_controlled": False, "upgrades": ROUTER_PACKS, **changes}


def _ipm(xy: float, z: float) -> tuple[float, float, float]:
    return (xy * IN, xy * IN, z * IN)


def _saved(where: str) -> str:
    return f"{where} runs saved files: export the G-code and load it there."


def _routers() -> list[Preset]:
    p: list[Preset] = []
    c3d = "Carbide 3D"
    p += _rows(c3d, "Shapeoko 2", [("Standard", (300, 300, 60)), ("1000 x 1000 mm rails", (800, 800, 60))],
               **_router(homing=False, upgrades=(HOMING, *ROUTER_PACKS), rapid=5000, feed=(5000, 5000, 500), check=TFR))
    fast = _router(rapid=10000, feed=(10000, 10000, 5000))
    p += _rows(c3d, "Shapeoko 3", _inch(("Standard", (16, 16, 3)), ("XL", (33, 16, 3)), ("XXL", (33, 33, 3))), **fast)
    p += _rows(c3d, "Shapeoko 4", _inch(("Standard", (17.5, 17.5, 4)), ("XL", (33, 17.5, 4)), ("XXL", (33, 33, 4))), **{**fast, "check": TFR})
    p += _rows(c3d, "Shapeoko Pro", _inch(("Standard", (17, 17, 4)), ("XL", (33, 17, 4)), ("XXL", (33, 33, 4))), **{**fast, "check": TFR})
    p += _rows(c3d, "Shapeoko 5 Pro", [("2x2", (623, 623, 101.6)), ("4x2", (1237, 623, 101.6)), ("4x4", (1237, 1237, 101.6))],
               **{**fast, "probe": True, "check": TFR})
    p += _rows(c3d, "Shapeoko HDM", _inch(("Standard", (27, 21, 6))), rapid=10000, feed=(10000, 10000, 5000), rpm=(8000, 24000), holder="ER20",
               probe=True, upgrades=(AIR, MIST, DUST, *SWAPS, ROTARY), check=ALL)
    nomad = {"rapid": 2500, "feed": (2500, 2500, 1500), "probe": True, "frame": "moving_table", "upgrades": (MIST, AIR)}
    p += _rows(c3d, "Nomad 883", [("Original / Pro", (203, 203, 76), {"rpm": (2000, 10000)})], **nomad)
    p += _rows(c3d, "Nomad 3", [("Standard", (203, 203, 76), {"rpm": (9000, 24000)})], **nomad)

    p += _rows("Inventables", "X-Carve", [("500 mm", (300, 300, 65)), ("750 mm", (550, 550, 65)), ("1000 mm", (750, 750, 65))],
               **_router(homing=False, rapid=8000, feed=(8000, 8000, 500), upgrades=(HOMING, *ROUTER_PACKS), check=TFR))
    p += _rows("Inventables", "X-Carve Pro", [("4x2", (1220, 610, 95)), ("4x4", (1220, 1220, 95))], rapid=10000, feed=(10000, 10000, 3000),
               rpm=(8000, 24000), holder="ER20", probe=True, upgrades=(DUST, AIR, *SWAPS, ROTARY), check=ALL)

    one = _router(rapid=10000, feed=(10000, 10000, 3000), controller=EXPORT, post="linuxcnc", probe=True,
                  upgrades=(VFD_800, VFD_1500, VFD_2200, LASER_HEAD, DUST, TO_GRBLHAL, ROTARY), check=TFR, note=_saved("The Buildbotics controller"))
    p += _rows("Onefinity", "Original", _inch(("Machinist X-35", (16, 16, 5.25)), ("Woodworker X-50", (32, 32, 5.25)),
                                              ("Journeyman X-50", (48, 32, 5.25))), **one)
    p += _rows("Onefinity", "Pro", _inch(("Machinist", (16, 16, 5.25)), ("Woodworker", (32, 32, 5.25)), ("Journeyman", (48, 32, 5.25)),
                                         ("Foreman", (48, 48, 5.25))), **one)
    elite = {**one, "rapid": 600 * IN, "feed": _ipm(600, 225), "rpm": (8000, 24000), "holder": "ER20", "spindle_controlled": True,
             "upgrades": (TRIM_ROUTER, VFD_1500, LASER_HEAD, DUST, TO_GRBLHAL, ROTARY)}
    p += _rows("Onefinity", "Elite (Gen 1)", _inch(("Woodworker", (32, 32, 6.5)), ("Journeyman", (48, 32, 6.5)), ("Foreman", (48, 48, 6.5))),
               **{**elite, "post": "mach3", "check": ("feed", "rpm"), "note": _saved("The Masso controller")})
    p += _rows("Onefinity", "Elite (Gen 2)", _inch(("Woodworker", (33, 33, 6.5)), ("Journeyman", (49, 33, 6.5)), ("Foreman", (49, 49.125, 6.5))),
               **{**elite, "check": ("rpm",), "note": _saved("The Redline controller")})

    mr = _router(homing=False, rapid=4000, feed=(4000, 4000, 1000), upgrades=(HOMING, *ROUTER_PACKS))
    p += _rows("MillRight", "M3", [("Standard", (260, 260, 60))], **{**mr, "rapid": 2000, "feed": (2000, 2000, 1000), "check": TFR})
    p += _rows("MillRight", "Carve King", _inch(("Original", (17, 17, 3))), **{**mr, "check": TFR})
    p += _rows("MillRight", "Carve King 2", _inch(("Standard", (17.25, 17.25, 4))), **{**mr, "check": TFR})
    mega = {**mr, "homing": True, "rapid": 10000, "feed": (10000, 10000, 2500), "upgrades": ROUTER_PACKS}
    p += _rows("MillRight", "Mega V", [("Standard", (485, 500, 95)), ("XL", (890, 890, 95))], **mega)
    p += _rows("MillRight", "Mega V Pro", [("Standard", (494, 500, 152))],
               **{**mega, "controller": EXPORT, "post": "mach3", "upgrades": (VFD_1500, VFD_2200, LASER_HEAD, DUST, TO_GRBLHAL, ROTARY),
                  "note": _saved("The Masso controller")})
    p += _rows("MillRight", "Power Route", [("Plus", (630, 630, 120)), ("Max", (1275, 1275, 158))], **mega)

    s = "SainSmart Genmitsu"
    fast_motor = Upgrade("20000 rpm spindle motor", {"rpm": (0, 20000)}, group="spindle")
    g30 = {"rapid": 2000, "feed": (2000, 2000, 800), "rpm": (0, 10000), "frame": "moving_table", "homing": False,
           "upgrades": (_bed("Extension kit to 3040 (Y 380 mm)", 300, 380, 45), fast_motor, HOMING, *SMALL_PACKS)}
    switches = {"homing": True, "probe": True}
    p += _rows(s, "3018", [("PRO", (300, 180, 45)), ("PROVer", (260, 155, 35), switches), ("PROVer V2", (290, 180, 40), switches),
                           ("PROVer Mach3", (260, 155, 35), {"homing": True, "controller": EXPORT, "post": "mach3", "note": _saved("Mach3")})], **g30)
    p += _rows(s, "3020", [("PRO MAX", (300, 205, 73))], **{**g30, **switches, "rpm": (8000, 25000), "rapid": 3000, "feed": (3000, 3000, 1000),
                                                           "check": ALL, "upgrades": SMALL_PACKS})
    g40 = {"rapid": 5000, "feed": (5000, 5000, 1500), "upgrades": (VFD_800, TRIM_ROUTER, *SMALL_PACKS)}
    p += _rows(s, "4030 PROVerXL", [("V1", (400, 300, 110), {"rpm": (0, 12000)}), ("V2", (400, 300, 110), {"rpm": (0, 10000)})],
               **{**g40, "upgrades": (_bed("6060 extension kit", 600, 600, 110), *g40["upgrades"])})
    p += _rows(s, "4040", [("PRO", (400, 400, 78), {"rpm": (0, 10000), "check": TFR}),
                           ("PRO MAX", (400, 400, 78), {"rpm": (6500, 30000), "holder": "Split 1/4"})], **g40)

    ob = _router(rapid=5000, feed=(5000, 5000, 1500), check=TFR)
    p += _rows("OpenBuilds", "LEAD CNC", [("1010", (780, 810, 90)), ("1515", (1170, 1250, 90), {"check": ("feed", "rapid")})], **ob)
    p += _rows("OpenBuilds", "WorkBee", [("1010", (770, 770, 122)), ("1050", (270, 770, 122)), ("1510", (770, 1270, 122)),
                                         ("1515", (1270, 1270, 122))], **ob)
    p += _rows("OpenBuilds", "MiniMill", [("Standard", (120, 195, 80))],
               **{**ob, "frame": "moving_table", "homing": False, "upgrades": (HOMING, *ROUTER_PACKS)})

    p += _rows("FoxAlien", "Masuter", [("Original / Pro", (400, 400, 55)), ("3S", (400, 400, 75))], rapid=5000, feed=(5000, 5000, 1000),
               rpm=(0, 10000), upgrades=(VFD_800, TRIM_ROUTER, *SMALL_PACKS), check=ALL)
    p += _rows("Sienci Labs", "LongMill", [("MK1 12 x 30", (320, 810, 80)), ("MK1 30 x 30", (810, 810, 80)), ("MK2 30 x 30", (792, 845, 115)),
                                           ("MK2 48 x 30", (1250, 845, 115))],
               **_router(homing=False, rapid=4000, feed=(4000, 4000, 3000), upgrades=(HOMING, *ROUTER_PACKS), check=TFR))
    p += _rows("Stepcraft", "D-Series", [("D.420", (300, 420, 140)), ("D.600", (420, 600, 140)), ("D.840", (600, 840, 140))], controller=EXPORT,
               post="mach3", rapid=3000, feed=(3000, 3000, 3000), rpm=(5000, 25000), holder="Split 1/8", spindle_controlled=False,
               upgrades=(VFD_800, VFD_1500, PROBE, LASER_HEAD, DUST, *SWAPS, ROTARY), check=ALL, note=_saved("UCCNC"))

    av = {"controller": EXPORT, "post": "mach3", "rpm": (8000, 24000), "holder": "ER20", "check": ("travel", "feed", "rpm"),
          "note": _saved("Mach4 or Centroid")}
    nema34 = Upgrade("NEMA 34 motors", {"rapid": 800 * IN, "feed": _ipm(400, 250)}, group="motors")
    servo = Upgrade("ClearPath servo motors", {"rapid": 1200 * IN, "feed": _ipm(600, 300)}, group="motors")
    p += _rows("Avid CNC", "Benchtop Pro", _inch(("2424", (25, 25, 8)), ("2436", (25, 37, 8))),
               **{**av, "rapid": 300 * IN, "feed": _ipm(200, 100), "upgrades": (
                   VFD_3000, TRIM_ROUTER, Upgrade("NEMA 34 motors", {"rapid": 400 * IN, "feed": _ipm(250, 150)}, group="motors"),
                   Upgrade("ClearPath servo motors", {"rapid": 500 * IN, "feed": _ipm(350, 200)}, group="motors"), *PLANT_PACKS)})
    p += _rows("Avid CNC", "Standard", _inch(("4848", (50, 50, 8)), ("4896", (50, 98, 8))),
               **{**av, "rapid": 500 * IN, "feed": _ipm(250, 100), "upgrades": (VFD_3000, TRIM_ROUTER, *PLANT_PACKS), "check": ALL})
    p += _rows("Avid CNC", "PRO", _inch(("4848", (50, 50, 8)), ("4896", (50, 98, 8)), ("60120", (61, 122, 8))),
               **{**av, "rapid": 500 * IN, "feed": _ipm(250, 100), "upgrades": (VFD_3000, TRIM_ROUTER, nema34, servo, *PLANT_PACKS)})
    lg = {"controller": EXPORT, "post": "mach3", "rpm": (6000, 24000), "holder": "ER20", "probe": True, "rapid": 10000, "feed": (10000, 10000, 3000),
          "upgrades": PLANT_PACKS, "check": TFR, "note": _saved("The pendant controller")}
    p += _rows("Laguna", "IQ", _inch(("24 x 36", (24, 36, 6)), ("PRO 24 x 36 (10 in gantry)", (24, 36, 10))), **lg)
    p += _rows("Laguna", "Swift", _inch(("4 x 4", (49, 49, 7.5)), ("4 x 8", (49, 97, 7.5)), ("5 x 10", (61, 121, 7.5))), **lg)
    sb = {"controller": EXPORT, "post": "linuxcnc", "rpm": (6000, 24000), "holder": "ER20", "probe": True, "rapid": 350 * IN,
          "feed": _ipm(350, 150), "check": ALL, "note": "The ShopBot software opens G-code files and converts them."}
    changer = Upgrade("Automatic tool changer (7 tools)", {"changer": 7, "holder": "ISO20"})
    p += _rows("ShopBot", "Desktop", _inch(("24 x 18", (24, 18, 3.5)), ("MAX 36 x 24", (36, 24, 5.5))), **{**sb, "upgrades": (TRIM_ROUTER, *PLANT_PACKS)})
    p += _rows("ShopBot", "PRSstandard", _inch(("48 x 48", (49, 49, 8)), ("96 x 48", (97, 49, 8))), **{**sb, "upgrades": (TRIM_ROUTER, *PLANT_PACKS)})
    p += _rows("ShopBot", "PRSalpha", _inch(("48 x 48", (49, 49, 8)), ("96 x 48", (97, 49, 8)), ("96 x 60", (97, 61, 8))),
               **{**sb, "rapid": 1800 * IN, "feed": _ipm(600, 300), "upgrades": (changer, *PLANT_PACKS)})
    return p


def _mills() -> list[Preset]:
    p: list[Preset] = []
    # Tormach gives one figure for rapid and maximum feed
    t = {"controller": EXPORT, "post": "linuxcnc", "frame": "column", "holder": "R8", "reverse": True, "check": (), "note": _saved("PathPilot"),
         "upgrades": (Upgrade("Automatic tool changer (10 tools)", {"changer": 10}), *MILL_PACKS)}
    mx = {"rapid": 300 * IN, "feed": _ipm(300, 230), "holder": "BT30", "check": ("feed", "rpm")}
    p += _rows("Tormach", "PCNC 440", _inch(("Standard", (10, 6.25, 10))), **{**t, "rpm": (300, 10000), "rapid": 135 * IN, "feed": _ipm(135, 110)})
    p += _rows("Tormach", "PCNC 770", _inch(("Series 3", (14, 7.5, 13.25)), ("770M", (14, 7.5, 13.25)), ("770MX", (14, 7.5, 13.25), mx)),
               **{**t, "rpm": (175, 10000), "rapid": 135 * IN, "feed": _ipm(135, 110)})
    old = {"rpm": (100, 5140), "check": TFR + ("rpm",)}
    p += _rows("Tormach", "PCNC 1100", _inch(("Series 1 / 2", (18, 9.5, 16.25), old), ("Series 3", (18, 9.5, 16.25), old),
                                             ("1100M", (18, 11, 16.25)), ("1100MX", (18, 11, 16.25), {**mx, "rpm": (70, 10000)})),
               **{**t, "rpm": (100, 7500), "rapid": 110 * IN, "feed": _ipm(110, 90)})
    p += _rows("Tormach", "24R router", _inch(("Standard", (24, 36, 6))),
               **{**t, "frame": "gantry", "holder": "ER20", "reverse": False, "rpm": (8000, 24000), "rapid": 300 * IN, "feed": _ipm(300, 200),
                  "check": ALL, "upgrades": PLANT_PACKS})
    p += _rows("Tormach", "15L Slant-PRO lathe", _inch(("Standard", (5, 0, 12))), process="lathe", layout="lathe2", controller=EXPORT,
               post="linuxcnc", rpm=(180, 3500), reverse=True, rapid=250 * IN, feed=_ipm(250, 250), holder="", aux=("flood",), check=ALL,
               upgrades=(PROBE,), note=t["note"])

    h = {"controller": EXPORT, "post": "haas", "frame": "column", "holder": "CAT40", "reverse": True, "aux": ("flood",), "changer": 10,
         "feed": (12700, 12700, 12700), "check": ALL, "note": _saved("The Haas control"),
         "upgrades": (PROBE, Upgrade("Through-spindle coolant", adds=("cutting_fluid",)), MIST, ROTARY)}
    p += _rows("Haas", "Mini Mill", _inch(("Before 2023", (16, 12, 10), {"rpm": (0, 6000), "rapid": 600 * IN}),
                                          ("2023 and later", (16, 14, 15), {"rpm": (0, 8000), "rapid": 1200 * IN, "check": ("feed", "rapid")}),
                                          ("Mini Mill 2", (20, 16, 14), {"rpm": (0, 6000), "rapid": 1200 * IN, "check": ("feed",)})), **h)
    plain, plus = {"rpm": (0, 4000), "changer": 0, "rapid": 200 * IN}, {"rpm": (0, 6000), "rapid": 400 * IN}
    p += _rows("Haas", "Toolroom Mill", _inch(("TM-1", (30, 12, 16), plain), ("TM-1P", (30, 16, 16), plus), ("TM-2", (40, 16, 16), plain),
                                              ("TM-2P", (40, 16, 16), plus)), **{**h, "feed": (5080, 5080, 5080)})
    p += _rows("Haas", "VF series", _inch(("VF-1", (20, 16, 20)), ("VF-2", (30, 16, 20)), ("VF-3", (40, 20, 25)), ("VF-4", (50, 20, 25)),
                                          ("VF-2SS", (30, 16, 20), {"rpm": (0, 12000), "rapid": 1400 * IN, "changer": 30})),
               **{**h, "rpm": (0, 8100), "rapid": 1000 * IN, "changer": 20})
    p += _rows("Haas", "Lathe", _inch(("TL-1", (8, 0, 30), {"rpm": (0, 2000), "rapid": 450 * IN, "changer": 0}),
                                      ("ST-10", (7.9, 0, 14), {"rpm": (0, 6000), "rapid": 1200 * IN, "changer": 12})),
               **{**h, "process": "lathe", "layout": "lathe2", "holder": "", "upgrades": (PROBE,)})

    sh = {"controller": EXPORT, "post": "linuxcnc", "frame": "column", "rpm": (70, 2800), "holder": "Chuck 1-10", "homing": False,
          "spindle_controlled": False, "rapid": 30 * IN, "feed": _ipm(22, 22), "check": TFR, "note": _saved("LinuxCNC"),
          "upgrades": (HOMING, Upgrade("10000 rpm pulley set", {"rpm": (70, 10000)}, group="spindle"),
                       Upgrade("ER16 collet headstock", {"holder": "ER16"}), MIST, *SWAPS, ROTARY)}
    p += _rows("Sherline", "Mill", _inch(("5000", (8.65, 3, 6.25)), ("5400", (8.65, 5, 6.25)), ("2000", (8.65, 7, 6.25))), **sh)
    lathe = {"process": "lathe", "layout": "lathe2", "holder": "", "upgrades": (HOMING, TO_GRBLHAL)}
    p += _rows("Sherline", "Lathe", _inch(("4000", (4.25, 0, 8)), ("4400 long bed", (4.25, 0, 17))), **{**sh, **lathe})
    tg = {**sh, "rpm": (1000, 10600), "holder": "ER16", "rapid": 60 * IN, "feed": _ipm(50, 50), "check": ALL,
          "upgrades": (HOMING, VFD_800, MIST, *SWAPS, ROTARY)}
    p += _rows("Taig", "Micro Mill", _inch(("2018 (short table)", (9.5, 5.5, 6)), ("2019 (long table)", (12, 5.5, 6))), **tg)
    p += _rows("Taig", "Micro Lathe", _inch(("Standard", (1.75, 0, 9))), **{**tg, **lathe, "rpm": (500, 5000)})
    sg = {"controller": EXPORT, "post": "mach3", "frame": "column", "holder": "R8", "rapid": 1500, "feed": (1500, 1500, 1000), "homing": False,
          "check": ALL, "note": "Factory CNC versions and the common conversion kits. " + _saved("Mach3"),
          "upgrades": (HOMING, PROBE, FLOOD, MIST, *SWAPS, TO_LINUXCNC, ROTARY)}
    p += _rows("Sieg", "X2 / Super X2", [("Standard", (220, 100, 180))], **{**sg, "rpm": (100, 2500)})
    p += _rows("Sieg", "X3 / Super X3", [("Standard", (400, 145, 380))], **{**sg, "rpm": (100, 3000)})
    p += _rows("Sieg", "SX4", [("Standard", (480, 180, 400))], **{**sg, "rpm": (50, 2500)})
    bt = {"controller": EXPORT, "post": "linuxcnc", "frame": "moving_table", "probe": True, "rapid": 2540, "feed": (2540, 2540, 2540), "check": ALL,
          "note": "Runs from the Bantam Tools software: export the G-code and open it there."}
    p += _rows("Bantam Tools", "Desktop PCB Milling Machine", [("Othermill / PCB", (140, 114, 40))], **{**bt, "rpm": (8500, 26000)})
    p += _rows("Bantam Tools", "Desktop CNC Milling Machine", _inch(("Standard", (7, 9, 3.3))), **{**bt, "rpm": (10000, 28000)})
    p += _rows("Bantam Tools", "Explorer CNC Milling Machine", _inch(("Standard", (7, 4, 1.5))), **{**bt, "rpm": (8000, 25000)})
    return p


def _lasers() -> list[Preset]:
    p: list[Preset] = []
    by_hand = "Focus is set by hand on this machine; the 30 mm Z travel is nominal."
    ls = {"process": "laser", "post": "grbl_laser", "rpm": (0, 1000), "holder": "", "home": "min", "upgrades": LASER_PACKS, "check": TFR, "note": by_hand}

    def speed(value: float) -> dict:
        return {"rapid": value, "feed": (value, value, 600)}

    p += _rows("OpenBuilds", "ACRO (laser)", [("1010", (780, 780, 30)), ("1515", (1280, 1280, 30))], **{**ls, **speed(10000), "homing": False})
    p += _rows("xTool", "D1", [("Standard", (430, 400, 30))], **{**ls, **speed(24000), "homing": False})
    p += _rows("xTool", "D1 Pro", [("5 / 10 / 20 / 40 W", (430, 390, 30))],
               **{**ls, **speed(24000), "check": ("travel",), "upgrades": (_bed("Bed extension kit", 430, 930, 30), AIR, FUME)})
    closed = {**ls, **speed(36000), "controller": EXPORT_BEAM, "aux": ("fume",), "upgrades": (AIR,),
              "note": "Runs from its maker's software or LightBurn: export the G-code and open it there. " + by_hand}
    p += _rows("xTool", "S1", [("Standard", (498, 319, 30))], **closed)
    p += _rows("xTool", "P2", [("CO2 55 W", (600, 305, 30))], **{**closed, "aux": ("fume", "air_assist"), "upgrades": (), "check": ("travel",)})
    p += _rows("xTool", "M1", [("Standard", (385, 300, 30))], **{**closed, **speed(15000)})
    p += _rows("Ortur", "Laser Master 2", [("Standard", (400, 430, 30), {"homing": False}), ("Pro S2", (400, 400, 30))], **{**ls, **speed(10000)})
    p += _rows("Ortur", "Laser Master 3", [("Standard", (400, 400, 30))],
               **{**ls, **speed(20000), "check": (), "upgrades": (_bed("Bed extension kit", 400, 800, 30), AIR, FUME)})
    p += _rows("Atomstack", "Laser engraver", [("A5 / S10 / X20 Pro", (410, 400, 30))], **{**ls, **speed(10000), "homing": False})
    p += _rows("Sculpfun", "Laser engraver", [("S9", (410, 420, 30), {"homing": False}), ("S30 / S30 Pro", (410, 400, 30))], **{**ls, **speed(10000)})
    om = {**ls, **speed(24000), "controller": EXPORT_BEAM, "aux": ("air_assist", "fume"),
          "upgrades": (TO_GRBL_LASER, Upgrade("Motorized Z table", {"z": 150.0})),
          "note": "Its Ruida controller reads .rd files, not G-code: open the exported G-code in LightBurn to send it. " + by_hand}
    p += _rows("OMTech", "K40 desktop", [("40 W", (300, 200, 30))],
               **{**om, "aux": ("fume",), "upgrades": (TO_GRBL_LASER, AIR),
                  "note": "The stock M2 Nano board does not read G-code; a GRBL laser board does (tick the controller swap). " + by_hand})
    p += _rows("OMTech", "CO2 cabinet", [("50 / 60 W, 20 x 28 in", (700, 500, 30)), ("80 W, 24 x 35 in", (900, 600, 30)),
                                         ("100 / 130 W, 35 x 50 in", (1300, 900, 30))], **om)
    return p


def _boards() -> list[Preset]:
    """Control boards: the electrical and firmware side is known, the machine is the owner's to enter."""
    nothing = (0.0, 0.0, 0.0)
    common = {"enter": ALL, "check": (), "rapid": 0.0, "feed": nothing, "rpm": (0, 0), "holder": "", "homing": False,
              "upgrades": (HOMING, PROBE, VFD_800, VFD_1500, VFD_2200, TRIM_ROUTER, LASER_HEAD, AIR, MIST, FLOOD, DUST, ROTARY)}
    files = _saved("The controller") + " "
    boards = (
        ("Arduino Uno + CNC Shield v3", "GRBL", "grbl", "GRBL 1.1, 3 axes. Spindle PWM is on the Z+ pin (D11), the Z limit on SpnEn (D12), "
         "the X and Y limits on X+ and Y+, the probe on A5 and coolant (M8) on A3."),
        ("Arduino Mega + RAMPS 1.4", "GRBL", "grbl", "grbl-Mega-5X firmware (GRBL protocol). Spindle and coolant use the D8 / D9 / D10 MOSFET outputs."),
        ("MKS DLC32", "FluidNC", "grbl", "ESP32 board with a laser (TTL) output. Its factory firmware is a GRBL variant; FluidNC also runs on it."),
        ("BTT SKR (grblHAL)", "grblHAL", "grbl", "32-bit board. Output and probe pins depend on the board map the firmware was built with."),
        ("BTT Octopus (grblHAL)", "grblHAL", "grbl", "32-bit board with 8 driver slots: enough for a rotary axis and a squared gantry."),
        ("OpenBuilds BlackBox X32", "grblHAL", "grbl", "Plug-in terminals for limits, probe, coolant, spindle (PWM or 0-10 V) and laser."),
        ("Spark Concepts xPRO v5", "FluidNC", "grbl", "ESP32 board with up to 4 motors, RS-485 spindle control, probe, coolant and limit inputs."),
        ("FluidNC / generic ESP32", "FluidNC", "grbl", "Every pin is set in the board's config.yaml."),
        ("grblHAL (Teensy 4.1, Pico and others)", "grblHAL", "grbl", "Pins depend on the breakout board and the firmware build."),
        ("Mesa 7i76e (LinuxCNC)", EXPORT, "linuxcnc", files + "5 step/dir axes, 32 inputs, 16 outputs, 0-10 V spindle."),
        ("Mesa 7i96 / 7i96S (LinuxCNC)", EXPORT, "linuxcnc", files + "5 step/dir axes, 11 inputs, 6 outputs."),
        ("Warp9 SmoothStepper (Mach3 / Mach4)", EXPORT, "mach3", files + "Ethernet or USB, three parallel-port style connectors."),
        ("Mach3 / Mach4 USB breakout board", EXPORT, "mach3", files + "Usually 4 axes, 4 inputs and a 0-10 V spindle output."),
        ("Mach3 parallel port breakout board", EXPORT, "mach3", files + "Usually step/dir on pins 2-9 and inputs on pins 10-13 and 15."),
    )
    out = []
    for model, controller, post, note in boards:
        laser = {"process": "laser", "post": "grbl_laser" if post == "grbl" else post, "upgrades": LASER_PACKS, "rpm": (0, 1000),
                 "enter": TFR}
        out += _rows(BOARDS, model, [("Router / mill", nothing), ("Laser", nothing, laser)],
                     **{**common, "controller": controller, "post": post, "note": note})
    return out


PRESETS: tuple[Preset, ...] = tuple(_routers() + _mills() + _lasers() + _boards())
