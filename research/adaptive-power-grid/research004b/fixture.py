"""A bounded two-tile, two-rail physical menu using the 004A synthetic profile."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import product

from research003.tiles import Box as TileBox
from research003.tiles import Grid, Instance, Pin, Template, Terminal, Transform, verify_templates
from research004.catalog import Box, Metal, TechnologyProfile, ViaArray, verify
from research004.klayout_check import export_gds, inspect


PROFILE = TechnologyProfile.load("explicit-caps-v1")
DIE = Box(0, 0, 7104, 3552)
GRID = Grid(TileBox(**vars(DIE)), str(PROFILE.dbu_nm / 1000), PROFILE.grid, (0, 0))
RAILS = {"VDD": 804, "VSS": 1044}
LEFT, RIGHT = 72, 6984
VIA_LEFT, VIA_RIGHT = 240, 6816
# Independent test parameters. No characterized values are supplied for these vias.
VIA_OHMS = Fraction("0.8")
VIA_AMP = Fraction("0.0012")
LIMIT_V = Fraction("0.94")
CAPACITY_SCALE = Fraction("0.95")


@dataclass(frozen=True, order=True)
class Option:
    m1: int
    m2: int


def pin_box(x, y):
    return TileBox(x - 4, y - 2, x + 4, y + 2)


SOURCE_PINS = tuple(Pin(f"source.{rail}", rail, "M1", pin_box(LEFT, y)) for rail, y in RAILS.items())
MASTER = Instance("load", TileBox(0, 0, 208, 400),
                  tuple(Pin(f"load.{rail}", rail, "M1", pin_box(108, y - 724)) for rail, y in RAILS.items()),
                  Transform("R0", 6876, 724), halo=8)
ALLOCATION, = GRID.allocate((MASTER,))
PINS = SOURCE_PINS + ALLOCATION.pins


def options():
    # Keep a deliberately small catalog while sampling narrow and wide bypasses.
    return tuple(Option(m1, m2) for m1, m2 in product(PROFILE.widths("M1"),
                                                    (0, min(PROFILE.widths("M2")), max(PROFILE.widths("M2")))))


def geometry(design, *, transfer=False):
    """Emit contiguous rectangular tile fragments; optionally require two layer transfers."""
    metals, cuts, seam = [], [], []
    for (rail, y), option in zip(RAILS.items(), design, strict=True):
        if option not in options():
            raise ValueError("Option outside the shared catalog")
        if transfer and not option.m2:
            raise ValueError("A mandatory transfer needs an M2 route")
        m1_intervals = ((48, VIA_LEFT + 24), (VIA_RIGHT - 24, 7020)) if transfer else ((48, 7020),)
        stripes = [("M1", option.m1, a, b) for a, b in m1_intervals]
        if option.m2:
            stripes.append(("M2", option.m2, VIA_LEFT - 24, VIA_RIGHT + 24))
            size = PROFILE.via("V1", "cut_size_dbu")
            cuts.extend(ViaArray(rail, "V1", x - size // 2, y - size // 2, 1, 1)
                        for x in (VIA_LEFT, VIA_RIGHT))
        for layer, width, left, right in stripes:
            if (y - PROFILE.rule(layer, "track_phase_dbu")) % PROFILE.rule(layer, "track_pitch_dbu"):
                raise ValueError("Route off the configured track lattice")
            low, high = y - width // 2, y + width // 2
            if left < GRID.pitch < right:
                seam.append(Terminal(y, layer, rail, width))
                metals.extend((Metal(rail, layer, Box(left, low, GRID.pitch, high)),
                               Metal(rail, layer, Box(GRID.pitch, low, right, high))))
            else:
                metals.append(Metal(rail, layer, Box(left, low, right, high)))
    match = tuple(seam)
    verify_templates(GRID, {(0, 0): Template(east=match), (1, 0): Template(west=match)}, set(PROFILE.data["layers"]))
    return tuple(metals), tuple(cuts)


def materialize(path, design, **kwargs):
    metals, cuts = geometry(design, **kwargs)
    declared = verify(PROFILE, DIE, metals, cuts)
    if declared["violations"]:
        raise ValueError(f"Geometry failed declared rules: {declared['violations']}")
    manifest = export_gds(path, PROFILE, DIE, metals, cuts)
    readback = inspect(path, manifest, PROFILE)
    if readback != declared:
        raise ValueError(f"Declared and independently checked geometry differ: {readback}")
    return manifest, readback
