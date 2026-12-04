"""Reproduce the tiled extracted model and pilot optimizer comparisons."""

import argparse
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

import klayout.db as kdb
import numpy as np
from scipy import __version__ as scipy_version

from research003.solver import Backend
from research004.benchmark import archive, json_text

from .compare import PROBE_BUDGET, WORKLOADS, compare, prepare
from .extract import build_system, cut_capacity, extract, solve
from .fixture import (ALLOCATION, CAPACITY_SCALE, DIE, GRID, LIMIT_V, PINS, PROFILE, VIA_AMP, VIA_OHMS,
                      Option, materialize)
from .reference import rail_oracle, spice_reference


ROOT = Path(__file__).parent


def eco_trace(directory):
    """Apply width-only edits to a circuit re-extracted after every geometry edit."""
    designs = (
        (Option(8, 12), Option(12, 12)),
        (Option(12, 12), Option(12, 28)),
        (Option(16, 12), Option(16, 28)),
        (Option(12, 28), Option(16, 28)),
    )
    path = directory / "eco.gds"
    loads = tuple(Fraction(x) for x in WORKLOADS["parallel-recovery"])
    rows = []
    baseline = None

    def signature(circuit):
        return circuit.nodes, tuple((b.a, b.b) for b in circuit.branches), circuit.ports

    for design in designs:
        manifest, _ = materialize(path, design)
        circuit = extract(path, manifest)
        system, g = build_system(circuit, loads)
        if baseline is None:
            baseline = circuit
            warm = Backend(system, "cholmod_update")
        if signature(circuit) != signature(baseline):
            raise RuntimeError("Cannot reuse a factor across different extracted connectivity")
        updated = warm.propose(g)
        reference = Backend(system, "superlu").propose(g)
        if (np.max(np.abs(updated.voltage-reference.voltage)) > 1e-11
                or np.max(np.abs(updated.current-reference.current)) > 1e-11):
            raise RuntimeError("Incremental width edit disagrees with a fresh solution")
        warm.commit(updated)
        rows.append({"design": design, "path": updated.diagnostics["path"], "updates": updated.updates})
    return rows


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        start = perf_counter()
        candidates, responses, _ = prepare(path)
        setup_seconds = perf_counter() - start
        results, elapsed = compare(candidates, responses)
        eco = eco_trace(path)
        layouts = {}
        evidence = {}
        sample = {"recovery": (results["parallel-recovery"]["exhaustive_reference"]["design"], False),
                  "mandatory-transfer": ((Option(16, 28), Option(16, 28)), True)}
        for name, (design, transfer) in sample.items():
            filename = name + ".gds"
            gds = path / filename
            manifest, geometry = materialize(gds, design, transfer=transfer)
            circuit = extract(gds, manifest)
            load = Fraction("0.0015")
            state, voltage, utilization = solve(circuit, [load])
            expected = 1 - sum(rail_oracle(opt, load, transfer)[0] for opt in design)
            if (abs(spice_reference(design, load, transfer) - voltage[0]) > 1e-11
                    or abs(float(expected) - voltage[0]) > 1e-11):
                raise RuntimeError("Archived geometry disagrees with independent circuit oracle")
            data = gds.read_bytes()
            evidence[name] = {"design": design, "file": filename, "sha256": sha256(data).hexdigest(),
                              "gds_mapping": manifest, "geometry": geometry, "extracted_circuit": circuit,
                              "cut_capacity_a": {r: cut_capacity(circuit, r) for r in ("VDD", "VSS")},
                              "load_a": load, "delivered_v": round(float(voltage[0]), 10),
                              "utilization": round(float(utilization[0]), 10),
                              "signed_branch_currents_a": [round(float(i), 12) for i in state.current[:, 0]]}
            layouts[filename] = data
    report = {"schema_version": 1, "model_version": "two-tile-rectangular-extraction-v1",
              "klayout": kdb.__version__, "scipy": scipy_version,
              "profile": PROFILE.data["id"], "profile_sha256": PROFILE.digest, "die": DIE, "grid": GRID,
              "pins": PINS, "ip_allocation": ALLOCATION, "via_electrical_assumptions":
              {"source": "synthetic fixture only", "ohms_per_cut": VIA_OHMS, "amp_per_cut": VIA_AMP},
              "capacity_fraction": CAPACITY_SCALE, "limit_v": LIMIT_V, "catalogue_designs": len(candidates),
              "heuristic_probe_budget": PROBE_BUDGET, "loads_a": WORKLOADS, "pilot": results,
              "incremental_width_edits": eco, "physical_evidence": evidence}
    (out / "results.json").write_text(json_text(report))
    (out / "timings.json").write_text(json_text({
        "units": "seconds", "shared_catalog_setup": setup_seconds, "method_search": elapsed,
        "host": platform.platform(), "python": platform.python_version(),
        "scope": "one cold setup and one search run per case; reproduction checks excluded from method timings",
    }))
    layouts["manifest.json"] = json_text({"pins": PINS, "profile": PROFILE.data["id"], "layouts": evidence}).encode()
    archive(out / "research004b-layouts.zip", layouts)
    base = ROOT.parent
    source_files = [*ROOT.glob("*.py"), ROOT / "PROTOCOL.md"]
    source_files += [base / "research003" / name for name in ("__init__.py", "solver.py", "tiles.py", "requirements.txt")]
    source_files += [base / "research004" / name for name in ("__init__.py", "catalog.py", "klayout_check.py",
                                                             "synthesis.py", "benchmark.py", "requirements.txt",
                                                             "explicit-caps-v1.json", "freepdk45-r173-rectangles-v1.json")]
    files = {str(file.relative_to(base)): file.read_bytes() for file in source_files}
    for name in ("results.json", "research004b-layouts.zip"):
        files[f"research004b/{name}"] = (out / name).read_bytes()
    archive(out / "research004b-source.zip", files)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    run(args.output)
    if args.check:
        if (args.output / "results.json").read_bytes() != (ROOT / "results.json").read_bytes():
            raise SystemExit("Published 004B results differ")
        for name in ("research004b-layouts.zip", "research004b-source.zip"):
            with ZipFile(args.output / name) as rebuilt, ZipFile(ROOT / name) as published:
                if rebuilt.namelist() != published.namelist():
                    raise SystemExit(f"Archive entry mismatch: {name}")
                for item in rebuilt.namelist():
                    # The layout archive is separately compared uncompressed above.
                    if item == "research004b/research004b-layouts.zip":
                        if published.read(item) != (ROOT / "research004b-layouts.zip").read_bytes():
                            raise SystemExit("Published package embeds different layout evidence")
                    elif rebuilt.read(item) != published.read(item):
                        raise SystemExit(f"Archive content mismatch: {item}")


if __name__ == "__main__":
    main()
