"""Analytical and optional ngspice oracles for the known fixture geometry."""

from fractions import Fraction
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .fixture import CAPACITY_SCALE, LEFT, PROFILE, RAILS, RIGHT, VIA_AMP, VIA_LEFT, VIA_OHMS, VIA_RIGHT


def rail_oracle(option, load, transfer=False):
    """Solve the independent series/parallel circuit analytically in exact arithmetic."""
    r1 = Fraction(PROFILE.rule("M1", "sheet_resistance_ohms")) / option.m1
    r2 = Fraction(PROFILE.rule("M2", "sheet_resistance_ohms"))
    c1 = CAPACITY_SCALE * Fraction(PROFILE.rule("M1", "metal_current_a_per_dbu")) * option.m1
    if not option.m2:
        return load * (RIGHT - LEFT) * r1, abs(load) / c1, Fraction(0)
    upstream = (VIA_LEFT - LEFT + RIGHT - VIA_RIGHT) * r1
    middle = (VIA_RIGHT - VIA_LEFT) * r1
    bypass = (VIA_RIGHT - VIA_LEFT) * r2 / option.m2 + 2 * VIA_OHMS
    r_mid = bypass if transfer else 1 / (1 / middle + 1 / bypass)
    via_current = load * r_mid / bypass
    c2 = Fraction(PROFILE.rule("M2", "metal_current_a_per_dbu")) * option.m2
    util = max(abs(load) / c1, abs(via_current) / (CAPACITY_SCALE * min(c2, VIA_AMP)))
    return load * (upstream + r_mid), util, via_current


def spice_reference(design, load, transfer=False):
    """Build the reference deck from the fixture, independent of the GDS extractor."""
    lines = ["Research 004B independent circuit", "VDD s0 0 1", "VSS s1 0 0"]
    for i, rail in enumerate(RAILS):
        opt = design[i]
        r = Fraction(PROFILE.rule("M1", "sheet_resistance_ohms")) / opt.m1
        if not opt.m2:
            lines.append(f"Rmain{i} s{i} l{i} {float((RIGHT-LEFT)*r):.17g}")
            continue
        lines += [f"Rleft{i} s{i} a{i} {float((VIA_LEFT-LEFT)*r):.17g}",
                  f"Rright{i} b{i} l{i} {float((RIGHT-VIA_RIGHT)*r):.17g}",
                  f"Rviaa{i} a{i} p{i} {float(VIA_OHMS):.17g}",
                  f"Rviab{i} q{i} b{i} {float(VIA_OHMS):.17g}"]
        if not transfer:
            lines.append(f"Rmain{i} a{i} b{i} {float((VIA_RIGHT-VIA_LEFT)*r):.17g}")
        r2 = Fraction(PROFILE.rule("M2", "sheet_resistance_ohms")) / opt.m2
        lines.append(f"Rbypass{i} p{i} q{i} {float((VIA_RIGHT-VIA_LEFT)*r2):.17g}")
    lines += [f"Iload l0 l1 DC {float(load):.17g}", ".control", "set numdgt=16", "set wr_singlescale",
              "op", "wrdata result.dat v(l0) v(l1)", "quit", ".endc", ".end"]
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "reference.cir").write_text("\n".join(lines)+"\n")
        subprocess.run(["ngspice", "-b", "reference.cir"], cwd=path, check=True, capture_output=True, timeout=30)
        _, supply, return_ = [float(t) for t in (path / "result.dat").read_text().split()]
    return supply - return_
