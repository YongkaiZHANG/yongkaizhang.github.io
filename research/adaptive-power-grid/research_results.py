"""Generate verified browser evidence for the published 004A and 004B results."""

import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

from research004.benchmark import archive, json_text
from research004.catalog import TechnologyProfile
from research004.klayout_check import export_gds, inspect, read_rectangles
from research004.synthesis import Strap, electrical, fixtures, fragments
from research004b.extract import extract, pass_limits, solve
from research004b.fixture import CAPACITY_SCALE, LIMIT_V, PROFILE, Option, materialize
from research004b.reference import rail_oracle

ROOT = Path(__file__).parent

A_EXPLANATIONS = {
    "parallel-recovery": "One strap per rail is capped at 8 mA. At 12 mA, two legally spaced straps recover capacity.",
    "finite-catalog-infeasible": "Demand is 18 mA. Even optimistically assigning both eligible maximum-width tracks gives at most 16 mA per rail.",
    "narrow-corridor": "The keepout reduces the available width on one supply track. Two narrower straps still meet the 11 mA workload.",
    "competing-domains": "Each domain needs two supply tracks at peak, while both domains share only three. Independent rail bounds cannot certify joint feasibility.",
    "freepdk45-rectangles": "The layout satisfies the declared public geometry subset at 16 mA using a synthetic current proxy. A single legal strap cannot carry that workload.",
}
B_EXPLANATIONS = {
    "width-and-topology": "Both M1-only and bypass layouts can satisfy the full workload. The exact catalog optimum uses less metal than the uniform baseline.",
    "parallel-recovery": "Every M1-only design misses the delivered-voltage requirement at 1.5 mA. The M2 bypass and its via cuts supply a lower-resistance path.",
    "voltage-infeasible": "All 81 extracted designs fail the full workload. Continuation reached 75% of peak demand, which does not qualify as a feasible final design.",
    "capacity-infeasible": "The 8 mA peak is above the optimistic 7.6 mA per-rail source/load cut bound across the entire catalog.",
    "mandatory-transfer": "This physical-connectivity reference needs M2 and both via contacts on each rail. It exceeds the derated via capacity and misses the voltage limit at 1.5 mA.",
}
B_METHODS = {
    "uniform": "Uniform",
    "projected_adjoint": "Projected adjoint",
    "dcfo_direct": "DCFO direct",
    "dcfo_continuation": "DCFO continuation",
    "highs_option_milp": "HiGHS option MILP",
    "exhaustive_reference": "Exhaustive reference",
}
A_METHODS = {"width_only": "Width only", "topology": "Parallel topology"}


def published(study, filename):
    return json.loads((ROOT / study / filename).read_text())


def as_box(box):
    return [box.left, box.bottom, box.right, box.top]


def scene(path, manifest, profile, evidence):
    boundary, geometry = read_rectangles(path, manifest, profile)
    data = path.read_bytes()
    digest = sha256(data).hexdigest()
    filename = digest[:16] + ".gds"
    evidence[filename] = data
    return {"gds": filename, "sha256": digest, "profile": profile.data["id"], "dbu_nm": profile.dbu_nm,
            "boundary": as_box(boundary),
            "rectangles": [{"layer": entry["layer"], "net": entry["net"], "role": entry["type"], "box": as_box(box)}
                           for entry, boxes in geometry for box in boxes], "manifest": manifest}


def a_method(path, fixture, assignment, derating, layouts, evidence):
    profile = TechnologyProfile.load(fixture.profile_id)
    straps = tuple(Strap(next(t for t in fixture.tracks if (t.y, t.layer) ==
                             (row["track"]["y"], row["track"]["layer"])), row["net"], row["width"])
                   for row in assignment)
    metal = tuple(fragments(straps, fixture))
    manifest = export_gds(path, profile, fixture.boundary, metal, obstacles=fixture.obstacles)
    geometry = inspect(path, manifest, profile)
    if geometry["violations"]:
        raise RuntimeError(f"Presentation geometry fails KLayout: {geometry}")
    layout = scene(path, manifest, profile, evidence)
    nodes, edges = [], []
    for strap in straps:
        t = strap.track
        key = f"{strap.net}/{t.layer}/{t.y}"
        edges.append({"a": len(nodes), "b": len(nodes) + 1, "layer": t.layer, "key": key,
                      "capacity_ma": 1000 * strap.width * Fraction(profile.rule(t.layer, "metal_current_a_per_dbu")) *
                      (1 - Fraction(str(derating)))})
        nodes.extend({"x": x, "y": t.y, "layer": t.layer, "name": f"{strap.net} {kind}"}
                     for x, kind in ((fixture.boundary.x0, "source"), (fixture.boundary.x1, "load")))
    layout.update(nodes=nodes, edges=edges, seams=list(range(fixture.boundary.x0 + fixture.tile_width,
                                                            fixture.boundary.x1, fixture.tile_width)))
    # Capacities are scenario/model properties; guardbands can reuse the same GDS geometry.
    key = layout["gds"].removesuffix(".gds") + f"-{derating:g}"
    layouts[key] = layout
    state = electrical(profile, fixture, straps)
    observations = {}
    for case, results in state["voltages"].items():
        voltage, current = [], []
        for strap, edge in zip(straps, edges, strict=True):
            domain, rail = strap.net.split(".")
            is_supply = rail == "VDD"
            voltage.extend((1 if is_supply else 0, results[domain]["vdd_v" if is_supply else "vss_v"]))
            current.append(1000 * state["currents"][case][edge["key"]]["signed_a"])
        observations[case] = {"voltage": voltage, "current_ma": current,
                              "delivered_v": min(x["delivered_v"] for x in results.values())}
    return key, observations


def build_a(path, layouts, evidence):
    report = published("research004", "results.json")
    timing = published("research004", "timings.json")
    cases = []
    for fixture in fixtures():
        ref = report["cases"][fixture.name]
        methods = []
        for ident, label in A_METHODS.items():
            winner = ref[ident]["winner"]
            row = {"id": ident, "label": label, "status": "feasible" if winner else "infeasible",
                   "area": None, "margin_mv": None, "runtime_ms": None, "probes": None,
                   "assignments": ref[ident]["counts"]["enumerated"]}
            if winner:
                key, events = a_method(path, fixture, winner["assignment"], 0, layouts, evidence)
                row.update(layout=key, observations=events, area=winner["union_area_um2"],
                           margin_mv=winner["worst_margin_v"] * 1000)
            methods.append(row)
        guards = []
        for item in report["current_guardband"].get(fixture.name, []):
            guards.append({"derating": item["capacity_derating"], "fixed_utilization": item["nominal_derated_utilization"],
                           "feasible_count": item["topology_feasible"], "area": item["reoptimized_area_um2"]})
            if item["capacity_derating"] and item["reoptimized_assignment"]:
                derating = item["capacity_derating"]
                key, events = a_method(path, fixture, item["reoptimized_assignment"], derating, layouts, evidence)
                methods.append({"id": f"guard-{derating:g}", "label": f"Reoptimized at {derating:.0%}",
                                "status": "feasible", "layout": key, "observations": events,
                                "area": item["reoptimized_area_um2"], "runtime_ms": None, "probes": None,
                                "margin_mv": round((min(x["delivered_v"] for x in events.values()) - Fraction(".94"))*1000, 8)})
        cases.append({"id": fixture.name, "explanation": A_EXPLANATIONS[fixture.name],
                      "scenarios": {k: " / ".join(str(x) for x in v) + " mA" for k, v in fixture.workloads_ma.items()},
                      "methods": methods, "guardband": guards,
                      "shared_runtime_ms": timing["samples"][fixture.name]["median_s"] * 1000})
    return {"study": "004A", "cases": cases, "layouts": layouts,
            "note": "The 004A voltage markers show ideal source and load terminals. Currents use the exact strap model. No electrically active vias were modeled.",
            "time_note": "Median of five shared catalog and enumeration runs. This experiment did not record per-method time or solver probes."}


def exact_network(circuit, load):
    """Solve the small extracted circuit in rational arithmetic for stable display values."""
    fixed = {circuit.ports["source.VDD"]: Fraction(1), circuit.ports["source.VSS"]: Fraction(0)}
    free = [node for node in circuit.nodes if node not in fixed]
    index = {node: i for i, node in enumerate(free)}
    size = len(free)
    augmented = [[Fraction(0) for _ in range(size + 1)] for _ in free]
    augmented[index[circuit.ports["load.VDD"]]][-1] = -load
    augmented[index[circuit.ports["load.VSS"]]][-1] = load
    for branch in circuit.branches:
        conductance = 1 / branch.ohms
        for a, b in ((branch.a, branch.b), (branch.b, branch.a)):
            if a in fixed:
                continue
            row = augmented[index[a]]
            row[index[a]] += conductance
            if b in fixed:
                row[-1] += conductance * fixed[b]
            else:
                row[index[b]] -= conductance
    for i, row in enumerate(augmented):
        pivot = row[i]
        if pivot <= 0:
            raise ValueError("Exact grounded system must have positive elimination pivots")
        row[:] = [v / pivot for v in row]
        for j, other in enumerate(augmented):
            if j != i and (factor := other[i]):
                other[:] = [x - factor * y for x, y in zip(other, row, strict=True)]
    volts = {**fixed, **{node: augmented[i][-1] for node, i in index.items()}}
    current = [(volts[branch.a] - volts[branch.b]) / branch.ohms for branch in circuit.branches]
    return [volts[node] for node in circuit.nodes], current


def b_method(path, design, loads, transfer, layouts, evidence):
    manifest, _ = materialize(path, design, transfer=transfer)
    layout = scene(path, manifest, PROFILE, evidence)
    circuit = extract(path, manifest)
    indexes = {node: i for i, node in enumerate(circuit.nodes)}
    names = {node: name for name, node in circuit.ports.items()}
    layout.update(nodes=[dict(x=n.x, y=n.y, layer=n.layer, name=names.get(n, f"{n.layer} node {i+1}"))
                         for i, n in enumerate(circuit.nodes)],
                  edges=[dict(a=indexes[b.a], b=indexes[b.b], layer=b.layer,
                              capacity_ma=b.capacity_a * CAPACITY_SCALE * 1000) for b in circuit.branches], seams=[3552])
    key = layout["gds"].removesuffix(".gds")
    layouts[key] = layout
    state, _, _ = solve(circuit, loads.values())
    fresh, voltage, utilization = solve(circuit, loads.values(), "superlu")
    if (np.max(np.abs(fresh.voltage - state.voltage)) > 1e-11
            or np.max(np.abs(fresh.current - state.current)) > 1e-11):
        raise RuntimeError("Display field differs between independent sparse backends")
    observations = {}
    exact_voltage, exact_utilization = [], []
    for index, (tag, load) in enumerate(loads.items()):
        node_v, branch_i = exact_network(circuit, load)
        load_v = node_v[indexes[circuit.ports["load.VDD"]]] - node_v[indexes[circuit.ports["load.VSS"]]]
        ratio = max(abs(i) / (b.capacity_a * CAPACITY_SCALE) for i, b in zip(branch_i, circuit.branches, strict=True))
        sides = [rail_oracle(option, load, transfer) for option in design]
        if (load_v != 1 - sum(r[0] for r in sides) or ratio != max(r[1] for r in sides)
                or abs(voltage[index] - float(load_v)) > 1e-11
                or abs(utilization[index] - float(ratio)) > 1e-11
                or np.max(np.abs(state.voltage[:, index] - np.asarray(node_v, dtype=float))) > 1e-11
                or np.max(np.abs(state.current[:, index] - np.asarray(branch_i, dtype=float))) > 1e-11):
            raise RuntimeError("Browser evidence differs from exact circuit reference")
        exact_voltage.append(load_v)
        exact_utilization.append(ratio)
        observations[tag] = {"voltage": [round(v, 12) for v in node_v],
                             "current_ma": [round(i * 1000, 12) for i in branch_i],
                             "delivered_v": round(load_v, 12)}
    return key, observations, exact_voltage, exact_utilization, max(exact_utilization) * CAPACITY_SCALE


def build_b(path, layouts, evidence):
    report = published("research004b", "results.json")
    runtime = published("research004b", "timings.json")
    cases = []
    for name in (*report["loads_a"], "mandatory-transfer"):
        transfer = name == "mandatory-transfer"
        raw = report["loads_a"].get(name, ("0.0015",))
        tags = ("Low", "Nominal", "Peak") if len(raw) == 3 else ("Peak",)
        loads = {t: Fraction(x) for t, x in zip(tags, raw, strict=True)}
        methods = []
        raw_methods = ({"mandatory": {"status": "infeasible", "design": report["physical_evidence"][name]["design"]}}
                       if transfer else report["pilot"][name])
        guards = []
        for ident, entry in raw_methods.items():
            row = {"id": ident, "label": B_METHODS.get(ident, "Mandatory M2 transfer"), "status": entry["status"],
                   "area": entry.get("area_um2"), "margin_mv": None, "probes": entry.get("solver_probes"),
                   "runtime_ms": None if transfer else runtime["method_search"][name][ident] * 1000,
                   "alpha_reached": entry.get("alpha_reached")}
            if "design" in entry:
                design = tuple(Option(**d) for d in entry["design"])
                key, events, voltage, utilization, nominal_utilization = b_method(path, design, loads, transfer,
                                                                                 layouts, evidence)
                if pass_limits(voltage, utilization) != (entry["status"] == "feasible"):
                    raise RuntimeError("Published status and robust electrical check disagree")
                row.update(layout=key, observations=events, margin_mv=round(1000 * (min(voltage) - LIMIT_V), 8))
                if transfer:
                    row["area"] = report["physical_evidence"][name]["geometry"]["union_area_dbu2"] * (float(PROFILE.dbu_nm)/1000)**2
                row["guardband"] = [{"derating": x, "fixed_utilization": round(nominal_utilization / (1-Fraction(str(x))), 11)}
                                    for x in (0, .01, .05, .10, .20)]
            methods.append(row)
        cases.append({"id": name, "explanation": B_EXPLANATIONS[name],
                      "scenarios": {k: f"{float(x*1000):g} mA" for k, x in loads.items()},
                      "methods": methods, "guardband": guards})
    return {"study": "004B", "cases": cases, "layouts": layouts,
            "note": "Voltages and signed currents come from the extracted sparse DC solution. Capacity usage includes the benchmark’s 5% derating.",
            "time_note": "Measured single-host method timings exclude shared catalog setup. MILP probe counts cover electrical verification, separately from internal HiGHS work."}


def generate(output):
    output.mkdir(parents=True, exist_ok=True)
    evidence = {}
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "preview.gds"
        for study, build in (("004a", build_a), ("004b", build_b)):
            data = build(path, {}, evidence)
            data["schema"] = 1
            (output / f"results-{study}.json").write_text(json_text(data))
    archive(output / "presentation-gds.zip", evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    generate(args.output)
    if args.check:
        public = ROOT / "result-data"
        for name in ("results-004a.json", "results-004b.json"):
            if (public/name).read_bytes() != (args.output/name).read_bytes():
                raise SystemExit(f"Display evidence differs: {name}")
        with ZipFile(public/"presentation-gds.zip") as a, ZipFile(args.output/"presentation-gds.zip") as b:
            if a.namelist() != b.namelist() or any(a.read(name) != b.read(name) for name in a.namelist()):
                raise SystemExit("Presentation GDS evidence differs")


if __name__ == "__main__":
    main()
