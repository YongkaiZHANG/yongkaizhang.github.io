"""Reproduce Research 004, including independent GDS readback and stable artifacts."""

import argparse
from dataclasses import asdict, is_dataclass
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .catalog import Box, Metal, ROOT, TechnologyProfile, ViaArray, verify
from .klayout_check import VERSION, export_gds, inspect
from .synthesis import MIN_VOLTAGE, fixtures, fragments, synthesize


def json_text(data):
    def encode(item):
        if isinstance(item, Fraction):
            return float(item)
        if is_dataclass(item):
            return asdict(item)
        raise TypeError(type(item).__name__)
    return json.dumps(data, default=encode, indent=2, sort_keys=True, allow_nan=False) + "\n"


def archive(path, files):
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as out:
        for name, content in sorted(files.items()):
            entry = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            out.writestr(entry, content, compress_type=ZIP_DEFLATED, compresslevel=9)


def check_gds(destination, name, profile, boundary, pieces, vias=(), obstacles=()):
    if len({m.net for m in pieces}) == 0:
        raise ValueError("Reference check expects geometry")
    path = destination / (name + ".gds")
    manifest = export_gds(path, profile, boundary, pieces, vias, obstacles)
    verification = inspect(path, manifest, profile)
    if verification["violations"] or verification != verify(profile, boundary, pieces, vias, obstacles):
        raise RuntimeError(f"{name} KLayout/reference disagreement {verification}")
    return {"gds_sha256": sha256(path.read_bytes()).hexdigest(), "manifest": manifest, **verification}


def run(destination, repeats):
    destination.mkdir(parents=True, exist_ok=True)
    geometry_dir = destination / "geometry"
    geometry_dir.mkdir(exist_ok=True)
    cases = {}
    geometry_checks = {}
    timings = {}
    sensitivity = {}
    for fixture in fixtures():
        result, first = synthesize(fixture)
        sample = [first]
        for _ in range(repeats - 1):
            repeated, elapsed = synthesize(fixture)
            if result != repeated:
                raise RuntimeError(f"Non-deterministic science for {fixture.name}")
            sample.append(elapsed)
        timings[fixture.name] = {"samples_s": sample, "median_s": median(sample)}
        cases[fixture.name] = {"fixture": fixture, **result}
        if winner := result["topology"]["winner"]:
            guarded, _ = synthesize(fixture, tuple(Fraction(x) for x in ("0", "0.01", "0.05", "0.10")))
            sensitivity[fixture.name] = guarded["current_guardband"]
            profile = TechnologyProfile.load(fixture.profile_id)
            metal = tuple(fragments(winner["assignment"], fixture))
            readback = check_gds(geometry_dir, fixture.name, profile, fixture.boundary, metal,
                                 obstacles=fixture.obstacles)
            if readback["union_area_dbu2"] * (profile.dbu_nm / 1000)**2 != winner["union_area_um2"]:
                raise RuntimeError("Export changes the reported metal area")
            geometry_checks[fixture.name] = readback
    for public in (False, True):
        fixture = fixtures()[-1 if public else 0]
        profile = TechnologyProfile.load(fixture.profile_id)
        if public:
            metals = [Metal("D0.VDD", layer, Box(0, 80, 460, 144)) for layer in ("M1", "M2")]
            via = ViaArray("D0.VDD", "V1", 100, 88, 1, 1)
        else:
            metals = [Metal("D0.VDD", "M1", Box(0, 20, 200, 36)), Metal("D0.VDD", "M2", Box(0, 18, 200, 42))]
            via = ViaArray("D0.VDD", "V1", 20, 22, 1, 2)
        geometry_checks[profile.data["id"] + "-via"] = check_gds(
            geometry_dir, profile.data["id"] + "-via", profile, fixture.boundary, tuple(metals), [via])
    report = {"schema_version": 1, "model_version": "rectangular-paired-rail-v1", "klayout": VERSION,
              "minimum_delivered_v": MIN_VOLTAGE, "cases": cases, "gds_checks": geometry_checks,
              "current_guardband": sensitivity,
              "numeric_encoding": "constraints and enumeration use exact rationals; JSON reports decimal floats"}
    (destination / "results.json").write_text(json_text(report))
    (destination / "timings.json").write_text(json_text(
        {"scope": "Catalog construction and enumeration only; excludes KLayout and serialization",
         "python": platform.python_version(), "machine": platform.machine(), "platform": platform.platform(),
         "samples": timings}))
    files = {path.name: path.read_bytes() for path in geometry_dir.glob("*.gds")
             if path.stem in geometry_checks}
    files["manifest.json"] = json_text(geometry_checks).encode()
    archive(destination / "research004-layouts.zip", files)
    source_files = [*ROOT.glob("*.py"), *ROOT.glob("*-v1.json"), ROOT / "PROTOCOL.md", ROOT / "requirements.txt"]
    source_files += [destination / name for name in ("results.json", "research004-layouts.zip")]
    archive(destination / "research004-source.zip",
            {f"research004/{path.name}": path.read_bytes() for path in source_files})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--check", action="store_true", help="Compare deterministic results and GDS archive to publication")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    run(args.output, args.repeats)
    if args.check:
        if (args.output / "results.json").read_bytes() != (ROOT / "results.json").read_bytes():
            raise SystemExit("Published results differ from regenerated evidence")
        for name in ("research004-layouts.zip", "research004-source.zip"):
            with ZipFile(args.output / name) as rebuilt, ZipFile(ROOT / name) as public:
                if rebuilt.namelist() != public.namelist():
                    raise SystemExit(f"Unexpected archive entries in {name}")
                for member in rebuilt.namelist():
                    if member == "research004/research004-layouts.zip":
                        # The referenced GDS archive is checked directly above,
                        # and ZIP streams can differ across zlib versions.
                        if public.read(member) != (ROOT / "research004-layouts.zip").read_bytes():
                            raise SystemExit("Source archive embeds different GDS evidence")
                    elif rebuilt.read(member) != public.read(member):
                        raise SystemExit(f"Published archive differs at {member}")


if __name__ == "__main__":
    main()
