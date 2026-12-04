"""Reproduce the staged multi-IP study and its browser data."""

import argparse
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import resource
from tempfile import TemporaryDirectory
from time import perf_counter
import tracemalloc
from zipfile import ZipFile

import klayout.db as kdb
import numpy as np
import scipy

from research002.mesh import Mesh, Workload, load_fixture
from research002.search import uniform_sweep
from research003.solver import Backend, System
from research004.benchmark import archive, json_text

from .fixture import DIRECTIONS, PROFILE, UM, VIA_AMP, VIA_OHMS, fixtures
from .network import extract, independent_connectivity, metrics, model, spice
from .physical import independent_readback, layout, save
from .search import BUDGET, WALL_SECONDS, run_method


ROOT=Path(__file__).parent
METHODS={"uniform":"Uniform widths","current":"Current-driven","adjoint":"Discrete adjoint"}
EXPLAIN={
    "shared-trunks":"Four unequal IPs load two domains with different source arrangements. The CORE supply has dual feeds and its return has a single feed. The I/O blockage occupies an optional ring corridor.",
    "offset-macros":"Seven IPs on a separate held-out 6 × 5 placement. A common bounded search did not recover every voltage constraint. These layouts remain useful diagnostics of the limiting IP and scenario.",
    "via-limited":"The sensor power pin has a single possible cross-layer cut throughout the route family. Its 1.30 mA stress demand exceeds the 1.14 mA derated cut proxy.",
    "area-limited":"The smallest mandatory route set already exceeds the metal budget by one square database unit. This lower bound certifies infeasibility within the declared mandatory-route family.",
}


@dataclass(frozen=True)
class ReferenceAssessment:
    delivered: np.ndarray
    margin: np.ndarray
    utilization: np.ndarray

    @property
    def feasible(self):
        return bool(np.all(self.margin >= 0) and np.all(self.utilization <= 1))


def limiting_positions(assessment):
    """Tie-break display witnesses at the reported precision in fixture order."""
    margin = np.round(assessment.margin, 10)
    utilization = np.round(assessment.utilization, 8)
    return (np.unravel_index(np.argmin(margin), margin.shape),
            np.unravel_index(np.argmax(utilization), utilization.shape))


def assess_reference(fixture, network, results):
    """Apply the original fixture limits to independently solved workload columns."""
    results = tuple(results)
    expected = tuple(name for name, _ in fixture.scenarios_ua)
    if not expected or len(set(expected)) != len(expected) or tuple(row[0] for row in results) != expected:
        raise ValueError("Reference solves must cover every required workload exactly once in fixture order")
    voltage, current = [], []
    for _, volts, amps in results:
        volts, amps = np.asarray(volts, dtype=float), np.asarray(amps, dtype=float)
        if (volts.shape != (len(network.nodes),) or amps.shape != (len(network.edges),)
                or not np.isfinite(volts).all() or not np.isfinite(amps).all()):
            raise ValueError("Invalid reference voltage or current observations")
        voltage.append(volts)
        current.append(amps)
    index = {node: i for i, node in enumerate(network.nodes)}
    voltage = np.column_stack(voltage)
    delivered = np.stack([voltage[index[network.ports[load.positive]]] -
                          voltage[index[network.ports[load.negative]]] for load in fixture.loads])
    floors = np.array([float(load.minimum_v) for load in fixture.loads])
    capacities = np.array([float(edge.capacity) for edge in network.edges])
    if not np.isfinite(capacities).all() or not np.all(capacities > 0):
        raise ValueError("Reference branch capacities must be finite and positive")
    return ReferenceAssessment(delivered, delivered - floors[:, None],
                               np.abs(np.column_stack(current)) / capacities[:, None])


def verified_layout(fixture,reading,path):
    manifest=save(path,fixture,reading.physical)
    actual,regions,rectangles=independent_readback(path,fixture,manifest)
    network=extract(fixture,actual)
    independent_connectivity(network,regions)
    if (actual.area!=reading.physical.area or set(actual.metals)!=set(reading.physical.metals)
            or set(actual.vias)!=set(reading.physical.vias) or network!=reading.network):
        raise RuntimeError("Physical readback disagrees with the optimizer's circuit or resource total")
    graph,g,_=model(fixture,network)
    reference=Backend(System(graph),"superlu").propose(g)
    if (reference.voltage.shape != reading.state.voltage.shape
            or reference.current.shape != reading.state.current.shape
            or not np.isfinite(reading.state.voltage).all() or not np.isfinite(reading.state.current).all()
            or np.max(np.abs(reference.voltage-reading.state.voltage))>1e-10
            or np.max(np.abs(reference.current-reading.state.current))>1e-10):
        raise RuntimeError("Independent sparse solve disagrees")
    labels = tuple(name for name, _ in fixture.scenarios_ua)
    assessed = assess_reference(fixture, network, zip(labels, reference.voltage.T, reference.current.T, strict=True))
    spice_results = []
    for idx, label in enumerate(labels):
        voltage,current=spice(fixture,network,idx)
        if (voltage.shape != reference.voltage[:,idx].shape or current.shape != reference.current[:,idx].shape
                or np.max(np.abs(voltage-reference.voltage[:,idx]))>1e-10
                or np.max(np.abs(current-reference.current[:,idx]))>1e-10):
            raise RuntimeError("ngspice disagrees with the extracted circuit")
        spice_results.append((label, voltage, current))
    spice_assessed = assess_reference(fixture, network, spice_results)
    if assessed.feasible != spice_assessed.feasible or assessed.feasible != reading.feasible:
        raise RuntimeError("Independent reference EM/IR feasibility disagrees with the reported classification")
    content=path.read_bytes()
    digest=sha256(content).hexdigest()
    filename=digest[:16]+".gds"
    pin_names={n:name for name,n in network.ports.items()}
    node_id={n:i for i,n in enumerate(network.nodes)}
    die=list(vars(fixture.boundary).values())
    nominals = dict(fixture.nominal_rails_v)
    scene=dict(gds=filename,sha256=digest,profile=PROFILE.data["id"],dbu_nm=PROFILE.dbu_nm,
               boundary=die,show_die=True,rectangles=rectangles,manifest=manifest,
               seams=list(range(fixture.grid.pitch,die[2],fixture.grid.pitch)),
               y_seams=list(range(fixture.grid.pitch,die[3],fixture.grid.pitch)),
               ip_boxes=[dict(name=a.instance,domain=l.domain,box=list(vars(a.actual).values()),
                              reserved=list(vars(a.reserved).values()))
                         for a,l in zip(fixture.allocations,fixture.loads,strict=True)],
               nodes=[{**asdict(n),"name":pin_names.get(n,f"{n.net} {n.layer} node {i+1}"),"nominal_v":nominals[n.net]}
                      for i,n in enumerate(network.nodes)],
               edges=[dict(a=node_id[e.a],b=node_id[e.b],layer=e.layer,capacity_ma=e.capacity*1000)
                      for e in network.edges])
    observations={}
    for i,(tag,_) in enumerate(fixture.scenarios_ua):
        observations[tag]=dict(voltage=[round(float(v),10) or 0. for v in reference.voltage[:,i]],
                               current_ma=[round(float(j)*1000,9) or 0. for j in reference.current[:,i]],
                               delivered_v=round(float(assessed.delivered[:,i].min()),10),
                               loads=[dict(ip=l.ip,voltage=round(float(assessed.delivered[j,i]),10),
                                           floor=l.minimum_v,margin_mv=round(1000*float(assessed.margin[j,i]),7))
                                      for j,l in enumerate(fixture.loads)])
    reversals=[i for i,row in enumerate(reference.current) if row.min()<-1e-10 and row.max()>1e-10]
    return scene, observations, {filename:content}, reversals, assessed


def eco(fixture,reading):
    start=perf_counter()
    first,*other=fixture.scenarios_ua
    name,values=first
    revised=replace(fixture,scenarios_ua=((name,(values[0]+100,*values[1:])),*other))
    graph,g,rows=model(revised,reading.network)
    old=reading.graph
    if graph.ends!=old.ends or graph.sources!=old.sources:
        raise RuntimeError("Load ECO altered physical structure")
    warm=reading.backend.solve_load_edit(graph.injections)
    warm_s=perf_counter()-start
    start=perf_counter()
    rebuilt=extract(revised,layout(revised,reading.widths))
    cold_graph,cold_g,_=model(revised,rebuilt)
    cold=Backend(System(cold_graph),"superlu").propose(cold_g)
    cold_s=perf_counter()-start
    if (np.max(np.abs(cold.voltage-warm[0]))>1e-10 or np.max(np.abs(cold.current-warm[1]))>1e-10):
        raise RuntimeError("Warm ECO diverges from cold reconstruction")
    _,margin,ratio=metrics(revised,rebuilt,cold,rows)
    return dict(edit=f"{fixture.loads[0].ip} +100 µA in {name}",margin_mv=round(1000*float(margin.min()),7),
                peak_utilization=round(float(ratio.max()),8)),dict(warm_s=warm_s,cold_s=cold_s)


def historical_review():
    spec=load_fixture()
    case=next(c for c in spec["cases"] if c["name"]=="mesh16-seed31")
    mesh=Mesh(spec,case)
    work=Workload(spec["workload"])
    best,sweep=uniform_sweep(mesh,work.vertices)
    mesh.verify_geometry(best.levels)
    report=best.record(work.vertices)
    archived=json.loads((ROOT.parent/"research002/results.json").read_text())
    old=next(c for c in archived["cases"] if c["name"]==case["name"])
    return dict(name=case["name"],uniform_designs=sweep["candidates"],uniform_feasible=sweep["feasible_candidates"],
                uniform_witness=report["witness"],uniform_minimum_v=round(report["minimum_internal_differential_V"],9),
                prior_topology_witness=old["topology"]["witness"],status="unresolved")


def run(destination):
    destination.mkdir(parents=True,exist_ok=True)
    data,layouts,files,timing={}, {}, {}, {}
    footprints={}
    with TemporaryDirectory() as temp:
        path=Path(temp)/"preview.gds"
        for fixture in fixtures():
            methods=[]
            timing[fixture.name]={}
            footprints[fixture.name]=asdict(fixture)
            for name,label in METHODS.items():
                start=perf_counter()
                tracemalloc.start()
                evaluation,status,lower=run_method(fixture,name)
                search_s=perf_counter()-start
                verification_s=0.
                row=dict(id=name,label=label,status=status,history=evaluation.history,probes=evaluation.solves,
                         generated=len(evaluation.history),adjoints=evaluation.adjoints,cache_hits=evaluation.hits,
                         mandatory_area_um2=lower*UM**2,capacity_cut=evaluation.pin_cut)
                if reading:=evaluation.incumbent:
                    verify_start=perf_counter()
                    scene,observations,gds,reversals,assessed=verified_layout(fixture,reading,path)
                    if assessed.feasible != (status == "feasible"):
                        raise RuntimeError("Search status disagrees with the independently verified layout")
                    verification_s=perf_counter()-verify_start
                    key=scene["gds"].removesuffix(".gds")
                    layouts[key]=scene
                    files.update(gds)
                    (ip,scenario),(ei,es)=limiting_positions(assessed)
                    edge=reading.network.edges[ei]
                    row.update(layout=key,observations=observations,area=reading.physical.area*UM**2,
                               margin_mv=round(1000*float(assessed.margin.min()),7),
                               worst_voltage_v=round(float(assessed.delivered.min()),9),
                               peak_utilization=round(float(assessed.utilization.max()),8),vias=len(reading.physical.vias),
                               reversals=reversals, reference_feasible=assessed.feasible,
                               verified_workloads=[scenario for scenario, _ in fixture.scenarios_ua],
                               limiting_voltage=dict(ip=fixture.loads[ip].ip,scenario=fixture.scenarios_ua[scenario][0]),
                               limiting_current=dict(net=edge.a.net,layer=edge.layer,scenario=fixture.scenarios_ua[es][0]))
                _,peak=tracemalloc.get_traced_memory()
                tracemalloc.stop()
                timing[fixture.name][name]=dict(total_s=perf_counter()-start,search_s=search_s,
                                               preprocessing_s=evaluation.preprocess_s,verification_s=verification_s,
                                               traced_peak_bytes=peak)
                if name=="adjoint" and status=="feasible":
                    row["eco"], timing[fixture.name][name]["eco"]=eco(fixture,reading)
                methods.append(row)
            col={tag:" / ".join(f"{l.ip} {i/1000:g}" for l,i in zip(fixture.loads,amps,strict=True))+" mA"
                 for tag,amps in fixture.scenarios_ua}
            data[fixture.name]=dict(id=fixture.name,split=fixture.split,explanation=EXPLAIN[fixture.name],
                                    scenarios=col,methods=methods,guardband=[],
                                    area_budget_um2=None if fixture.area_cap is None else fixture.area_cap*UM**2)
    history=historical_review()
    summary={name:dict(feasible=sum(next(m for m in c["methods"] if m["id"]==name)["status"]=="feasible"
                                    for c in data.values()), fixtures=len(data)) for name in METHODS}
    report=dict(schema=1,study="004C",cases=list(data.values()),summary=summary,layouts=layouts,fixtures=footprints,history_002=history,
                profile_sha256=PROFILE.digest,dbu_nm=PROFILE.dbu_nm,directions=DIRECTIONS,budget=BUDGET,wall_seconds=WALL_SECONDS,
                via_proxy=dict(ohms=VIA_OHMS,amp=VIA_AMP,source="synthetic 004B fixture assumption"),
                note="Each view uses extracted node voltages and signed branch currents. Power-domain IP boundaries and tile seams come from the physical fixture.",
                time_note="Measured single-host pilot runs include setup, on-demand search, GDS readback and ngspice. Peak memory is traced Python allocation; native solver memory is outside that measure.")
    (destination/"results.json").write_text(json_text(report))
    (destination/"timings.json").write_text(json_text(dict(methods=timing,python=platform.python_version(),
        host=platform.platform(),klayout=kdb.__version__,numpy=np.__version__,scipy=scipy.__version__,
        ngspice=next(line.strip("* ") for line in subprocess.check_output(
            ["ngspice","--version"],text=True).splitlines() if "ngspice-" in line),
        rss_highwater_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss *
        (1 if platform.system()=="Darwin" else 1024))))
    files["manifest.json"]=json_text({key:dict(gds=row["gds"],sha256=row["sha256"],manifest=row["manifest"])
                                     for key,row in layouts.items()}).encode()
    archive(destination/"layouts.zip",files)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args()
    run(args.out)
    if args.check:
        from difflib import unified_diff
        from itertools import islice
        actual = (args.out/"results.json").read_text()
        expected = (ROOT/"results.json").read_text()
        if actual != expected:
            difference = unified_diff(expected.splitlines(), actual.splitlines(), fromfile="published", tofile="reproduced")
            print("\n".join(islice(difference, 36)))
            raise SystemExit("Reproduced multi-IP results differ")
        with ZipFile(args.out/"layouts.zip") as a, ZipFile(ROOT/"layouts.zip") as b:
            if a.namelist()!=b.namelist() or any(a.read(n)!=b.read(n) for n in a.namelist()):
                raise SystemExit("Reproduced layout archive differs")


if __name__=="__main__":
    main()
